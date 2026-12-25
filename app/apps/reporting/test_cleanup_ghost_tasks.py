import json
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone

from core.tests.factory import CoreFactoryTestCase
from reporting.management.commands import cleanup_ghost_tasks
from reporting.models import TaskReport

QUEUED = TaskReport.WORKFLOW_STATE_QUEUED
STARTED = TaskReport.WORKFLOW_STATE_STARTED
ERROR = TaskReport.WORKFLOW_STATE_ERROR


class CleanupGhostTasksTestCase(CoreFactoryTestCase):
    def make_report(self, state, age=120):
        report = TaskReport.objects.create(
            user=self.factory.make_user(), label='Test', task_id='the-task',
            method='core.tasks.segment', workflow_state=state)
        since = timezone.now() - timedelta(seconds=age)
        TaskReport.objects.filter(pk=report.pk).update(
            queued_at=since, started_at=since if state == STARTED else None)
        return report

    def state_after_cleanup(self, report, workers=frozenset(), queues=frozenset()):
        with patch.object(cleanup_ghost_tasks, 'worker_task_ids', return_value=workers), \
                patch.object(cleanup_ghost_tasks, 'queued_task_ids', return_value=queues):
            call_command('cleanup_ghost_tasks', verbosity=0)
        report.refresh_from_db()
        return report.workflow_state

    def test_lost_task_is_marked_as_crashed(self):
        for state in (QUEUED, STARTED):
            with self.subTest(state=state):
                report = self.make_report(state)
                self.assertEqual(self.state_after_cleanup(report), ERROR)
                self.assertIsNotNone(report.done_at)
                self.assertIn('cleanup_ghost_tasks', report.messages)

    def test_live_task_is_kept(self):
        for state in (QUEUED, STARTED):
            with self.subTest(state=state):
                self.assertEqual(
                    self.state_after_cleanup(self.make_report(state), workers={'the-task'}), state)
        self.assertEqual(
            self.state_after_cleanup(self.make_report(QUEUED), queues={'the-task'}), QUEUED)

    def test_nothing_is_cleaned_up_when_the_workers_or_the_broker_are_unknown(self):
        for state in (QUEUED, STARTED):
            with self.subTest(state=state):
                self.assertEqual(self.state_after_cleanup(self.make_report(state), workers=None), state)
        self.assertEqual(self.state_after_cleanup(self.make_report(QUEUED), queues=None), QUEUED)

    def test_recent_task_is_kept(self):
        for state in (QUEUED, STARTED):
            with self.subTest(state=state):
                self.assertEqual(self.state_after_cleanup(self.make_report(state, age=0)), state)

    def test_worker_task_ids(self):
        with patch.object(cleanup_ghost_tasks.app.control, 'inspect') as inspect:
            inspect.return_value.active.return_value = {'w1': [{'id': 'a'}], 'w2': []}
            inspect.return_value.reserved.return_value = {'w1': [], 'w2': [{'id': 'b'}]}
            self.assertEqual(cleanup_ghost_tasks.worker_task_ids(), {'a', 'b'})
            # what celery returns when no worker answers
            inspect.return_value.active.return_value = None
            self.assertIsNone(cleanup_ghost_tasks.worker_task_ids())

    @override_settings(CELERY_BROKER_URL='redis://localhost/0')
    def test_queued_task_ids(self):
        def message(task_id):
            return {'headers': {'id': task_id}}

        channel = MagicMock()
        channel.client.lrange.side_effect = (
            lambda queue, *args: [json.dumps(message('waiting')).encode()] if queue == 'gpu' else [])
        channel.client.hvals.return_value = [json.dumps([message('unacked'), '', 'gpu']).encode()]
        with patch.object(cleanup_ghost_tasks.app, 'broker_connection') as connection:
            connection.return_value.__enter__.return_value.channel.return_value = channel
            self.assertEqual(cleanup_ghost_tasks.queued_task_ids(), {'waiting', 'unacked'})
        channel.close.assert_called_once()
