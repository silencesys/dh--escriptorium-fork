"""
Models (/models/) as cards, and a model's own page (/model/<pk>/): its
figures, the learning curve of its last training, its epoch versions, the
documents it was used on, the models trained from it and, for its owner, who
it is shared with (upstream's rights views, back to the page; its own rights
page leads there too).

Staff who may change models in the admin can open any model's page and make
it public or private there, as the admin's checkbox does.

The list is upstream's view with our template; users of the legacy UI keep
upstream's table, as our styles only load in the new UI. A model's training
runs are its trainer's (escr_custom/runs): a user sees the curves of their own.
Its owner stops its training from its card as from the training's task page.
"""
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _
from django.views.generic import DetailView, View
from escr_custom.remote.models import RemoteTrainingJob as Job
from escr_custom.runs.display import run_display
from escr_custom.runs.models import TrainingRun
from escr_custom.tasks.views import NewUITemplateMixin, stop_training
from escr_custom.training.hooks import TRAINING_TASKS

from core.models import Document, OcrModel, OcrModelDocument
from core.views import ModelRightDelete, ModelRights, UserModels
from reporting.models import TASK_FINAL_STATES, TaskReport

ROLES = {
    OcrModel.MODEL_JOB_SEGMENT: (_('Segmentation'), 'layers'),
    OcrModel.MODEL_JOB_RECOGNIZE: (_('Recognition'), 'scan-text'),
}
RIGHTS = {'owner': _('Owner'), 'public': _('Public'), 'shared': _('Shared with you'), 'private': _('Private')}


def may_publish(user):
    """Whether the user may make models public, as in the admin."""
    return user.is_staff and user.has_perm('core.change_ocrmodel')


def visible_models(user):
    return OcrModel.objects.all() if may_publish(user) else OcrModel.objects.for_user_read(user)


def card(model, user, run=None, shared=True):
    """What a model's card and page say about it, besides its own fields; with
    `run`, its last training's curve. `shared`: whether a private model the
    user doesn't own is shared with them (else staff see it)."""
    role, role_icon = ROLES.get(model.job, (model.get_job_display(), 'brain-circuit'))
    if model.training:
        state = {'key': 'active', 'icon': 'loader-circle', 'label': _('Training')}
    elif not model.file:
        state = {'key': 'failed', 'icon': 'circle-x', 'label': _('Training failed')}
    else:
        state = None
    mine = model.owner_id == user.pk
    right = 'owner' if mine else ('public' if model.public else ('shared' if shared else 'private'))
    curve = run_display(run, charts=False) if run else None
    # a training that ended without a model may have left epochs to download
    last_epoch = None if model.file or not model.versions else max(
        model.history, key=lambda version: version.training_epoch)
    return {
        'role': role,
        'role_icon': role_icon,
        'state': state,
        'mine': mine,
        'right': RIGHTS[right],
        'right_key': right,
        'spark': curve and curve['spark'],
        'spark_label': curve and curve['main_short'],
        'epochs': curve and curve['epochs'],
        'last_epoch': last_epoch,
        'can_delete': mine and not model.training,
        'can_share': mine and not model.public,
    }


def last_runs(user, models):
    """{model pk: the user's last training run of it}."""
    runs = {}
    for run in TrainingRun.objects.filter(user=user, model__in=models).select_related('remote_job'):
        runs.setdefault(run.model_id, run)  # newest first
    return runs


class Models(NewUITemplateMixin, UserModels):
    template_name = 'escr_custom/models/list.html'
    upstream_template_name = UserModels.template_name

    def get_queryset(self):
        return super().get_queryset().select_related('script', 'parent')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.legacy():
            return context
        models = list(context['object_list'])
        user = self.request.user
        runs = last_runs(user, models)
        parents = set(visible_models(user).filter(
            pk__in=[model.parent_id for model in models if model.parent_id]).values_list('pk', flat=True))
        for model in models:
            model.card = card(model, user, runs.get(model.pk))
            model.parent_readable = model.parent_id in parents
        context['models'] = models
        context['active'] = any(model.training for model in models)
        return context


class ModelDetail(LoginRequiredMixin, DetailView):
    template_name = 'escr_custom/models/detail.html'

    def get_queryset(self):
        return visible_models(self.request.user).select_related('script', 'parent', 'owner')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        model, user = self.object, self.request.user
        readable = visible_models(user)
        run = TrainingRun.objects.filter(model=model, user=user).select_related('remote_job').first()
        report = TaskReport.objects.filter(task_id=run.task_id).first() if run and run.task_id else None
        context.update({
            'card': card(model, user, shared=OcrModel.objects.for_user_read(user).filter(pk=model.pk).exists()),
            'may_publish': may_publish(user),
            'parent_readable': bool(model.parent_id) and readable.filter(pk=model.parent_id).exists(),
            'training': run_display(run, report) if run else None,
            'versions': sorted(model.history, key=lambda version: version.training_epoch, reverse=True),
            'uses': OcrModelDocument.objects.filter(
                ocr_model=model, document__in=Document.objects.for_user(user).values('pk'),
            ).select_related('document__project').order_by('-created_at'),
            'children': readable.filter(parent=model).select_related('script'),
        })
        if context['card']['can_share']:
            shares = model.ocr_model_rights.select_related('user', 'group')
            context.update({
                'user_shares': shares.filter(user__isnull=False).order_by('user__username'),
                'group_shares': shares.filter(group__isnull=False).order_by('group__name'),
                'has_teams': user.groups.exists(),
                'share_groups': user.groups.exclude(ocr_model_rights__ocr_model=model).order_by('name'),
                'collaborators': user.get_collaborators().exclude(ocr_model_rights__ocr_model=model)
                                     .values('username', 'first_name', 'last_name'),
            })
        return context


def sharing_url(model):
    return reverse('model-detail', args=[model.pk]) + '#sharing'


class ModelRightsPage(ModelRights):
    """Upstream's page of a model's shares: in the new UI, the model's own page."""

    def get(self, request, *args, **kwargs):
        if not getattr(request.user, 'legacy_mode', False):
            return redirect(sharing_url(self.ocr_model))
        return super().get(request, *args, **kwargs)


class ModelShare(ModelRights):
    """Shares a model with a user or a team, from its page."""
    http_method_names = ['post']

    def get_success_url(self):
        return sharing_url(self.ocr_model)

    def form_invalid(self, form):
        for error in dict.fromkeys(e for errors in form.errors.values() for e in errors):
            messages.error(self.request, error)
        return redirect(self.get_success_url())


class ModelUnshare(ModelRightDelete):
    """Stops sharing a model with a user or a team, from its page."""
    http_method_names = ['post']

    def get_success_url(self):
        return sharing_url(self.ocr_model)


class ModelPublic(LoginRequiredMixin, View):
    """Makes a model public, or private again (POST public=1 or 0)."""

    def post(self, request, pk):
        if not may_publish(request.user):
            raise PermissionDenied
        model = get_object_or_404(visible_models(request.user), pk=pk)
        model.public = request.POST.get('public') == '1'
        model.save(update_fields=['public'])
        messages.success(request, _('%(name)s is public now.') % {'name': model.name} if model.public
                         else _('%(name)s is private now.') % {'name': model.name})
        return redirect('model-detail', model.pk)


class ModelStopTraining(LoginRequiredMixin, View):
    """Stops the training of its owner's model, as its task page does:
    upstream's cancel ends the task and loses all its epochs."""

    def post(self, request, pk):
        model = get_object_or_404(OcrModel.objects.filter(owner=request.user), pk=pk)
        job = Job.objects.filter(user=request.user, model=model).exclude(status__in=Job.FINAL) \
            .order_by('-pk').first()
        reports = TaskReport.objects.filter(user=request.user, method__in=TRAINING_TASKS) \
            .exclude(workflow_state__in=TASK_FINAL_STATES)
        if job:
            report = reports.filter(task_id=job.task_id).first() if job.task_id else None
        else:
            report = reports.filter(ocr_model=model).order_by('-pk').first()
        if job or report:
            messages.info(request, stop_training(request.user, report, job))
        else:
            model.cancel_training(revoke_task=False)  # its flag was left on
        target = request.GET.get('next')
        if not url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure()):
            target = reverse('user-models')
        return redirect(target)
