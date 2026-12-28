"""
Training runs (escr_custom/runs): each epoch's figures recorded through the
training hooks, and the pages that show them.
"""
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from escr_custom.remote.bundle import (
    TRAIN_ACCURACY,
    VAL_LOSS,
    epoch_metrics,
    plateau_rule,
    training_accuracy,
    validation_loss,
)
from escr_custom.runs import recorder
from escr_custom.runs.display import chart, run_display, settings_display, status_of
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

    def test_training_accuracy_leaves_other_trainings_alone(self):
        logged = []
        module = type('Segmenter', (), {'log': lambda self, *args, **kwargs: logged.append(args)})()
        trainer = type('Trainer', (), {'sanity_checking': False, 'datamodule': object()})()
        callback = training_accuracy()
        callback.on_validation_epoch_end(trainer, module)
        callback.on_validation_epoch_end(trainer, module)
        self.assertTrue(callback.off)
        self.assertEqual(logged, [])
        self.assertEqual(TRAIN_ACCURACY, 'train_accuracy')

    def test_validation_loss_is_krakens_loss_on_the_validations_own_outputs(self):
        import torch

        class Net(torch.nn.Module):
            criterion = torch.nn.CTCLoss(reduction='sum', zero_infinity=True)

            def forward(self, x, seq_lens):
                return x, seq_lens

        logged = []
        module = type('Recognizer', (), {'net': Net(), 'log': lambda self, *args, **kwargs: logged.append(args)})()
        trainer = type('Trainer', (), {'sanity_checking': False})()
        callback = validation_loss()
        callback.on_validation_epoch_start(trainer, module)
        torch.manual_seed(0)
        batches = []
        for lines in (2, 1):
            batch = {'image': torch.randn(lines, 5, 1, 8), 'seq_lens': torch.full((lines,), 8),
                     'target': torch.tensor([1, 2, 3] * lines), 'target_lens': torch.full((lines,), 3)}
            module.net.forward(batch['image'], batch['seq_lens'])  # as kraken's validation_step
            callback.on_validation_batch_end(trainer, module, None, batch, 0)
            batches.append(batch)
        callback.on_validation_epoch_end(trainer, module)

        def loss(batch):
            return float(Net.criterion(batch['image'].squeeze(2).log_softmax(1).permute(2, 0, 1),
                                       batch['target'], batch['seq_lens'], batch['target_lens']))
        # per batch, averaged over the lines as kraken's train_loss
        expected = (loss(batches[0]) * 2 + loss(batches[1])) / 3
        self.assertEqual(logged[0][0], VAL_LOSS)
        self.assertAlmostEqual(logged[0][1], expected, places=5)
        self.assertNotIn('forward', vars(module.net))

    def test_validation_loss_leaves_other_trainings_alone(self):
        import torch

        net = torch.nn.Module()
        net.criterion = torch.nn.BCEWithLogitsLoss()
        logged = []
        module = type('Segmenter', (), {'net': net, 'log': lambda self, *args, **kwargs: logged.append(args)})()
        trainer = type('Trainer', (), {'sanity_checking': False})()
        callback = validation_loss()
        callback.on_validation_epoch_start(trainer, module)
        callback.on_validation_epoch_end(trainer, module)
        self.assertTrue(callback.off)
        self.assertEqual(logged, [])
        self.assertNotIn('forward', vars(net))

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

    def test_the_trainers_epoch_limits_are_recorded(self):
        # kraken's VGSL config says -1: the trainer has the limits
        kwargs = {'callbacks': []}
        pk = recorder.begin(kwargs, 'recognition', 'task-1')
        config = type('Config', (), {})()
        config.epochs, config.min_epochs, config.batch_size, config.quit, config.lag = -1, 0, 8, 'early', 10
        trainer = type('Trainer', (), {'min_epochs': 5, 'max_epochs': 100})()
        kwargs['callbacks'][-1].on_fit_start(trainer, type('Module', (), {'hparams': {'config': config}})())
        shown = {str(label): value for label, value in settings_display(TrainingRun.objects.get(pk=pk).settings)}
        self.assertEqual((shown['Epochs at most'], shown['Epochs at least'], shown['Batch size']), (100, 5, 8))
        self.assertEqual(shown['Patience (epochs)'], 10)

    def test_patience_only_shows_when_it_stops_early(self):
        shown = dict(settings_display({'hyperparameters': {'quit': 'fixed', 'lag': 10, 'epochs': -1}}))
        self.assertEqual([str(value) for value in shown.values()], ['after its last epoch'])

    def plateau_cuts(self, cers, patience):
        """The epochs (from 1) after which kraken's own schedule lowers the
        learning rate, in a real fit whose validations give these CERs."""
        import torch
        from kraken.configs import VGSLRecognitionTrainingConfig
        from kraken.train.utils import configure_optimizer_and_lr_scheduler
        from kraken.train.vgsl import VGSLRecognitionModel
        from lightning.pytorch import LightningModule, Trainer
        from torch.utils.data import DataLoader, TensorDataset
        rates = []

        class Recognizer(LightningModule):
            val_cer = None
            lr_scheduler_step = VGSLRecognitionModel.lr_scheduler_step

            def __init__(self):
                super().__init__()
                self.save_hyperparameters({'config': VGSLRecognitionTrainingConfig(
                    schedule='reduceonplateau', rop_patience=patience, rop_factor=0.3)})
                self.layer = torch.nn.Linear(1, 1)

            def training_step(self, batch, index):
                return self.layer(batch[0]).sum()

            def validation_step(self, batch, index):
                self.log('val_metric', 1 - cers[self.current_epoch] / 100)

            def on_train_epoch_end(self):
                rates.append(self.trainer.optimizers[0].param_groups[0]['lr'])

            def configure_optimizers(self):
                return configure_optimizer_and_lr_scheduler(self.hparams.config, self.parameters(), 2)

        loader = DataLoader(TensorDataset(torch.ones(2, 1)))
        Trainer(accelerator='cpu', max_epochs=len(cers), logger=False, enable_checkpointing=False,
                enable_progress_bar=False, enable_model_summary=False, num_sanity_val_steps=0,
                callbacks=[plateau_rule()]).fit(Recognizer(), loader, loader)
        return [n + 1 for n in range(len(rates)) if rates[n] < (rates[n - 1] if n else 0.001)]

    def test_the_learning_rate_drops_when_the_cer_only_creeps(self):
        # a real training's CERs: kraken's rule never lowered its learning rate
        cers = [100] * 8 + [83, 71.5, 61.7, 53.5, 46.5, 40.6, 35.6, 31.4, 27.8, 24.7, 22.2, 20, 18.2, 16.6,
                            15.3, 14.2, 13.2, 12.4, 11.7, 11.2, 10.7, 10.3, 9.9, 9.6, 9.4, 9.2, 9, 8.8, 8.7,
                            8.6, 8.5, 8.4]
        self.assertEqual(self.plateau_cuts(cers, 3), [38])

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
        # a recognition trained here: its validation loss and training accuracy measured, recorded, stoppable
        self.assertEqual([type(c).__name__ for c in made['callbacks']],
                         ['ValidationLoss', 'TrainingAccuracy', 'Recorder', 'PlateauRule', 'StopWhenAsked'])
        self.assertIsInstance(made['callbacks'][2], recorder.Recorder)
        self.assertEqual(TrainingRun.objects.get().kind, 'recognition')
        hooks._end(task=task, state='SUCCESS')
        self.assertEqual(TrainingRun.objects.get().status, TrainingRun.DONE)


class DisplayTestCase(CoreFactoryTestCase):

    def run_with(self, epochs, **fields):
        run = TrainingRun(kind='recognition', max_epochs=10, **fields)
        run.started_at = run.updated_at = timezone.now()
        run.epochs = [{'epoch': n, 'seconds': 60, 'metrics': {
            'val_accuracy': 0.9 + n / 100, 'val_word_accuracy': 0.8, 'val_metric': 0.9 + n / 100,
            'train_accuracy': 0.95 + n / 100, 'train_loss_epoch': 5 - n}} for n in range(epochs)]
        return run

    def test_charts_and_figures(self):
        display = run_display(self.run_with(4, best_epoch=3, best_metric=0.93))
        accuracy = display['accuracy_chart']
        # recognition's learning curve: its CER on validation and training lines, from 0 up
        self.assertEqual([s['label'] for s in accuracy['series']], ['Validation', 'Training'])
        self.assertEqual(accuracy['ticks'], ['10%', '5%', '0%'])
        self.assertTrue(accuracy['columns'][3]['best'])
        self.assertEqual((display['best_main'], display['main_short']), ('7.0%', 'CER'))
        self.assertEqual(display['table_heads'][:3], ['CER', 'Training CER', 'WER'])
        self.assertEqual(display['verdict']['level'], 'good')
        self.assertEqual(display['loss_chart']['ticks'], ['5', '2.5', '0'])
        # no validation loss: the training loss keeps the training's line
        self.assertEqual([(s['label'], s['index']) for s in display['loss_chart']['series']],
                         [('Training loss', 2)])
        self.assertEqual(display['remaining'], timedelta(minutes=6))
        self.assertEqual(len(display['table']), 4)

    def test_validation_and_training_keep_their_lines_in_both_charts(self):
        run = self.run_with(3)
        for entry in run.epochs:
            entry['metrics']['val_loss'] = 6.0
        display = run_display(run)
        for name in ('accuracy_chart', 'loss_chart'):
            self.assertEqual([s['index'] for s in display[name]['series']], [1, 2])
        self.assertEqual([s['label'] for s in display['loss_chart']['series']], ['Validation loss', 'Training loss'])
        self.assertEqual([p['index'] for p in display['loss_chart']['columns'][0]['points']], [1, 2])

    def test_validation_worse_while_training_better_is_overfitting(self):
        run = self.run_with(0)
        run.epochs = [{'epoch': n, 'metrics': {'val_accuracy': val, 'train_accuracy': train}}
                      for n, (val, train) in enumerate([(0.80, 0.80), (0.90, 0.92), (0.89, 0.95),
                                                        (0.88, 0.97), (0.87, 0.99)])]
        self.assertEqual(run_display(run)['verdict']['level'], 'warning')
        for entry in run.epochs:
            del entry['metrics']['train_accuracy']
        verdict = run_display(run)['verdict']
        self.assertEqual(verdict['level'], 'neutral')
        self.assertIn('since epoch 2', str(verdict['text']))

    def test_a_training_with_only_krakens_score_shows_it(self):
        run = TrainingRun(kind='segmentation', best_epoch=1, best_metric=0.8)
        run.started_at = run.updated_at = timezone.now()
        run.epochs = [{'epoch': n, 'metrics': {'val_metric': 0.7 + n / 10}} for n in range(2)]
        display = run_display(run)
        self.assertEqual((display['main_short'], display['best_main'], display['last_main']),
                         ('Validation score', '80.0%', '80.0%'))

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
        self.assertContains(self.client.get(reverse('training-run', args=[self.run.pk])), 'Every epoch')
        self.assertEqual(self.client.get(reverse('training-run', args=[self.theirs.pk])).status_code, 404)

    def test_a_training_task_is_its_report(self):
        report = TaskReport.objects.create(user=self.user, label='Train', task_id='task-1',
                                           method='core.tasks.train')
        self.run.task_id = 'task-1'
        self.run.best_epoch, self.run.best_metric = 0, 0.5
        self.run.save()
        self.client.force_login(self.user)
        task_page = reverse('report-detail', args=[report.pk])
        self.assertRedirects(self.client.get(reverse('training-run', args=[self.run.pk])), task_page)
        self.assertContains(self.client.get(reverse('training-runs')), f'href="{task_page}"')
        page = self.client.get(task_page)
        self.assertContains(page, 'Every epoch')
        self.assertContains(page, 'Learning curve')
        self.assertContains(self.client.get(reverse('report-list')), 'best CER 50.0%')

    def test_deleting_a_run_of_mine_once_it_ended(self):
        from core.models import OcrModel
        self.client.force_login(self.user)
        delete = reverse('training-run-delete', args=[self.run.pk])
        # still training: no button, and refused
        self.assertNotContains(self.client.get(reverse('training-runs')), delete)
        self.assertRedirects(self.client.post(delete), reverse('training-runs'))
        self.assertTrue(TrainingRun.objects.filter(pk=self.run.pk).exists())
        model = OcrModel.objects.create(name='kept', owner=self.user, job=OcrModel.MODEL_JOB_RECOGNIZE, file_size=0)
        self.run.model, self.run.status = model, TrainingRun.DONE
        self.run.save()
        self.assertContains(self.client.get(reverse('training-runs')), delete)
        self.assertEqual(self.client.get(delete).status_code, 405)
        self.assertRedirects(self.client.post(delete), reverse('training-runs'))
        self.assertFalse(TrainingRun.objects.filter(pk=self.run.pk).exists())
        self.assertTrue(OcrModel.objects.filter(pk=model.pk).exists())

    def test_someone_elses_run_cannot_be_deleted(self):
        self.theirs.status = TrainingRun.DONE
        self.theirs.save()
        self.client.force_login(self.factory.make_user(is_staff=True))
        self.assertEqual(self.client.post(reverse('training-run-delete', args=[self.theirs.pk])).status_code, 404)
        self.assertTrue(TrainingRun.objects.filter(pk=self.theirs.pk).exists())

    def test_staff_see_a_task_they_cannot_open_on_the_run_page(self):
        TaskReport.objects.create(user=self.other, label='Train', task_id='task-2')
        self.theirs.task_id = 'task-2'
        self.theirs.save()
        self.client.force_login(self.factory.make_user(is_staff=True))
        self.assertContains(self.client.get(reverse('training-run', args=[self.theirs.pk])), 'Theirs')
