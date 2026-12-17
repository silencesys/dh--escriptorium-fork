"""
The profile and teams pages in the new UI (escr_custom.account).
"""
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from escr_custom.account import views

from core.tests.factory import CoreFactoryTestCase
from users.models import GroupOwner, Invitation


class AccountTestCase(CoreFactoryTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.factory.make_user()
        self.client.force_login(self.user)

    def make_team(self, owner, *members):
        team = self.factory.make_group(users=[owner, *members])
        GroupOwner.objects.create(group=team, owner=owner)
        return team


class ProfileTestCase(AccountTestCase):
    def test_each_section_is_ours_with_its_tab_current(self):
        for name, view in (('profile', views.Profile), ('profile-api-key', views.ApiKey),
                           ('profile-invites-list', views.Invitations)):
            with self.subTest(name):
                response = self.client.get(reverse(name))
                self.assertTemplateUsed(response, view.template_name)
                self.assertContains(response, f'href="{reverse(name)}" aria-current="page"')

    def test_legacy_ui_keeps_upstreams_page(self):
        self.user.legacy_mode = True
        self.user.save()
        response = self.client.get(reverse('profile'))
        self.assertTemplateUsed(response, views.ProfileInfos.template_name)

    def test_saving_still_saves(self):
        response = self.client.post(reverse('profile'), {
            'email': self.user.email, 'first_name': 'Ada', 'last_name': 'Lovelace',
            'download_retention_days': 30})
        self.assertRedirects(response, reverse('profile'))
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, 'Ada')

    def test_the_api_key_is_shown(self):
        response = self.client.get(reverse('profile-api-key'))
        self.assertContains(response, response.context['api_auth_token'].key)

    def test_invitations_sent_are_listed(self):
        team = self.make_team(self.user)
        Invitation.objects.create(sender=self.user, recipient_email='ada@example.org', group=team)
        response = self.client.get(reverse('profile-invites-list'))
        self.assertContains(response, 'ada@example.org')
        self.assertContains(response, team.name)


class TeamsTestCase(AccountTestCase):
    def test_owned_teams_open_others_can_be_left(self):
        other = self.factory.make_user()
        owned = self.make_team(self.user, other)
        joined = self.make_team(other, self.user)
        response = self.client.get(reverse('profile-team-list'))
        self.assertTemplateUsed(response, views.Teams.template_name)
        self.assertContains(response, reverse('team-detail', args=[owned.pk]))
        self.assertContains(response, '2 members')
        self.assertContains(response, reverse('team-leave', args=[joined.pk]))

    def test_the_list_costs_the_same_however_many_teams(self):
        self.make_team(self.factory.make_user(), self.user)

        def queries():
            with CaptureQueriesContext(connection) as context:
                self.client.get(reverse('profile-team-list'))
            return len(context)

        one = queries()
        self.make_team(self.factory.make_user(), self.user)
        self.make_team(self.user)
        self.assertEqual(queries(), one)

    def test_legacy_ui_keeps_upstreams_page(self):
        self.user.legacy_mode = True
        self.user.save()
        response = self.client.get(reverse('profile-team-list'))
        self.assertTemplateUsed(response, views.ProfileGroupListCreate.template_name)


class TeamTestCase(AccountTestCase):
    def test_the_owner_sees_members_and_can_invite(self):
        member = self.factory.make_user()
        team = self.make_team(self.user, member)
        response = self.client.get(reverse('team-detail', args=[team.pk]))
        self.assertTemplateUsed(response, views.Team.template_name)
        self.assertContains(response, member.username)
        self.assertContains(response, reverse('team-remove-user', args=[team.pk]))
        self.assertContains(response, 'list="collaborators"')

    def test_others_are_refused(self):
        team = self.make_team(self.factory.make_user(), self.user)
        response = self.client.get(reverse('team-detail', args=[team.pk]))
        self.assertEqual(response.status_code, 403)
