"""
The instance's own pages, in the new UI: the home page (/), and for the
staff the leaderboard (/quotas/instance/) and the instance status
(/instance/status/).

Upstream's data, unchanged; our templates (escr_custom/instance/), with
upstream's for users of the legacy UI.
"""
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from escr_custom.tasks.views import NewUITemplateMixin, level, task_kind

from core.views import Home as UpstreamHome
from escriptorium import views as upstream_views
from reporting.views import QuotasLeaderboard

# the leaderboard's columns, after the user: (sort key, header, group)
COLUMNS = (
    ('disk', _('Disk'), 'usage'),
    ('cpu', _('CPU, 7 days'), 'usage'),
    ('gpu', _('GPU, 7 days'), 'usage'),
    ('tasks', _('Tasks'), 'total'),
    ('runtime', _('Runtime'), 'total'),
    ('week_tasks', _('Tasks'), 'week'),
    ('week_runtime', _('Runtime'), 'week'),
    ('day_tasks', _('Tasks'), 'day'),
    ('day_runtime', _('Runtime'), 'day'),
)
GROUPS = (
    ('usage', _('Quota use')),
    ('total', _('All time')),
    ('week', _('Last 7 days')),
    ('day', _('Last 24 hours')),
)

VERDICTS = {
    'ok': _('Everything works'),
    'warning': _('Something needs attention'),
    'error': _('Something is broken'),
}
SERVICES = {
    'database': _('Database'),
    'cache': _('Cache'),
    'celery_broker': _('Task broker'),
    'elasticsearch': _('Search'),
    'migrations': _('Migrations'),
}


class Home(NewUITemplateMixin, UpstreamHome):
    template_name = 'escr_custom/instance/home.html'
    upstream_template_name = 'core/home.html'


def quota(used, limit):
    """A user's use of one quota; limit None when it isn't enforced."""
    used = used or 0
    if limit is None:
        return {'used': used, 'limit': None}
    percentage = round(used / limit * 100, 1) if limit else 100
    return {'used': used, 'limit': limit, 'percentage': min(percentage, 100),
            'level': level(percentage)}


class Leaderboard(NewUITemplateMixin, QuotasLeaderboard):
    template_name = 'escr_custom/instance/leaderboard.html'
    upstream_template_name = QuotasLeaderboard.template_name

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.legacy():
            return context
        enforce = context['enforce_quotas']
        for user in context['page_obj']:
            user.disk = quota(user.disk_usage, user.disk_storage_limit() if enforce else None)
            user.cpu = quota(user.last_week_cpu_usage, user.cpu_minutes_limit() if enforce else None)
            user.gpu = quota(user.last_week_gpu_usage, user.gpu_minutes_limit() if enforce else None)
        sorting = context['sorting']
        sorted_by = context['sort'].lstrip('-')
        direction = 'descending' if context['sort'].startswith('-') else 'ascending'
        columns, group_of_previous = [], None
        for key, label, group in (('id', _('ID'), None), ('username', _('Username'), None), *COLUMNS):
            columns.append({'key': key, 'label': label, 'url': sorting[key]['url'],
                            'sorted': direction if key == sorted_by else None,
                            'starts_group': group is not None and group != group_of_previous})
            group_of_previous = group
        context['columns'] = columns
        context['groups'] = GROUPS
        return context


@require_safe
@never_cache
def instance_status(request):
    if getattr(request.user, 'legacy_mode', False):
        return upstream_views.instance_status(request)
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    if not request.user.is_superuser:
        raise PermissionDenied
    from escriptorium.status import get_status
    status = get_status()
    sections = status['sections']
    services = sections['services']
    tasks = sections['tasks']
    return render(request, 'escr_custom/instance/status.html', {
        'status': status,
        'sections': sections,
        'verdict': VERDICTS.get(status['status'], status['status']),
        'collected_at': parse_datetime(status['collected_at']),
        'services': [
            {'name': SERVICES.get(name, name.replace('_', ' ').capitalize()), **check}
            for name, check in services.get('checks', {}).items()
        ],
        'pending': [{'kind': task_kind(row['method']), **row} for row in tasks.get('pending', ())],
        'crashes': [{'kind': task_kind(crash['method']), **crash} for crash in tasks.get('last_crashes', ())],
    })
