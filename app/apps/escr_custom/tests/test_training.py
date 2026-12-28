"""
Run with our settings:

    DJANGO_SETTINGS_MODULE=apps.escr_custom.settings python manage.py test escr_custom
"""
import os
from unittest import mock

import numpy as np
from django.conf import settings
from django.core.cache import cache
from django.db.models import F
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from escr_custom.remote.session import Session
from escr_custom.training import hooks, stopping
from escr_custom.training.options import TrainingOptionsSerializer, split
from escr_custom.training.validation import DEFAULT_RULE, pick

from core import tasks
from core.models import DocumentPart, LineTranscription, VirtualCollection, VirtualCollectionItem
from core.tests.factory import CoreFactoryTestCase
from reporting.models import TaskGroup


class _Task:
    name = 'core.tasks.train_from_collection'


class _SegTask:
    name = 'core.tasks.segtrain_from_collection'


def validate(data, job='recognition', has_base_model=False, architecture=None):
    serializer = TrainingOptionsSerializer(
        data=data, context={'job': job, 'has_base_model': has_base_model, 'architecture': architecture})
    return serializer.is_valid(), serializer


class UpstreamSeamsTestCase(SimpleTestCase):
    """Fails when upstream renames what the hooks wrap: check hooks.py."""

    def test_seams_exist_and_are_wrapped(self):
        self.assertTrue(hooks.available())
        for name in hooks.SEAMS:
            self.assertTrue(hasattr(getattr(tasks, name), '__wrapped__'), name)

    def test_training_tasks_take_extra_kwargs(self):
        import inspect
        for name in ('train_from_collection', 'segtrain_from_collection'):
            params = inspect.signature(getattr(tasks, name).run).parameters.values()
            self.assertTrue(any(p.kind is p.VAR_KEYWORD for p in params), name)


class OptionsTestCase(SimpleTestCase):

    def test_empty_options_are_valid_and_change_nothing(self):
        ok, serializer = validate({})
        self.assertTrue(ok)
        parts = split(serializer.validated_data)
        self.assertEqual(parts['config'], {})
        self.assertEqual(parts['trainer'], {})
        self.assertIsNone(parts['architecture'])

    def test_server_settings_are_refused(self):
        for key in ('device', 'precision', 'num_workers'):
            ok, serializer = validate({'extra': {key: 1}})
            self.assertFalse(ok, key)

    def test_precision_only_on_runpod(self):
        ok, serializer = validate({'precision': 'bf16-mixed'})
        self.assertFalse(ok)
        self.assertIn('precision', serializer.errors)
        serializer = TrainingOptionsSerializer(data={'extra': {'precision': 'bf16-mixed'}},
                                               context={'job': 'recognition', 'on_gpu': True})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(split(serializer.validated_data)['trainer'], {'precision': 'bf16-mixed'})

    @override_settings(KRAKEN_TRAINING_BATCH_SIZE_MAX=32)
    def test_batch_size(self):
        ok, serializer = validate({'batch_size': 8})
        self.assertTrue(ok, serializer.errors)
        self.assertEqual(split(serializer.validated_data)['batch_size'], 8)
        # ketos's spelling, among the other settings
        ok, serializer = validate({'extra': {'B': '16'}})
        self.assertTrue(ok, serializer.errors)
        self.assertEqual(serializer.validated_data['batch_size'], 16)
        # up to the server's limit, recognition only
        self.assertFalse(validate({'batch_size': 33})[0])
        self.assertFalse(validate({'batch_size': 0})[0])
        self.assertFalse(validate({'batch_size': 8}, job='segmentation')[0])

    def test_unknown_extra_is_refused(self):
        ok, _ = validate({'extra': {'not_a_setting': 1}})
        self.assertFalse(ok)

    def test_named_settings_typed_as_extra(self):
        ok, serializer = validate({'extra': {'rop_patience': '7', 'momentum': '0.5'}})
        self.assertTrue(ok, serializer.errors)
        self.assertEqual(serializer.validated_data, {'rop_patience': 7, 'momentum': 0.5})

    def test_ketos_options(self):
        ok, serializer = validate({'extra': {
            'sched-patience': '10', 'augment': '', 'arch': 'ppocrv6', 'variant': 'tiny', 'height': '64',
        }})
        self.assertTrue(ok, serializer.errors)
        self.assertEqual(serializer.validated_data, {
            'rop_patience': 10, 'augment': True, 'architecture': 'ppocrv6',
            'extra': {'variant': 'tiny', 'height': 64},
        })

    def test_extra_values_take_the_defaults_type(self):
        ok, serializer = validate({'extra': {'normalize_whitespace': 'false'}})
        self.assertTrue(ok, serializer.errors)
        self.assertEqual(serializer.validated_data['extra'], {'normalize_whitespace': False})

    def test_min_epochs_above_epochs_is_refused(self):
        ok, _ = validate({'epochs': 5, 'min_epochs': 10})
        self.assertFalse(ok)

    def test_schedules_of_ppocrs_default_optimizer(self):
        # kraken fails on the others once the training has started
        plateau = {'schedule': 'reduceonplateau'}
        for refused, base in (({**plateau, 'architecture': 'ppocrv6'}, None), (plateau, 'PPOCRv6Model')):
            ok, serializer = validate(refused, has_base_model=bool(base), architecture=base)
            self.assertFalse(ok)
            self.assertIn('schedule', serializer.errors)
        for accepted in ({'schedule': 'cosine'}, {'schedule': 'constant'}, {**plateau, 'optimizer': 'AdamW'},
                         {**plateau, 'extra': {'optimizer': 'AdamW'}}):
            ok, serializer = validate({**accepted, 'architecture': 'ppocrv6'})
            self.assertTrue(ok, serializer.errors)
        self.assertTrue(validate(plateau)[0])
        self.assertTrue(validate(plateau, has_base_model=True, architecture='TorchVGSLModel')[0])
        self.assertTrue(validate(plateau, job='segmentation')[0])

    def test_recognition_only_options(self):
        self.assertFalse(validate({'architecture': 'ppocrv6'}, job='segmentation')[0])
        self.assertFalse(validate({'freeze_backbone': 10}, has_base_model=False)[0])
        self.assertTrue(validate({'freeze_backbone': 10}, has_base_model=True)[0])
        self.assertFalse(validate({'architecture': 'ppocrv6'}, has_base_model=True)[0])
        self.assertFalse(validate({'normalization': 'NFC'}, job='segmentation')[0])

    def test_settings_kraken_would_ignore_are_refused(self):
        ppocr = {'has_base_model': True, 'architecture': 'PPOCRv6Model'}
        for data, context, field in (
            ({'cos_t_max': 20}, ppocr, 'cos_t_max'),
            ({'schedule': 'constant', 'warmup': 10}, ppocr, 'warmup'),
            ({'freeze_backbone': 10}, ppocr, 'freeze_backbone'),
            ({'extra': {'variant': 'tiny'}}, ppocr, 'extra'),
            ({'extra': {'variant': 'huge'}}, {}, 'extra'),
            ({'extra': {'min_delta': 0.1}}, {}, 'extra'),
        ):
            with self.subTest(data=data):
                ok, serializer = validate(data, **context)
                self.assertFalse(ok)
                self.assertIn(field, serializer.errors)
        # another optimizer reads them
        self.assertTrue(validate({'cos_t_max': 20, 'optimizer': 'AdamW'}, **ppocr)[0])
        self.assertTrue(validate({'warmup': 10}, **ppocr)[0])


class ValidationRuleTestCase(SimpleTestCase):

    def test_start_middle_and_end_as_the_notebook_picks_them(self):
        self.assertEqual(pick(list(range(84)), 10, 'start_mid_end'), [0, 1, 2, 3, 40, 41, 42, 81, 82, 83])

    def test_a_tenth_by_default_and_always_one_page_to_train_on(self):
        self.assertEqual(len(pick(list(range(84)), None, 'start_mid_end')), 8)
        self.assertEqual(pick([0, 1], 5, 'start_mid_end'), [0])
        self.assertEqual(pick([0], None, 'start_mid_end'), [])

    def test_even_and_random(self):
        self.assertEqual(pick(list(range(9)), 5, 'even'), [0, 2, 4, 6, 8])
        chosen = pick(list(range(50)), 4, 'random')
        self.assertEqual(len(chosen), 4)
        self.assertEqual(pick(list(range(50)), 4, 'random'), chosen)

    def test_options(self):
        self.assertEqual(split({})['validation'], DEFAULT_RULE)
        ok, serializer = validate({'validation_pages': 10, 'validation_spread': 'even'})
        self.assertTrue(ok, serializer.errors)
        self.assertEqual(split(serializer.validated_data)['validation'], {'pages': 10, 'spread': 'even'})
        ok, serializer = validate({'validation': 'lines'})
        self.assertTrue(ok, serializer.errors)
        self.assertIsNone(split(serializer.validated_data)['validation'])
        self.assertFalse(validate({'validation': 'lines'}, job='segmentation')[0])
        self.assertFalse(validate({'validation_spread': 'middle'})[0])
        ok, serializer = validate({'validation': 'collection', 'validation_collection': 5}, job='segmentation')
        self.assertTrue(ok, serializer.errors)
        self.assertEqual(split(serializer.validated_data)['validation'], {'collection': 5})
        self.assertFalse(validate({'validation': 'collection'})[0])
        self.assertFalse(validate({'validation_collection': 5})[0])


def upstream_recognition(qs):
    """How upstream's train_ splits its lines, building both datasets."""
    ground_truth = list(qs.values('content', baseline=F('line__baseline'), mask=F('line__mask'),
                                  image=F('line__document_part__image')))
    np.random.default_rng(1).shuffle(ground_truth)
    partition = int(len(ground_truth) / 10)
    return (tasks.make_recognition_segmentation(ground_truth[partition:]),
            tasks.make_recognition_segmentation(ground_truth[:partition]),
            hooks.validated_on())


def upstream_segmentation(qs):
    """How upstream's segtrain_ splits its images, building both datasets."""
    partition = max(1, int(qs.count() / 10))
    return (tasks.make_segmentation_training_data(qs[partition:]),
            tasks.make_segmentation_training_data(qs[:partition]))


class HeldOutImagesTestCase(CoreFactoryTestCase):

    def setUp(self):
        super().setUp()
        document = self.factory.make_document()
        transcription = self.factory.make_transcription(document=document)
        self.parts = [self.factory.make_part(document=document) for _ in range(12)]
        for part in self.parts:
            self.factory.make_content(part, amount=3, transcription=transcription)
        self.lines = LineTranscription.objects.filter(transcription=transcription)
        self.train = hooks._wrap_ground_truth(upstream_recognition, hooks.validation.recognition_split)
        self.segtrain = hooks._wrap_ground_truth(upstream_segmentation, hooks.validation.segmentation_split)

    def tearDown(self):
        hooks._end(task=_Task)
        super().tearDown()

    def images(self, parts):
        return {os.path.join(settings.MEDIA_ROOT, part.image.name) for part in parts}

    def recognition_images(self, segmentations):
        return {s.imagename for s in segmentations}

    def test_recognition_validates_on_the_chosen_images(self):
        hooks._start(task=_Task, kwargs={hooks.OPTIONS_KWARG: {'validation_pages': 3}})
        training, validating, described = self.train(self.lines)
        held = [self.parts[0], self.parts[5], self.parts[11]]
        self.assertEqual(self.recognition_images(validating), self.images(held))
        self.assertEqual(self.recognition_images(training), self.images(self.parts) - self.images(held))
        self.assertEqual(sum(len(s.lines) for s in training), 27)
        self.assertEqual(described, '3 of 12 images, start, middle and end')

    def test_without_options_a_tenth_of_the_images(self):
        hooks._start(task=_Task, kwargs={})
        training, validating, _described = self.train(self.lines)
        self.assertEqual(self.recognition_images(validating), self.images(self.parts[:1]))

    def test_random_lines_leave_upstream_alone(self):
        hooks._start(task=_Task, kwargs={hooks.OPTIONS_KWARG: {'validation': 'lines'}})
        training, validating, described = self.train(self.lines)
        self.assertEqual(sum(len(s.lines) for s in validating), 3)
        self.assertEqual(described, 'random lines')

    def test_too_few_images_leave_upstream_alone(self):
        hooks._start(task=_Task, kwargs={})
        training, validating, _described = self.train(self.lines.filter(line__document_part=self.parts[0]))
        self.assertEqual(sum(len(s.lines) for s in training), 3)
        self.assertEqual(validating, [])

    def validation_collection(self, *parts):
        """Another collection: two images of a document of its own, and `parts`."""
        document = self.factory.make_document()
        layer = self.factory.make_transcription(document=document)
        others = [self.factory.make_part(document=document) for _ in range(2)]
        for part in others:
            self.factory.make_content(part, amount=2, transcription=layer)
        collection = VirtualCollection.objects.create(owner=self.factory.make_user(), name='Held out')
        for part in others:
            VirtualCollectionItem.objects.create(collection=collection, document_part=part, transcription_layer=layer)
        for part in parts:
            VirtualCollectionItem.objects.create(collection=collection, document_part=part,
                                                 transcription_layer=self.lines.first().transcription)
        return collection, others

    def test_recognition_validates_on_another_collection(self):
        # an image in both collections validates, and isn't trained on
        collection, others = self.validation_collection(self.parts[0])
        hooks._start(task=_Task, kwargs={hooks.OPTIONS_KWARG: {'validation': 'collection',
                                                               'validation_collection': collection.pk}})
        training, validating, described = self.train(self.lines)
        self.assertEqual(self.recognition_images(validating), self.images([*others, self.parts[0]]))
        self.assertEqual(sum(len(s.lines) for s in validating), 7)
        self.assertEqual(self.recognition_images(training), self.images(self.parts[1:]))
        self.assertEqual(described, '3 images of the collection “Held out”')

    def test_segmentation_validates_on_another_collection(self):
        collection, others = self.validation_collection(self.parts[0])
        hooks._start(task=_SegTask, kwargs={hooks.OPTIONS_KWARG: {'validation': 'collection',
                                                                  'validation_collection': collection.pk}})
        qs = DocumentPart.objects.filter(pk__in=[p.pk for p in self.parts]).prefetch_related('lines')
        training, validating = self.segtrain(qs)
        self.assertEqual({d['doc'].imagename for d in validating},
                         {p.image.path for p in [*others, self.parts[0]]})
        self.assertEqual(len(training), 11)
        hooks._end(task=_SegTask)

    def test_segmentation_validates_on_the_chosen_images(self):
        hooks._start(task=_SegTask, kwargs={hooks.OPTIONS_KWARG: {'validation_pages': 2,
                                                                  'validation_spread': 'even'}})
        qs = DocumentPart.objects.filter(pk__in=[p.pk for p in self.parts]).prefetch_related('lines')
        training, validating = self.segtrain(qs)
        held = [self.parts[0], self.parts[11]]
        self.assertEqual({d['doc'].imagename for d in validating}, {p.image.path for p in held})
        self.assertEqual(len(training), 10)
        hooks._end(task=_SegTask)


LOCAL_CACHE = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}


@override_settings(CACHES=LOCAL_CACHE)
class StoppingTestCase(SimpleTestCase):

    def setUp(self):
        # the in-memory cache is shared by the whole process
        cache.clear()

    def tearDown(self):
        with mock.patch('escr_custom.runs.recorder.finish'):
            hooks._end(task=_Task)

    def test_a_fit_ends_after_the_epoch_asked_before_its_minimum(self):
        import torch
        from lightning.pytorch import LightningModule, Trainer
        from torch.utils.data import DataLoader, TensorDataset

        class Tiny(LightningModule):
            def __init__(self):
                super().__init__()
                self.layer = torch.nn.Linear(1, 1)

            def training_step(self, batch, index):
                return self.layer(batch[0]).sum()

            def configure_optimizers(self):
                return torch.optim.SGD(self.parameters(), lr=0.1)

            def train_dataloader(self):
                return DataLoader(TensorDataset(torch.ones(4, 1)), batch_size=2)

        trainer = Trainer(accelerator='cpu', min_epochs=5, max_epochs=10, logger=False,
                          enable_checkpointing=False, enable_progress_bar=False,
                          enable_model_summary=False, callbacks=[stopping.callback('task-a')])
        stopping.request('task-a')
        trainer.fit(Tiny())
        self.assertEqual(trainer.current_epoch, 1)

    def test_nothing_asked_nothing_stops(self):
        trainer = mock.Mock(should_stop=False)
        stopping.callback('task-b').on_train_epoch_end(trainer, None)
        self.assertFalse(trainer.should_stop)

    def test_every_training_on_this_server_checks(self):
        # and recognition has our rule for a plateau
        for task, expected in ((_Task, ['PlateauRule', 'StopWhenAsked']), (_SegTask, ['StopWhenAsked'])):
            with self.subTest(task=task.name), mock.patch('escr_custom.runs.recorder.begin'), \
                    mock.patch('escr_custom.runs.recorder.finish'):
                hooks._start(task=task, kwargs={}, task_id='task-c')
                trainer = mock.Mock()
                try:
                    hooks._wrap_trainer(trainer)(callbacks=[])
                finally:
                    hooks._end(task=task)
                callbacks = trainer.call_args.kwargs['callbacks']
                self.assertEqual([type(c).__name__ for c in callbacks], expected)


class HooksTestCase(SimpleTestCase):

    def tearDown(self):
        hooks._end(task=_Task)

    def run_with(self, options, task=_Task):
        hooks._start(task=task, kwargs={hooks.OPTIONS_KWARG: options})

    def test_without_options_upstream_classes_are_returned(self):
        original = tasks.recognition_training_classes.__wrapped__(None)
        self.assertEqual(tasks.recognition_training_classes(None), original)

    def test_options_reach_the_configs(self):
        ok, serializer = validate({
            'epochs': 20, 'warmup': 100, 'schedule': 'reduceonplateau',
            'augment': True, 'extra': {'rop_patience': 3, 'normalize_whitespace': False},
        })
        self.assertTrue(ok, serializer.errors)
        self.run_with(serializer.validated_data)
        config_class, data_class, *_ = tasks.recognition_training_classes(None)
        config, data = config_class(), data_class()
        self.assertEqual((config.epochs, config.warmup, config.schedule, config.rop_patience),
                         (20, 100, 'reduceonplateau', 3))
        self.assertTrue(data.augment)
        self.assertFalse(data.normalize_whitespace)

    def test_extra_only_goes_to_configs_that_have_it(self):
        self.run_with({'architecture': 'ppocrv6', 'extra': {'variant': 'tiny', 'max_width': 1000}})
        config_class, data_class, *_ = tasks.recognition_training_classes(None)
        self.assertEqual(config_class().variant, 'tiny')
        self.assertEqual(data_class().max_width, 1000)
        self.assertFalse(hasattr(config_class(), 'max_width'))

    def test_options_win_over_the_tasks_own_arguments(self):
        # segmentation training passes quit='early' itself
        self.run_with({'quit': 'fixed'}, task=_SegTask)
        config_class = tasks.segmentation_training_classes(None)[0]
        self.assertEqual(config_class(quit='early').quit, 'fixed')
        hooks._end(task=_SegTask)

    def test_architecture_from_scratch(self):
        self.run_with({'architecture': 'ppocrv6'})
        config_class = tasks.recognition_training_classes(None)[0]
        self.assertEqual(type(config_class()).__name__, 'PPOCRv6RecognitionTrainingConfig')
        # a base model's own architecture is kept
        config_class = tasks.recognition_training_classes('TorchVGSLModel')[0]
        self.assertEqual(type(config_class()).__name__, 'VGSLRecognitionTrainingConfig')

    def test_trainer_gets_epochs_and_freezing(self):
        self.run_with({'epochs': 12, 'min_epochs': 2, 'freeze_backbone': 300})
        tasks.recognition_training_classes('TorchVGSLModel')
        trainer = mock.Mock()
        hooks._wrap_trainer(trainer)(accelerator='cpu')
        kwargs = trainer.call_args.kwargs
        self.assertEqual((kwargs['accelerator'], kwargs['max_epochs'], kwargs['min_epochs']), ('cpu', 12, 2))
        # kraken's own freezing fails on VGSL models: our callback does it
        self.assertNotIn('freeze_backbone', kwargs)
        self.assertEqual([cb.unfreeze_at_iteration for cb in kwargs['callbacks']
                          if type(cb).__name__ == 'FreezeBackbone'], [300])

    def test_gradients_are_clipped_only_when_chosen(self):
        # as upstream trains; kraken's modules never read these from their config
        trainer = mock.Mock()
        with mock.patch('escr_custom.runs.recorder.begin'):
            hooks._wrap_trainer(trainer)()
        self.assertNotIn('gradient_clip_val', trainer.call_args.kwargs)
        self.assertNotIn('accumulate_grad_batches', trainer.call_args.kwargs)
        self.run_with({'gradient_clip_val': 0.5, 'accumulate_grad_batches': 4})
        with mock.patch('escr_custom.runs.recorder.begin'):
            hooks._wrap_trainer(trainer)()
        self.assertEqual((trainer.call_args.kwargs['gradient_clip_val'],
                          trainer.call_args.kwargs['accumulate_grad_batches']), (0.5, 4))

    @override_settings(KRAKEN_TRAINING_BATCH_SIZE=1, KRAKEN_TRAINING_BATCH_SIZE_PPOCR=None,
                       KRAKEN_TRAINING_BATCH_SIZE_VGSL=None)
    def test_ppocr_keeps_its_own_batch_size(self):
        # the general setting is for VGSL; PP-OCR falls back to kraken's default
        self.assertEqual(tasks.recognition_batch_size('TorchVGSLModel'), 1)
        self.assertEqual(tasks.recognition_batch_size(None), 1)
        self.assertIsNone(tasks.recognition_batch_size('PPOCRv6Model'))
        config_class = tasks.recognition_training_classes('PPOCRv6Model')[0]
        self.assertEqual(config_class().batch_size, 64)
        # trained from scratch with the PP-OCR architecture
        self.run_with({'architecture': 'ppocrv6'})
        self.assertIsNone(tasks.recognition_batch_size(None))
        # its own setting still sizes it
        with self.settings(KRAKEN_TRAINING_BATCH_SIZE_PPOCR=16):
            self.assertEqual(tasks.recognition_batch_size('PPOCRv6Model'), 16)

    def test_chosen_batch_size_wins(self):
        self.run_with({'batch_size': 4})
        self.assertEqual(tasks.recognition_batch_size('TorchVGSLModel'), 4)
        self.assertEqual(tasks.recognition_batch_size('PPOCRv6Model'), 4)

    def test_vgsl_trains_in_batches_of_eight(self):
        # our settings' default, unless the variable sets another
        self.assertEqual(tasks.recognition_batch_size('TorchVGSLModel'), 8)
        self.assertEqual(tasks.recognition_batch_size(None), 8)
        with self.settings(KRAKEN_TRAINING_BATCH_SIZE_VGSL=4):
            self.assertEqual(tasks.recognition_batch_size(None), 4)

    def test_other_tasks_are_left_alone(self):
        class Other:
            name = 'core.tasks.transcribe'
        hooks._start(task=Other, kwargs={hooks.OPTIONS_KWARG: {'epochs': 3}})
        self.assertIsNone(hooks.current())


@override_settings(DISABLE_QUOTAS=True)
class ApiTestCase(CoreFactoryTestCase):

    def setUp(self):
        super().setUp()
        self.user = self.factory.make_user()
        self.user.is_superuser = True
        self.user.save()
        self.client.force_login(self.user)
        self.collection = VirtualCollection.objects.create(owner=self.user, name='c')
        self.url = reverse('custom-collection-train-recognizer', args=[self.collection.pk])

    def test_info(self):
        response = self.client.get(reverse('custom-training-info'))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['available'])
        self.assertIn('vgsl', response.json()['defaults']['recognition'])
        self.assertEqual(response.json()['defaults']['recognition']['vgsl']['batch_size'], 8)
        self.assertEqual(response.json()['defaults']['recognition']['ppocrv6']['batch_size'], 64)
        self.assertGreaterEqual(response.json()['limits']['batch_size'], 8)

    def test_refused_options_create_nothing(self):
        response = self.client.post(self.url, {'model_name': 'm', 'options': {'epochs': 0}},
                                    content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(TaskGroup.objects.filter(collection=self.collection).exists())

    def test_refused_schedule_of_a_ppocr_base_model(self):
        model = self.factory.make_model(self.factory.make_document(owner=self.user))
        data = {'model': model.pk, 'model_name': 'm', 'options': {'schedule': 'reduceonplateau'}}
        # its architecture is read from its file until it is qualified
        with mock.patch.object(tasks, 'detect_model_architecture', return_value='PPOCRv6Model'), \
                mock.patch.object(tasks.train_from_collection, 'delay') as delay:
            response = self.client.post(self.url, data, content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('schedule', response.json()['options'])
        delay.assert_not_called()

    def test_options_travel_with_the_task(self):
        with mock.patch.object(tasks.train_from_collection, 'delay') as delay:
            response = self.client.post(self.url, {'model_name': 'm', 'options': {'epochs': 7}},
                                        content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        options = delay.call_args.kwargs[hooks.OPTIONS_KWARG]
        # with the defaults the form showed for the rest
        self.assertEqual((options['epochs'], options['batch_size'], options['lrate']), (7, 8, 0.001))

    def test_a_base_models_defaults_are_its_architectures(self):
        model = self.factory.make_model(self.factory.make_document(owner=self.user))
        url = reverse('custom-training-base-model', args=[model.pk])
        with mock.patch.object(tasks, 'detect_model_architecture', return_value='PPOCRv6Model'):
            data = self.client.get(url).json()
        self.assertEqual(data['architectures'], ['ppocrv6'])
        self.assertEqual((data['defaults']['schedule'], data['defaults']['quit'], data['defaults']['batch_size']),
                         ('cosine', 'fixed', 64))
        # a model of parts: only the defaults they share
        model.job = model.MODEL_JOB_SEGMENT
        model.save()
        parts = [('TorchVGSLModel', True, False), ('DFINEModel', False, True)]
        with mock.patch.object(tasks, 'segmentation_parts', return_value=parts):
            data = self.client.get(url).json()
        self.assertEqual(data['architectures'], ['blla', 'dfine'])
        self.assertEqual((data['defaults']['epochs'], data['defaults']['cos_t_max']), (50, None))

    def test_someone_elses_base_model(self):
        model = self.factory.make_model(self.factory.make_document(owner=self.user))
        self.client.force_login(self.factory.make_user())
        response = self.client.get(reverse('custom-training-base-model', args=[model.pk]))
        self.assertEqual(response.status_code, 404)

    def test_validating_on_another_collection(self):
        document = self.factory.make_document(owner=self.user)
        layer = self.factory.make_transcription(document=document)
        parts = [self.factory.make_part(document=document) for _ in range(2)]
        for part in parts:
            self.factory.make_content(part, amount=1, transcription=layer)
        VirtualCollectionItem.objects.create(collection=self.collection, document_part=parts[0],
                                             transcription_layer=layer)
        held_out = VirtualCollection.objects.create(owner=self.user, name='v')
        theirs = VirtualCollection.objects.create(owner=self.factory.make_user(), name='t')
        for collection in (held_out, theirs):
            VirtualCollectionItem.objects.create(collection=collection, document_part=parts[1],
                                                 transcription_layer=layer)

        def post(pk):
            options = {'validation': 'collection', 'validation_collection': pk}
            with mock.patch.object(tasks.train_from_collection, 'delay') as delay:
                response = self.client.post(self.url, {'model_name': 'm', 'options': options},
                                            content_type='application/json')
            return response, delay
        for refused in (theirs.pk, self.collection.pk):
            response, delay = post(refused)
            self.assertEqual(response.status_code, 400)
            self.assertIn('validation_collection', response.json()['options'])
            delay.assert_not_called()
        # every image it would train on is in it
        VirtualCollectionItem.objects.create(collection=held_out, document_part=parts[0], transcription_layer=layer)
        self.assertEqual(post(held_out.pk)[0].status_code, 400)
        VirtualCollectionItem.objects.filter(collection=held_out, document_part=parts[0]).delete()
        response, delay = post(held_out.pk)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(delay.call_args.kwargs[hooks.OPTIONS_KWARG]['validation_collection'], held_out.pk)

    def test_someone_elses_collection(self):
        other = self.factory.make_user()
        other.is_superuser = True
        other.save()
        self.client.force_login(other)
        response = self.client.post(self.url, {'model_name': 'm'}, content_type='application/json')
        self.assertEqual(response.status_code, 404)


class _Fitted(Exception):
    """Ends upstream's task where kraken's fit would start."""


@override_settings(DISABLE_QUOTAS=True)
class ShownDefaultsReachKrakenTestCase(CoreFactoryTestCase):
    """What the training page shows, sent through our API and upstream's own
    tasks, is what kraken is given."""

    def setUp(self):
        super().setUp()
        self.user = self.factory.make_user()
        self.user.is_superuser = True
        self.user.save()
        self.client.force_login(self.user)
        document = self.factory.make_document(owner=self.user)
        transcription = self.factory.make_transcription(document=document)
        for _ in range(3):
            self.factory.make_content(self.factory.make_part(document=document), amount=5,
                                      transcription=transcription)
        self.lines = LineTranscription.objects.filter(transcription=transcription)
        self.parts = DocumentPart.objects.filter(document=document).prefetch_related('lines')
        self.collection = VirtualCollection.objects.create(owner=self.user, name='c')
        self.model = self.factory.make_model(document)
        self.info = self.client.get(reverse('custom-training-info')).json()['defaults']

    def fitted(self, job, options, architecture):
        """Kraken's training config and the trainer's arguments, as upstream's
        task makes them in a worker whose own default batch size is 1."""
        name, task, method = {
            'recognition': ('recognizer', _Task, tasks.train_from_collection),
            'segmentation': ('segmenter', _SegTask, tasks.segtrain_from_collection)}[job]
        with mock.patch.object(method, 'delay') as delay, \
                mock.patch.object(tasks, 'detect_model_architecture', return_value=architecture):
            response = self.client.post(
                reverse(f'custom-collection-train-{name}', args=[self.collection.pk]),
                {'model_name': 'm', 'options': options, **({'model': self.model.pk} if architecture else {})},
                content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        made = {}

        def fit(trainer, module, data):
            made.update(config=module.config, trainer=trainer.kwargs)
            raise _Fitted

        session = Session(None, job)
        session.fit = fit
        hooks._start(task=task, kwargs=delay.call_args.kwargs)
        hooks._current['remote'] = session
        try:
            with override_settings(KRAKEN_TRAINING_BATCH_SIZE_VGSL=1, KRAKEN_TRAINING_BATCH_SIZE_PPOCR=2), \
                    mock.patch.object(tasks, 'build_binary_dataset'), \
                    mock.patch.object(tasks, 'detect_model_architecture', return_value=architecture), \
                    self.assertRaises(_Fitted):
                if job == 'recognition':
                    tasks.train_(self.lines, model=self.model, user=self.user, collection_pk=self.collection.pk)
                else:
                    tasks.segtrain_(self.parts, 1, False, None, self.model, 'models/m.safetensors',
                                    room_pk=self.collection.pk)
        finally:
            hooks._current['remote'] = None
            hooks._end(task=task)
        return made['config'], made['trainer']

    def check(self, job, options, shown, architecture=None, also=()):
        config, trainer = self.fitted(job, options, architecture)
        expected = {**shown, **options}
        names = ['quit', 'lag', 'optimizer', 'lrate', 'schedule', 'warmup', 'epochs', *also]
        if job == 'recognition':
            names.append('batch_size')
        self.assertEqual({n: getattr(config, n) for n in names}, {n: expected[n] for n in names})
        self.assertEqual((trainer['min_epochs'], trainer['max_epochs']),
                         (expected['min_epochs'], expected['epochs']))
        self.assertNotIn('gradient_clip_val', trainer)
        return config

    def test_vgsl(self):
        shown = self.info['recognition']['vgsl']
        self.assertEqual((shown['batch_size'], shown['schedule']), (8, 'reduceonplateau'))
        self.check('recognition', {}, shown, also=['rop_patience', 'rop_factor'])
        self.check('recognition', {'schedule': 'constant'}, shown)
        self.check('recognition', {'schedule': 'cosine'}, shown, also=['cos_t_max', 'cos_min_lr'])
        # the settings of a training that ran in batches of one unnoticed
        self.check('recognition', {
            'schedule': 'reduceonplateau', 'rop_patience': 10, 'lrate': 0.0005, 'lag': 20,
            'warmup': 500, 'min_epochs': 30, 'epochs': 215, 'augment': True, 'normalization': 'NFC',
        }, shown, also=['rop_patience', 'rop_factor'])

    def test_one_cycle_knows_how_many_epochs(self):
        import torch
        from kraken.train.utils import configure_optimizer_and_lr_scheduler
        config = self.check('recognition', {'schedule': '1cycle'}, self.info['recognition']['vgsl'])
        configure_optimizer_and_lr_scheduler(config, torch.nn.Linear(1, 1).parameters(), len_train_set=10)

    def test_ppocr(self):
        shown = self.info['recognition']['ppocrv6']
        self.model.file = None  # from scratch
        for extra, defaults in (({}, shown), ({'extra': {'variant': 'tiny'}}, shown['variants']['tiny'])):
            self.check('recognition', {'architecture': 'ppocrv6', **extra}, defaults, also=['cos_min_lr'])
        self.assertEqual(shown['variants']['tiny']['lrate'], 0.001)

    def test_ppocr_base_model(self):
        with mock.patch.object(tasks, 'detect_model_architecture', return_value='PPOCRv6Model'):
            shown = self.client.get(reverse('custom-training-base-model', args=[self.model.pk])).json()['defaults']
        for options in ({}, {'epochs': 30}, {'quit': 'early', 'lag': 3}):
            self.check('recognition', options, shown, 'PPOCRv6Model', also=['cos_min_lr'])

    def test_segmentation(self):
        self.check('segmentation', {}, self.info['segmentation']['blla'])
        self.check('segmentation', {'schedule': 'cosine'}, self.info['segmentation']['blla'],
                   also=['cos_t_max', 'cos_min_lr'])
