from unittest.mock import patch

from celery.exceptions import WorkerLostError
from celery.signals import task_failure

from core.models import DocumentPart, OcrModel
from core.tasks import segment, segtrain
from core.tests.factory import CoreFactoryTestCase
from reporting.models import TaskReport


class LostTaskTestCase(CoreFactoryTestCase):
    def setUp(self):
        super().setUp()
        self.part = self.factory.make_part()

    def make_report(self, task, **kwargs):
        report = TaskReport.objects.create(
            user=self.part.document.owner, label='Test', task_id='the-task', method=task.name,
            document=self.part.document, **kwargs)
        report.start()
        return report

    def fail_task(self, task, exception, **kwargs):
        # what the main process of a worker does when a child process is gone
        with patch('reporting.tasks.close_old_connections'):  # would end the transaction of the test
            task_failure.send(sender=task, task_id='the-task', exception=exception, args=[], kwargs=kwargs,
                              traceback=None, einfo=None)

    def test_segmentation_killed(self):
        self.part.workflow_state = DocumentPart.WORKFLOW_STATE_SEGMENTING
        self.part.save()
        report = self.make_report(segment, document_part=self.part)
        self.fail_task(segment, WorkerLostError('signal 9 (SIGKILL)'), instance_pks=[self.part.pk])
        report.refresh_from_db()
        self.assertEqual(report.workflow_state, TaskReport.WORKFLOW_STATE_ERROR)
        self.assertIsNotNone(report.done_at)
        self.assertIn('SIGKILL', report.messages)
        self.part.refresh_from_db()
        self.assertEqual(self.part.workflow_state, DocumentPart.WORKFLOW_STATE_CONVERTED)

    def test_training_killed(self):
        model = self.factory.make_model(self.part.document, job=OcrModel.MODEL_JOB_SEGMENT)
        model.training = True
        model.save()
        report = self.make_report(segtrain, ocr_model=model)
        self.fail_task(segtrain, WorkerLostError('signal 9 (SIGKILL)'), model_pk=model.pk)
        report.refresh_from_db()
        self.assertEqual(report.workflow_state, TaskReport.WORKFLOW_STATE_ERROR)
        model.refresh_from_db()
        self.assertFalse(model.training)

    def test_other_errors_are_left_to_task_postrun(self):
        report = self.make_report(segment, document_part=self.part)
        self.fail_task(segment, ValueError(), instance_pks=[self.part.pk])
        report.refresh_from_db()
        self.assertEqual(report.workflow_state, TaskReport.WORKFLOW_STATE_STARTED)
