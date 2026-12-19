"""
My Tasks and a task's page (escr_custom.tasks). Run with our settings:

    DJANGO_SETTINGS_MODULE=apps.escr_custom.settings python manage.py test escr_custom
"""
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.template.loader import get_template
from django.test import SimpleTestCase, override_settings
from django.urls import resolve, reverse
from django.utils import timezone
from escr_custom.remote.models import RemoteTrainingJob as Job
from escr_custom.tasks.views import DAYS, MyTasks, TaskDetail, nice_axis, rental_display
from escr_custom.templatetags.escr_ui import breadcrumbs, icon, minutes
from escr_custom.training import stopping

from core.models import OcrModel
from core.tests.factory import CoreFactoryTestCase
from reporting import views as upstream
from reporting.models import TaskReport


class UpstreamSeamsTestCase(SimpleTestCase):
    """Fails when upstream moves what our pages build on."""

    def test_our_views_take_upstreams_urls(self):
        self.assertIs(resolve('/quotas/').func.view_class, MyTasks)
        self.assertIs(resolve('/quotas/1/').func.view_class, TaskDetail)
        self.assertEqual(reverse('report-list'), '/quotas/')
        self.assertEqual(reverse('report-detail', kwargs={'pk': 1}), '/quotas/1/')

    def test_upstream_views_and_templates_exist(self):
        self.assertTrue(issubclass(MyTasks, upstream.ReportList))
        self.assertTrue(issubclass(TaskDetail, upstream.ReportDetail))
        for view in (MyTasks, TaskDetail):
            get_template(view.template_name)
            get_template(view.upstream_template_name)


class HelpersTestCase(SimpleTestCase):

    def test_breadcrumbs(self):
        self.assertEqual(
            breadcrumbs('Teams', '/profile/teams/', 'A & B'),
            '<script id="escr-breadcrumbs" type="application/json">'
            '[{"title": "Teams", "href": "/profile/teams/"}, {"title": "A \\u0026 B"}]</script>')

    def test_nice_axis(self):
        self.assertEqual(nice_axis(0), (2, 1))
        self.assertEqual(nice_axis(3), (4, 2))
        self.assertEqual(nice_axis(6), (10, 5))
        self.assertEqual(nice_axis(14), (20, 10))
        self.assertEqual(nice_axis(150), (200, 100))

    def test_minutes(self):
        self.assertEqual(minutes(None), '0')
        self.assertEqual(minutes(0.001), '<0.01')
        self.assertEqual(minutes(1.234), '1.23')
        self.assertEqual(minutes(12.34), '12.3')
        self.assertEqual(minutes(1234.5), '1,234')

    def test_icon(self):
        self.assertIn('aria-hidden="true"', icon('cpu', 14))
        self.assertIn('width="14"', icon('cpu', 14))


class MyTasksTestCase(CoreFactoryTestCase):

    def setUp(self):
        super().setUp()
        self.user = self.factory.make_user()
        self.client.force_login(self.user)

    def report(self, state, days_ago=0, method='core.tasks.segment', **kwargs):
        when = timezone.now() - timedelta(days=days_ago)
        report = TaskReport.objects.create(
            user=self.user, label='A task', method=method, workflow_state=state,
            started_at=when, cpu_cost=kwargs.pop('cpu_cost', 1), **kwargs)
        TaskReport.objects.filter(pk=report.pk).update(queued_at=when)
        return report

    def test_summary(self):
        self.report(TaskReport.WORKFLOW_STATE_DONE)
        self.report(TaskReport.WORKFLOW_STATE_DONE, days_ago=1)
        self.report(TaskReport.WORKFLOW_STATE_ERROR, days_ago=1)
        self.report(TaskReport.WORKFLOW_STATE_STARTED)
        # not in the list (upstream leaves these out), but in the CPU time
        self.report(TaskReport.WORKFLOW_STATE_DONE, method='core.tasks.convert', cpu_cost=5)
        # too old for the chart
        self.report(TaskReport.WORKFLOW_STATE_DONE, days_ago=DAYS + 2)

        response = self.client.get(reverse('report-list'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, MyTasks.template_name)
        context = response.context

        chart = context['chart']
        self.assertEqual(len(chart), DAYS)
        self.assertTrue(chart[-1]['is_today'])
        self.assertEqual(chart[-1]['total'], 2)
        self.assertEqual(chart[-2]['total'], 2)
        self.assertEqual(context['chart_total'], 4)
        self.assertEqual(context['chart_ticks'], [2, 1, 0])
        self.assertEqual(chart[-1]['height'], 100)

        outcomes = {outcome['key']: outcome['count'] for outcome in context['outcomes']}
        self.assertEqual(outcomes, {'finished': 2, 'active': 1, 'failed': 1, 'canceled': 0})

        cpu = context['usage_meters'][0]
        self.assertEqual(cpu['kind'], 'cpu')
        self.assertEqual(cpu['bars'][-1]['value'], 7)
        self.assertTrue(cpu['bars'][-1]['in_quota_window'])
        self.assertFalse(cpu['bars'][0]['in_quota_window'])

        self.assertEqual(context['disk']['total'], self.user.calc_disk_usage())
        self.assertContains(response, 'escr-chart-col')

    def test_empty(self):
        response = self.client.get(reverse('report-list'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['chart_total'], 0)
        self.assertContains(response, 'No tasks in the last')

    def test_legacy_ui_keeps_upstreams_page(self):
        self.user.legacy_mode = True
        self.user.save()
        response = self.client.get(reverse('report-list'))
        self.assertTemplateUsed(response, MyTasks.upstream_template_name)
        self.assertNotIn('chart', response.context)


class TaskDetailTestCase(CoreFactoryTestCase):

    def setUp(self):
        super().setUp()
        self.user = self.factory.make_user()
        self.client.force_login(self.user)

    def test_detail(self):
        now = timezone.now()
        report = TaskReport.objects.create(
            user=self.user, label='Train', workflow_state=TaskReport.WORKFLOW_STATE_DONE,
            started_at=now, done_at=now + timedelta(minutes=3), messages='All good')
        response = self.client.get(reverse('report-detail', kwargs={'pk': report.pk}))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, TaskDetail.template_name)
        self.assertEqual(response.context['ran'], timedelta(minutes=3))
        self.assertContains(response, 'All good')
        self.assertContains(response, '<script id="escr-breadcrumbs" type="application/json">'
                                      '[{"title": "My Tasks", "href": "/quotas/"}, {"title": "Train"}]</script>',
                            html=False)

    def test_someone_elses_task(self):
        report = TaskReport.objects.create(user=self.factory.make_user(), label='Theirs')
        response = self.client.get(reverse('report-detail', kwargs={'pk': report.pk}))
        self.assertEqual(response.status_code, 404)


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class StopTrainingTestCase(CoreFactoryTestCase):
    """The stop asked is kept in the cache: one of the tests' own, emptied
    for each (the shared one would keep a test's stop for the next)."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.user = self.factory.make_user()
        self.client.force_login(self.user)

    def training(self, state=TaskReport.WORKFLOW_STATE_STARTED, **kwargs):
        attrs = dict(user=self.user, label='Train', task_id='task-s', workflow_state=state,
                     method='core.tasks.train_from_collection')
        attrs.update(kwargs)
        return TaskReport.objects.create(**attrs)

    def stop(self, report):
        return self.client.post(reverse('training-stop', kwargs={'pk': report.pk}))

    def test_a_running_training_ends_after_its_epoch(self):
        report = self.training()
        page = self.client.get(reverse('report-detail', kwargs={'pk': report.pk}))
        self.assertContains(page, 'Stop training')
        self.assertRedirects(self.stop(report), reverse('report-detail', kwargs={'pk': report.pk}),
                             fetch_redirect_response=False)
        self.assertTrue(stopping.requested('task-s'))
        report.refresh_from_db()
        self.assertIn('Stop asked by user', report.messages)
        page = self.client.get(reverse('report-detail', kwargs={'pk': report.pk}))
        self.assertContains(page, 'Stopping after this epoch')

    def test_a_queued_training_is_canceled(self):
        report = self.training(TaskReport.WORKFLOW_STATE_QUEUED)
        with mock.patch('reporting.models.app.control.revoke') as revoke:
            self.stop(report)
        revoke.assert_called_once_with('task-s', terminate=True)
        report.refresh_from_db()
        self.assertEqual(report.workflow_state, TaskReport.WORKFLOW_STATE_CANCELED)
        self.assertFalse(stopping.requested('task-s'))

    def test_on_runpod_before_its_first_epoch_it_is_canceled(self):
        for status in (Job.STARTING, Job.RUNNING):
            report = self.training(ocr_model=self.model())
            job = Job.objects.create(user=self.user, task_id='task-s', status=status)
            with mock.patch('reporting.models.app.control.revoke') as revoke:
                self.stop(report)
            revoke.assert_called_once_with('task-s', terminate=True)
            job.refresh_from_db()
            report.refresh_from_db()
            self.assertEqual((job.status, report.workflow_state),
                             (Job.CANCELED, TaskReport.WORKFLOW_STATE_CANCELED))
            self.assertFalse(report.ocr_model.training)
            self.assertFalse(stopping.requested('task-s'))
            job.delete()

    def test_on_runpod_after_an_epoch_it_stops_now(self):
        report = self.training()
        job = Job.objects.create(user=self.user, task_id='task-s', status=Job.RUNNING,
                                 events=[{'epoch': 0, 'metrics': {}, 'files': ['checkpoint_epoch=0.ckpt']}])
        self.stop(report)
        self.assertTrue(stopping.requested('task-s'))
        job.refresh_from_db()
        self.assertEqual(job.status, Job.RUNNING)  # its worker ends it, with its best epoch
        report.refresh_from_db()
        self.assertIn('it ends now', report.messages)
        page = self.client.get(reverse('report-detail', kwargs={'pk': report.pk}))
        self.assertContains(page, 'Stopping')
        self.assertNotContains(page, 'Stopping after this epoch')

    def model(self, **kwargs):
        return OcrModel.objects.create(name='m', owner=kwargs.pop('owner', self.user), file_size=0,
                                       job=OcrModel.MODEL_JOB_RECOGNIZE, training=True, **kwargs)

    def stop_model(self, model, next_url='/models/'):
        return self.client.post(reverse('model-cancel-training', kwargs={'pk': model.pk}) + f'?next={next_url}')

    def test_its_model_stops_it_as_its_task_page(self):
        model = self.model()
        self.training(ocr_model=model)
        self.assertRedirects(self.stop_model(model), '/models/', fetch_redirect_response=False)
        self.assertTrue(stopping.requested('task-s'))
        model.refresh_from_db()
        self.assertTrue(model.training)  # until it saves its best model

    def test_its_model_cancels_it_while_it_waits_its_turn(self):
        model = self.model()
        job = Job.objects.create(user=self.user, model=model, status=Job.WAITING, held={'task': 'train'})
        self.stop_model(model)
        job.refresh_from_db()
        model.refresh_from_db()
        self.assertEqual((job.status, job.held), (Job.CANCELED, {}))
        self.assertFalse(model.training)

    def test_only_its_owner_stops_a_model_and_only_back_here(self):
        theirs = self.model(owner=self.factory.make_user())
        self.assertEqual(self.stop_model(theirs).status_code, 404)
        theirs.refresh_from_db()
        self.assertTrue(theirs.training)
        self.assertRedirects(self.stop_model(self.model(), 'https://evil.example/'),
                             reverse('user-models'), fetch_redirect_response=False)

    def test_a_training_on_runpod_says_what_it_does_until_its_first_epoch(self):
        job = Job.objects.create(user=self.user, status=Job.QUEUED, message=Job.PREPARING)
        self.assertEqual(rental_display(job, timezone.now())['note'], Job.PREPARING)
        job.status, job.message = Job.RUNNING, Job.LOADING
        self.assertEqual(rental_display(job, timezone.now())['note'], Job.LOADING)
        job.events = [{'epoch': 0, 'metrics': {'val_metric': 0.5}}]
        self.assertEqual(rental_display(job, timezone.now())['note'], '')
        job.status, job.message = Job.FAILED, 'It broke.'
        self.assertEqual(rental_display(job, timezone.now())['note'], '')

    def test_only_ones_own_running_trainings(self):
        theirs = self.training(user=self.factory.make_user())
        other_task = self.training(method='core.tasks.segment')
        ended = self.training(TaskReport.WORKFLOW_STATE_DONE)
        for report in (theirs, other_task, ended):
            self.assertEqual(self.stop(report).status_code, 404)
        page = self.client.get(reverse('report-detail', kwargs={'pk': ended.pk}))
        self.assertNotContains(page, 'Stop training')
        self.assertFalse(stopping.requested('task-s'))
