"""
Training runs (/training/runs/) and a run's page (/training/runs/<pk>/): each
training's accuracy and loss, epoch by epoch (escr_custom/runs/models.py).

A user sees their own runs; staff can see anyone's (?all=1 on the list).
"""
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.http import Http404
from django.utils import timezone
from django.views.generic import TemplateView

from reporting.models import TaskReport

from .display import run_display
from .models import TrainingRun

PER_PAGE = 20


def visible_runs(request, everyone=False):
    runs = TrainingRun.objects.select_related('model', 'remote_job', 'user')
    if everyone and request.user.is_staff:
        return runs
    return runs.filter(user=request.user)


def reports_of(runs):
    task_ids = {run.task_id for run in runs if run.task_id}
    return {report.task_id: report for report in TaskReport.objects.filter(task_id__in=task_ids)}


class RunList(LoginRequiredMixin, TemplateView):
    template_name = 'escr_custom/runs/list.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        everyone = self.request.GET.get('all') == '1' and self.request.user.is_staff
        runs = visible_runs(self.request, everyone)
        page = Paginator(runs, PER_PAGE).get_page(self.request.GET.get('page'))
        reports = reports_of(page.object_list)
        now = timezone.now()
        rows = [run_display(run, reports.get(run.task_id), now, charts=False) for run in page.object_list]
        for row in rows:
            report = reports.get(row['run'].task_id)
            row['report_pk'] = report.pk if report else None
        context.update({
            'page': page,
            'rows': rows,
            'everyone': everyone,
            'can_see_everyone': self.request.user.is_staff,
            'active': any(row['active'] for row in rows),
            'total': runs.count(),
        })
        return context


class RunDetail(LoginRequiredMixin, TemplateView):
    template_name = 'escr_custom/runs/detail.html'

    def get_context_data(self, pk, **kwargs):
        context = super().get_context_data(**kwargs)
        run = visible_runs(self.request, everyone=True).filter(pk=pk).first()
        if run is None or (run.user_id != self.request.user.pk and not self.request.user.is_staff):
            raise Http404
        report = TaskReport.objects.filter(task_id=run.task_id).first() if run.task_id else None
        context.update({
            'training': run_display(run, report),
            'report': report,
            'siblings': TrainingRun.objects.filter(task_id=run.task_id).exclude(pk=run.pk)
            .order_by('part') if run.task_id else [],
        })
        return context
