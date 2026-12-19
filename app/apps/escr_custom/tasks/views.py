"""
My Tasks (/quotas/) and a task's page (/quotas/<pk>/).

Upstream's views, with templates of our own. My Tasks also gets a summary of
the last two weeks for the tiles above the list: tasks per day and how they
ended, CPU/GPU minutes per day, and what the disk usage is made of; and, for
users who trained on RunPod, what the rented GPUs cost and how far each
training got (escr_custom/remote).

Users of the legacy UI keep upstream's templates, as our styles only load in
the new UI.
"""
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views import View
from escr_custom.remote import turns
from escr_custom.remote.models import RemoteTrainingJob as Job
from escr_custom.runs.display import run_display
from escr_custom.runs.models import TrainingRun
from escr_custom.training import stopping
from escr_custom.training.hooks import TRAINING_TASKS

from reporting.models import TASK_FINAL_STATES, TaskReport
from reporting.views import ReportDetail, ReportList

DAYS = 14
# a meter turns to a warning from this share of the limit
WARNING_AT = 80

# how a task ended, in the order the outcome bar shows them
OUTCOMES = (
    ('finished', _('Finished'), 'circle-check',
     (TaskReport.WORKFLOW_STATE_DONE,)),
    ('active', _('Running or queued'), 'loader-circle',
     (TaskReport.WORKFLOW_STATE_STARTED, TaskReport.WORKFLOW_STATE_QUEUED)),
    ('failed', _('Crashed'), 'circle-x',
     (TaskReport.WORKFLOW_STATE_ERROR,)),
    ('canceled', _('Canceled'), 'ban',
     (TaskReport.WORKFLOW_STATE_CANCELED,)),
)
OUTCOME_OF_STATE = {state: key for key, _label, _icon, states in OUTCOMES for state in states}
ICON_OF_STATE = {
    TaskReport.WORKFLOW_STATE_QUEUED: 'circle-dashed',
    TaskReport.WORKFLOW_STATE_STARTED: 'loader-circle',
    TaskReport.WORKFLOW_STATE_ERROR: 'circle-x',
    TaskReport.WORKFLOW_STATE_DONE: 'circle-check',
    TaskReport.WORKFLOW_STATE_CANCELED: 'ban',
}


# what a task does, by upstream's task name (TaskReport.method)
TASK_KINDS = {
    'train': _('Recognition training'),
    'train_from_collection': _('Recognition training'),
    'segtrain': _('Segmentation training'),
    'segtrain_from_collection': _('Segmentation training'),
    'segment': _('Segmentation'),
    'transcribe': _('Transcription'),
    'align': _('Alignment'),
    'forced_align': _('Forced alignment'),
    'convert': _('Image conversion'),
    'lossless_compression': _('Image compression'),
    'generate_part_thumbnails': _('Thumbnails'),
    'recalculate_masks': _('Masks'),
    'replace_line_transcriptions_text': _('Find and replace'),
    'document_import': _('Import'),
    'document_export': _('Export'),
}


def task_kind(method):
    name = (method or '').rsplit('.', 1)[-1]
    return TASK_KINDS.get(name, name.replace('_', ' ').capitalize() if name else '')


def nice_axis(peak):
    """An axis top made of two equal, round steps that holds `peak`:
    (top, step)."""
    half = max(peak, 1) / 2
    magnitude = 1
    while True:
        for step in (1, 2, 5):
            if step * magnitude >= half:
                return step * magnitude * 2, step * magnitude
        magnitude *= 10


def percent(part, whole):
    return round(part * 100 / whole, 1) if whole else 0


def level(used_percentage):
    """How full a quota is: '', 'warning' or 'critical'."""
    if used_percentage is None:
        return ''
    if used_percentage >= 100:
        return 'critical'
    return 'warning' if used_percentage >= WARNING_AT else ''


def state_display(report):
    """A report's state as the list and the task page show it."""
    return {
        'key': OUTCOME_OF_STATE.get(report.workflow_state, 'canceled'),
        'icon': ICON_OF_STATE.get(report.workflow_state, 'circle-dashed'),
        'label': report.get_workflow_state_display(),
    }


# a training on RunPod, as a task's state
RENTAL_STATES = {
    Job.WAITING: ('canceled', 'clock', _('Waiting for its turn')),
    Job.QUEUED: ('active', 'circle-dashed', _('Queued')),
    Job.STARTING: ('active', 'loader-circle', _('Starting the GPU')),
    Job.RUNNING: ('active', 'loader-circle', _('Training')),
    Job.DONE: ('finished', 'circle-check', _('Finished')),
    Job.FAILED: ('failed', 'circle-x', _('Crashed')),
    Job.CANCELED: ('canceled', 'ban', _('Canceled')),
}
WAITING_NOTE = _('Starts when your other training on RunPod ends')
# how many trainings the RunPod tile lists
RENTALS_SHOWN = 5


def rental_display(job, now, report_pk=None):
    """A training on RunPod for My Tasks and its task's page: its GPU, cost
    and progress (its learning curve is its training run's)."""
    key, icon, label = RENTAL_STATES.get(job.status, RENTAL_STATES[Job.CANCELED])
    progress = job.progress()
    best = progress['best']
    recognition = (job.bundle or {}).get('kind') != 'segmentation'
    if best is not None and best <= 1:
        # kraken's validation score: recognition's is its accuracy, shown as its complement, the CER
        best = round((1 - best if recognition else best) * 100, 1)
    return {
        'job': job,
        'name': job.model.name if job.model else _('Deleted model'),
        'report_pk': report_pk,
        'state': {'key': key, 'icon': icon, 'label': label},
        'active': not job.is_final,
        'waiting': job.status == Job.WAITING,
        # what it is doing until its first epoch (a step of Job's, or why it waits)
        'note': WAITING_NOTE if job.status == Job.WAITING else (
            gettext(job.message) if job.message and (
                job.status in (Job.QUEUED, Job.STARTING)
                or job.status == Job.RUNNING and not progress['epochs']) else ''),
        'gpu': job.gpu,
        'rate': job.pod_cost_per_hour,
        'cost': job.cost(now),
        'rented': timedelta(seconds=round(job.rented_seconds(now))),
        'progress': progress,
        'best': best,
        'score_label': 'CER' if recognition else _('score'),
    }


class NewUITemplateMixin:
    """Our template for the new UI, upstream's for the legacy one."""
    upstream_template_name = None

    def legacy(self):
        return getattr(self.request.user, 'legacy_mode', False)

    def get_template_names(self):
        return [self.upstream_template_name if self.legacy() else self.template_name]


class MyTasks(NewUITemplateMixin, ReportList):
    template_name = 'escr_custom/tasks/my_tasks.html'
    upstream_template_name = 'reporting/taskreport_list.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.legacy():
            return context
        for report in context['object_list']:
            report.state = state_display(report)
        context.update(self.activity(context))
        context.update(self.disk(context))
        context.update(self.rentals(context))
        self.trainings(context)
        return context

    def trainings(self, context):
        """Each training task of the list with its run (the last part): its
        epochs and best score."""
        reports = {report.task_id: report for report in context['object_list'] if report.task_id}
        runs = TrainingRun.objects.filter(task_id__in=reports).select_related('model', 'remote_job') \
            .order_by('task_id', 'part')
        now = timezone.now()
        for run in runs:
            report = reports[run.task_id]
            report.training = run_display(run, report, now, charts=False)

    def rentals(self, context):
        """The user's trainings on RunPod: what the GPUs cost over the last
        DAYS days, the latest trainings with their progress, and each task of
        the list that trained on RunPod."""
        user = self.request.user
        now = timezone.now()
        since = now - timedelta(days=DAYS)
        jobs = Job.objects.filter(user=user).select_related('model')
        if not jobs.exists():
            return {'rentals': None}
        recent = list(jobs.filter(created_at__gte=since))
        active = [job for job in jobs.exclude(status__in=Job.FINAL) if job.created_at < since]
        shown = sorted(recent + active, key=lambda job: (job.is_final, -job.created_at.timestamp()))
        costs = [job.cost(now) for job in recent + active]

        task_ids = [report.task_id for report in context['object_list'] if report.task_id]
        by_task = {job.task_id: job for job in jobs.filter(task_id__in=task_ids)}
        for report in context['object_list']:
            job = by_task.get(report.task_id) if report.task_id else None
            report.rental = rental_display(job, now) if job else None

        shown_ids = [job.task_id for job in shown[:RENTALS_SHOWN] if job.task_id]
        reports = dict(TaskReport.objects.filter(user=user, task_id__in=shown_ids)
                       .values_list('task_id', 'pk'))
        return {'rentals': {
            'total': sum(cost for cost in costs if cost),
            'count': len(recent),
            'active': any(not job.is_final for job in shown),
            'shown': [rental_display(job, now, reports.get(job.task_id))
                      for job in shown[:RENTALS_SHOWN]],
            'more': max(len(shown) - RENTALS_SHOWN, 0),
        }}

    def activity(self, context):
        """The last DAYS days: tasks per day and how they ended (the tasks of
        the list), and CPU/GPU minutes per day (all tasks, like the quota)."""
        user = self.request.user
        today = timezone.localdate()
        days = [today - timedelta(days=n) for n in range(DAYS - 1, -1, -1)]
        # upstream's quota window (User.calc_cpu_usage)
        quota_since = date.today() - timedelta(days=7)

        keys = [key for key, *_rest in OUTCOMES]
        per_day = {day: dict.fromkeys(keys, 0) for day in days}
        rows = (self.get_queryset().order_by()
                .filter(queued_at__date__gte=days[0])
                .annotate(day=TruncDate('queued_at'))
                .values('day', 'workflow_state')
                .annotate(n=Count('id')))
        for row in rows:
            if row['day'] in per_day:
                per_day[row['day']][OUTCOME_OF_STATE.get(row['workflow_state'], 'canceled')] += row['n']

        usage = {row['day']: row for row in (
            TaskReport.objects.filter(user=user, started_at__date__gte=days[0]).order_by()
            .annotate(day=TruncDate('started_at'))
            .values('day')
            .annotate(cpu=Sum('cpu_cost'), gpu=Sum('gpu_cost')))}

        totals = {day: sum(counts.values()) for day, counts in per_day.items()}
        top, step = nice_axis(max(totals.values()))
        peak = {kind: max((usage.get(day, {}).get(kind) or 0) for day in days) for kind in ('cpu', 'gpu')}

        chart = []
        for day in days:
            cpu = usage.get(day, {}).get('cpu') or 0
            gpu = usage.get(day, {}).get('gpu') or 0
            chart.append({
                'date': day,
                'is_today': day == today,
                'total': totals[day],
                'breakdown': [{'key': key, 'label': label, 'count': per_day[day][key]}
                              for key, label, _icon, _states in OUTCOMES if per_day[day][key]],
                'height': percent(totals[day], top),
                'cpu': cpu,
                'gpu': gpu,
                'cpu_height': percent(cpu, peak['cpu']),
                'gpu_height': percent(gpu, peak['gpu']),
                'in_quota_window': day >= quota_since,
            })

        overall = {key: sum(per_day[day][key] for day in days) for key in keys}
        total = sum(overall.values())
        outcomes = [{
            'key': key, 'label': label, 'icon': icon,
            'count': overall[key], 'share': percent(overall[key], total),
        } for key, label, icon, _states in OUTCOMES]

        meters = []
        for kind, label, icon in (('cpu', _('CPU time'), 'cpu'), ('gpu', _('GPU time'), 'zap')):
            enforced = context[f'enforce_{kind}']
            used = context[f'{kind}_minutes_used_percentage'] if enforced else None
            meters.append({
                'kind': kind,
                'label': label,
                'icon': icon,
                'value': context[f'{kind}_cost_last_week'],
                'enforced': enforced,
                'limit': getattr(user, f'{kind}_minutes_limit')() if enforced else None,
                'used_percentage': used,
                'level': level(used),
                'bars': [{'date': d['date'], 'value': d[kind], 'height': d[f'{kind}_height'],
                          'in_quota_window': d['in_quota_window']} for d in chart],
                'any': peak[kind] > 0,
            })

        return {
            'chart': chart,
            'chart_top': top,
            'chart_ticks': [top, step, 0],
            'chart_total': total,
            'outcomes': outcomes,
            'usage_meters': meters,
            'quota_since': quota_since,
            'days': DAYS,
        }

    def disk(self, context):
        """What the disk usage is made of (User.calc_disk_usage, in parts)."""
        user = self.request.user
        models = user.ocrmodel_set.aggregate(size=Sum('file_size'))['size'] or 0
        images = user.document_set.aggregate(size=Sum('parts__image_file_size'))['size'] or 0
        total = images + models
        enforced = context['enforce_disk_storage']
        limit = user.disk_storage_limit() if enforced else None
        whole = limit if enforced else total
        used = context['disk_storage_used_percentage'] if enforced else None
        return {'disk': {
            'total': total,
            'limit': limit,
            'enforced': enforced,
            'used_percentage': used,
            'level': level(used),
            'parts': [
                {'key': 'images', 'label': _('Images'), 'size': images,
                 'share': min(percent(images, whole), 100)},
                {'key': 'models', 'label': _('Models'), 'size': models,
                 'share': min(percent(models, whole), 100)},
            ],
        }}


class TaskDetail(NewUITemplateMixin, ReportDetail):
    template_name = 'escr_custom/tasks/task_detail.html'
    upstream_template_name = 'reporting/taskreport_detail.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        report = context['report']
        report.state = state_display(report)
        if report.started_at:
            context['waited'] = report.started_at - report.queued_at
            if report.done_at:
                context['ran'] = report.done_at - report.started_at
        job = (Job.objects.filter(user=report.user, task_id=report.task_id).first()
               if report.task_id else None)
        context['rental'] = rental_display(job, timezone.now()) if job else None
        context['task_kind'] = task_kind(report.method)
        runs = TrainingRun.objects.filter(task_id=report.task_id).select_related('model', 'remote_job') \
            .order_by('part') if report.task_id else []
        context['trainings'] = [run_display(run, report) for run in runs]
        if (report.method in TRAINING_TASKS and report.user_id == self.request.user.pk
                and report.workflow_state not in TASK_FINAL_STATES):
            context['stop'] = {'asked': stopping.requested(report.task_id)}
        return context


def stop_training(user, report=None, job=None):
    """
    Stops a training of the user's, from its task page or its model. One with
    nothing to keep yet is canceled: waiting its turn, queued, or on RunPod
    before its first epoch. One that trains keeps its best model so far: on
    RunPod it ends at once, on this server after its current epoch
    (training/stopping.py). Returns what happens, for its user.
    """
    if job is None and report and report.task_id:
        job = Job.objects.filter(user=user, task_id=report.task_id).first()
    if job:
        keep = job.status == Job.RUNNING and any(event.get('files') for event in job.events)
    else:
        keep = report.workflow_state != TaskReport.WORKFLOW_STATE_QUEUED
    if keep and report:
        stopping.request(report.task_id)
        when = 'now' if job else 'after its current epoch'
        report.append(f'Stop asked by user {user.username}: it ends {when} and keeps its best model.')
        if job:
            return _('The training stops now and keeps its best model so far.')
        return _('The training ends after its current epoch and keeps its best model.')
    if job:
        # its worker sees it within seconds and terminates the pod
        Job.objects.filter(pk=job.pk).exclude(status__in=Job.FINAL).update(
            status=Job.CANCELED, message='Canceled by its user.', held={}, finished_at=timezone.now())
    if report and report.workflow_state not in TASK_FINAL_STATES:
        report.cancel(user.username)
    model = report.ocr_model if report and report.ocr_model else job.model if job else None
    if model:
        model.cancel_training(revoke_task=False, username=user.username)
    if job:
        turns.try_send_next(user.pk)
    return _('The training is canceled.')


class StopTraining(LoginRequiredMixin, View):
    """Stops a training of the user's, from its task page (stop_training)."""

    def post(self, request, pk):
        report = get_object_or_404(TaskReport.objects.filter(user=request.user), pk=pk)
        if report.method not in TRAINING_TASKS or report.workflow_state in TASK_FINAL_STATES:
            raise Http404
        messages.info(request, stop_training(request.user, report))
        return redirect('report-detail', report.pk)


class CancelWaiting(LoginRequiredMixin, View):
    """Cancels a training of the user's still waiting for its turn on RunPod
    (one already sent is canceled from its task, like any task)."""

    def post(self, request, pk):
        if not turns.cancel_waiting(pk, request.user):
            raise Http404
        return redirect('report-list')
