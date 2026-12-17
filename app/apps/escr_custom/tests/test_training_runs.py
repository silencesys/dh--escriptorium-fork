"""
Training runs (escr_custom/runs): each epoch's figures recorded through the
training hooks, and the pages that show them.
"""
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from escr_custom.remote.bundle import epoch_metrics
from escr_custom.runs import recorder
from escr_custom.runs.display import chart, run_display, status_of
from escr_custom.runs.models import TrainingRun
from escr_custom.training import hooks

from core.tests.factory import CoreFactoryTestCase
from reporting.models import TaskReport


class FakeTrainer:
    def __init__(self, epoch, logged, callback):
        self.current_epoch = epoch
        self.logged_metrics = logged
        self.callback_metrics = callback
        self.max_epochs = 20


class Feedback:
    """Upstream's FrontendFeedback, as far as the recorder reads it."""

    def __init__(self, model):
        self.es_model = model


class RecorderTestCase(CoreFactoryTestCase):

    def setUp(self):
        super().setUp()
        self.user = self.factory.make_user()
        self.report = TaskReport.objects.create(user=self.user, label='Train', task_id='task-1')

    def test_epoch_figures_take_the_epochs_mean_loss(self):
        trainer = FakeTrainer(0, {'val_accuracy': 0.5, 'train_loss_step': 9.0},
                              {'train_loss': 3.0, 'train_loss_epoch': 3.0})
        metrics = epoch_metrics(trainer, 12.0)
        self.assertEqual(metrics['train_loss_epoch'], 3.0)
        self.assertEqual(metrics['val_accuracy'], 0.5)
        self.assertEqual(metrics['escr_epoch_seconds'], 12.0)
        self.assertEqual(metrics['escr_max_epochs'], 20)

    def test_a_training_task_records_its_epochs(self):
        kwargs = {'max_epochs': 20, 'callbacks': [Feedback(None)]}
        pk = recorder.begin(kwargs, 'recognition', 'task-1', 'TorchVGSLModel',
                            {'config': {'lrate': 0.001}, 'batch_size': 16})
        callback = kwargs['callbacks'][-1]
        self.assertIsInstance(callback, recorder.Recorder)
        for epoch, accuracy in enumerate((0.5, 0.8, 0.7)):
            callback.on_train_epoch_end(FakeTrainer(epoch, {'val_accuracy': accuracy, 'val_metric': accuracy},
                                                    {'train_loss': 3.0 - epoch}), None)
        recorder.finish('task-1', 'SUCCESS')
        run = TrainingRun.objects.get(pk=pk)
        self.assertEqual(run.user, self.user)
        self.assertEqual(run.status, TrainingRun.DONE)
        self.assertEqual([e['epoch'] for e in run.epochs], [0, 1, 2])
        self.assertEqual((run.best_epoch, run.best_metric), (1, 0.8))
        self.assertEqual(run.max_epochs, 20)
        self.assertEqual(run.settings['options'], {'lrate': 0.001, 'batch_size': 16})

    def test_outside_a_task_nothing_is_recorded(self):
        kwargs = {'callbacks': []}
        self.assertIsNone(recorder.begin(kwargs, 'recognition', None))
        self.assertEqual(kwargs['callbacks'], [])

    def test_a_failed_task_ends_its_runs(self):
        recorder.begin({}, 'segmentation', 'task-1')
        recorder.finish('task-1', 'FAILURE', 'Out of memory')
        run = TrainingRun.objects.get()
        self.assertEqual((run.status, run.message), (TrainingRun.FAILED, 'Out of memory'))

    def test_the_hooks_record_every_training(self):
        task = type('Task', (), {'name': 'core.tasks.train'})()
        self.addCleanup(hooks._current.update, {'task_id': None, 'kind': None})
        hooks._start(task=task, kwargs={}, task_id='task-1')
        made = hooks._wrap_trainer(lambda **kwargs: kwargs)(callbacks=[])
        self.assertIsInstance(made['callbacks'][-1], recorder.Recorder)
        self.assertEqual(TrainingRun.objects.get().kind, 'recognition')
        hooks._end(task=task, state='SUCCESS')
        self.assertEqual(TrainingRun.objects.get().status, TrainingRun.DONE)


class DisplayTestCase(CoreFactoryTestCase):

    def run_with(self, epochs, **fields):
        run = TrainingRun(kind='recognition', max_epochs=10, **fields)
        run.started_at = run.updated_at = timezone.now()
        run.epochs = [{'epoch': n, 'seconds': 60, 'metrics': {
            'val_accuracy': 0.9 + n / 100, 'val_word_accuracy': 0.8, 'val_metric': 0.9 + n / 100,
            'train_loss_epoch': 5 - n}} for n in range(epochs)]
        return run

    def test_charts_and_figures(self):
        display = run_display(self.run_with(4, best_epoch=3, best_metric=0.93))
        accuracy = display['accuracy_chart']
        self.assertEqual([s['label'] for s in accuracy['series']], ['Character accuracy', 'Word accuracy'])
        # the accuracy axis starts near the lowest figure
        self.assertEqual(accuracy['ticks'], ['100%', '90%', '80%'])
        self.assertTrue(accuracy['columns'][3]['best'])
        self.assertEqual(display['loss_chart']['ticks'], ['5', '2.5', '0'])
        self.assertEqual(display['remaining'], timedelta(minutes=6))
        self.assertEqual(len(display['table']), 4)

    def test_no_epochs_no_charts(self):
        display = run_display(self.run_with(0))
        self.assertIsNone(display['accuracy_chart'])
        self.assertIsNone(chart(None, [], (('val_loss', 'x'),), False))

    def test_a_running_run_takes_its_tasks_end(self):
        run = self.run_with(1)
        report = TaskReport(workflow_state=TaskReport.WORKFLOW_STATE_CANCELED)
        self.assertEqual(status_of(run, report), TrainingRun.CANCELED)
        run.updated_at = timezone.now() - timedelta(days=1)
        self.assertEqual(status_of(run), 'lost')


class PagesTestCase(CoreFactoryTestCase):

    def setUp(self):
        super().setUp()
        self.user = self.factory.make_user()
        self.other = self.factory.make_user()
        self.run = TrainingRun.objects.create(user=self.user, model_name='Mine', kind='recognition',
                                              epochs=[{'epoch': 0, 'metrics': {'val_accuracy': 0.5}}])
        self.theirs = TrainingRun.objects.create(user=self.other, model_name='Theirs', kind='segmentation')

    def test_list_shows_only_mine(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('training-runs'))
        self.assertContains(response, 'Mine')
        self.assertNotContains(response, 'Theirs')

    def test_detail_and_its_owner(self):
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('training-run', args=[self.run.pk])), 'Character accuracy')
        self.assertEqual(self.client.get(reverse('training-run', args=[self.theirs.pk])).status_code, 404)
