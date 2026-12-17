"""
The home page, the leaderboard and the instance status in the new UI
(escr_custom.instance).
"""
from unittest import mock

from django.template.loader import get_template
from django.test import SimpleTestCase, override_settings
from django.urls import resolve, reverse
from escr_custom.instance.views import Home, Leaderboard, instance_status, quota

from core.tests.factory import CoreFactoryTestCase
from reporting.views import QuotasLeaderboard

STATUS = {
    'status': 'error',
    'collected_at': '2026-12-17T15:00:00+00:00',
    'versions': {'escriptorium': '2026-12-01', 'kraken': '7.2'},
    'sections': {
        'services': {'status': 'ok', 'checks': {
            'database': {'status': 'ok', 'ms': 3},
            'migrations': {'status': 'ok', 'pending': [], 'pending_count': 0},
        }},
        'users': {'status': 'ok', 'active_users': {'5m': 2, '15m': 3, '1h': 4, '24h': 9},
                  'open_pages': 5, 'open_pages_users': 2, 'logins_24h': 7, 'new_accounts_7d': 1},
        'celery': {'status': 'error', 'queues': {'gpu': {'status': 'error', 'waiting': 3, 'running': 0, 'workers': 0}},
                   'workers': {}, 'workers_answering': 0},
        'tasks': {'status': 'ok', 'pending': [{'method': 'core.tasks.train', 'queue': 'gpu', 'status': 'ok',
                                               'queued': 3, 'running': 0, 'oldest_queued_s': 120,
                                               'longest_running_s': None}],
                  'queued': 3, 'running': 0, 'stale': 0, 'crash_rate_1h': 0.25,
                  'finished_1h': 3, 'crashed_1h': 1, 'canceled_1h': 0,
                  'finished_24h': 30, 'crashed_24h': 2, 'canceled_24h': 1, 'last_done': None,
                  'last_crashes': [{'id': 1, 'label': 'Train <b>model</b>', 'method': 'core.tasks.train',
                                    'done_at': None, 'error': 'CUDA out of memory'}]},
        'storage': {'status': 'warning', 'media': {'status': 'warning', 'total': 1000, 'free': 100,
                                                   'used_percent': 90.0}},
    },
}


class SeamsTestCase(SimpleTestCase):
    """Fails when upstream moves what these pages build on."""

    def test_our_views_take_upstreams_urls(self):
        self.assertIs(resolve(reverse('home')).func.view_class, Home)
        self.assertIs(resolve(reverse('quotas-leaderboard')).func.view_class, Leaderboard)
        self.assertIs(resolve(reverse('instance-status')).func, instance_status)

    def test_templates_exist(self):
        get_template(Home.template_name)
        get_template(Home.upstream_template_name)
        get_template(Leaderboard.template_name)
        get_template(Leaderboard.upstream_template_name)
        get_template('escr_custom/instance/status.html')
        get_template('instance_status.html')


class QuotaTestCase(SimpleTestCase):

    def test_levels(self):
        self.assertEqual(quota(None, None), {'used': 0, 'limit': None})
        self.assertEqual(quota(50, 100)['level'], '')
        self.assertEqual(quota(85, 100)['level'], 'warning')
        over = quota(150, 100)
        self.assertEqual((over['percentage'], over['level']), (100, 'critical'))
        self.assertEqual(quota(0, 0)['level'], 'critical')


class HomeTestCase(CoreFactoryTestCase):

    def test_visitors_get_our_page(self):
        response = self.client.get(reverse('home'))
        self.assertTemplateUsed(response, Home.template_name)
        self.assertContains(response, reverse('login'))
        self.assertContains(response, response.context['KRAKEN_VERSION'])

    def test_legacy_ui_keeps_upstreams_page(self):
        user = self.factory.make_user(legacy_mode=True)
        self.client.force_login(user)
        response = self.client.get(reverse('home'))
        self.assertTemplateUsed(response, Home.upstream_template_name)


class LeaderboardTestCase(CoreFactoryTestCase):

    def setUp(self):
        super().setUp()
        self.staff = self.factory.make_user(is_staff=True)
        self.client.force_login(self.staff)

    def test_staff_get_our_page(self):
        response = self.client.get(reverse('quotas-leaderboard'), {'sort': 'username'})
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, Leaderboard.template_name)
        sorted_columns = [c['key'] for c in response.context['columns'] if c['sorted']]
        self.assertEqual(sorted_columns, ['username'])
        self.assertContains(response, 'aria-sort="ascending"')
        self.assertContains(response, self.staff.username)

    @override_settings(DISABLE_QUOTAS=False)
    def test_a_user_over_a_quota_is_flagged(self):
        self.factory.make_user(username='heavy', quota_disk_storage=0)
        response = self.client.get(reverse('quotas-leaderboard'), {'q': 'heavy'})
        user = list(response.context['page_obj'])[0]
        self.assertEqual(user.disk['level'], 'critical')
        self.assertContains(response, 'data-level="critical"')

    def test_others_are_sent_to_log_in(self):
        self.client.force_login(self.factory.make_user())
        response = self.client.get(reverse('quotas-leaderboard'))
        self.assertEqual(response.status_code, 302)

    def test_legacy_ui_keeps_upstreams_page(self):
        self.staff.legacy_mode = True
        self.staff.save()
        response = self.client.get(reverse('quotas-leaderboard'))
        self.assertTemplateUsed(response, QuotasLeaderboard.template_name)


@mock.patch('escriptorium.status.get_status', return_value=STATUS)
class InstanceStatusTestCase(CoreFactoryTestCase):

    def setUp(self):
        super().setUp()
        self.admin = self.factory.make_user(is_staff=True, is_superuser=True)
        self.client.force_login(self.admin)

    def test_superusers_get_our_page(self, get_status):
        response = self.client.get(reverse('instance-status'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'escr_custom/instance/status.html')
        self.assertContains(response, 'Something is broken')
        self.assertContains(response, 'Recognition training')
        self.assertContains(response, 'No worker answered.')
        self.assertContains(response, '25%')
        self.assertContains(response, 'Train &lt;b&gt;model&lt;/b&gt;')

    def test_staff_who_are_not_superusers_are_refused(self, get_status):
        self.client.force_login(self.factory.make_user(is_staff=True))
        self.assertEqual(self.client.get(reverse('instance-status')).status_code, 403)

    def test_visitors_are_sent_to_log_in(self, get_status):
        self.client.logout()
        self.assertEqual(self.client.get(reverse('instance-status')).status_code, 302)

    def test_legacy_ui_keeps_upstreams_page(self, get_status):
        self.admin.legacy_mode = True
        self.admin.save()
        response = self.client.get(reverse('instance-status'))
        self.assertTemplateUsed(response, 'instance_status.html')
