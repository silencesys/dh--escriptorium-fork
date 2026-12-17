"""
Profile and teams in the new UI: upstream's views (users.views) with our
templates; the legacy UI keeps upstream's.
"""
from django.contrib.auth.models import Group
from django.db.models import Count

from users.views import (
    GroupDetail,
    ProfileApiKey,
    ProfileFiles,
    ProfileGroupListCreate,
    ProfileInfos,
    ProfileInvitations,
)

from ..tasks.views import NewUITemplateMixin


class Profile(NewUITemplateMixin, ProfileInfos):
    template_name = 'escr_custom/account/profile.html'
    upstream_template_name = ProfileInfos.template_name
    section = 'infos'  # the profile's current tab


class ApiKey(NewUITemplateMixin, ProfileApiKey):
    template_name = 'escr_custom/account/api_key.html'
    upstream_template_name = ProfileApiKey.template_name
    section = 'key'


class Files(NewUITemplateMixin, ProfileFiles):
    template_name = 'escr_custom/account/files.html'
    upstream_template_name = ProfileFiles.template_name
    section = 'files'


class Invitations(NewUITemplateMixin, ProfileInvitations):
    template_name = 'escr_custom/account/invitations.html'
    upstream_template_name = ProfileInvitations.template_name
    section = 'invites'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if not self.legacy():
            context['page_obj'].object_list = context['page_obj'].object_list.select_related('recipient', 'group')
        return context


class Teams(NewUITemplateMixin, ProfileGroupListCreate):
    template_name = 'escr_custom/account/teams.html'
    upstream_template_name = ProfileGroupListCreate.template_name

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if not self.legacy():
            # by id: counted through user.groups, the join that picks the user's
            # teams would be the one counted, one member each
            context['teams'] = (Group.objects.filter(pk__in=self.request.user.groups.values('pk'))
                                .select_related('groupowner__owner')
                                .annotate(members=Count('user')).order_by('name'))
            context['invitations'] = context['invitations'].select_related('group', 'sender')
        return context


class Team(NewUITemplateMixin, GroupDetail):
    template_name = 'escr_custom/account/team.html'
    upstream_template_name = GroupDetail.template_name
