"""
Training runs (/training/runs/): every training, with its learning curve
(escr_custom/runs/models.py). A training's full report is its task's page
(escr_custom.tasks.views.TaskDetail); /training/runs/<pk>/ sends there, and
shows the report itself only for a run without a task report of its user's.

A user sees their own runs; staff can see anyone's (?all=1 on the list).
A user deletes their own runs, once they ended: the run's figures go, its
model stays.
"""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.generic import TemplateView, View

from reporting.models import TaskReport

from .display import run_display, status_of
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


def report_page(report, user):
    """The task page holding the run's report, if the user may open it (it
    lists only their own tasks)."""
    return report.pk if report and report.user_id == user.pk else None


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
            row['report_pk'] = report_page(reports.get(row['run'].task_id), self.request.user)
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

    def get(self, request, pk, **kwargs):
        run = visible_runs(request, everyone=True).filter(pk=pk).first()
        if run is None or (run.user_id != request.user.pk and not request.user.is_staff):
            raise Http404
        report = TaskReport.objects.filter(task_id=run.task_id).first() if run.task_id else None
        report_pk = report_page(report, request.user)
        if report_pk:
            return redirect('report-detail', report_pk)
        self.run, self.report = run, report
        return super().get(request, pk=pk, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        run, report = self.run, self.report
        context.update({
            'training': run_display(run, report),
            'report': report,
            'siblings': TrainingRun.objects.filter(task_id=run.task_id).exclude(pk=run.pk)
            .order_by('part') if run.task_id else [],
        })
        return context


class RunDelete(LoginRequiredMixin, View):

    def post(self, request, pk):
        run = get_object_or_404(TrainingRun.objects.filter(user=request.user), pk=pk)
        report = TaskReport.objects.filter(task_id=run.task_id).first() if run.task_id else None
        if status_of(run, report) == TrainingRun.RUNNING:
            messages.error(request, _('A training still running can\'t be deleted: stop it first.'))
        else:
            run.delete()
            messages.info(request, _('The training run is deleted. Its model, if any, is kept.'))
        return redirect('training-runs')
