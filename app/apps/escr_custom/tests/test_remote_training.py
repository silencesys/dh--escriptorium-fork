"""
Training on RunPod (escr_custom/remote), without RunPod: its API is mocked,
and the pod's side is played through the runner API with the test client.

    DJANGO_SETTINGS_MODULE=apps.escr_custom.settings python manage.py test escr_custom
"""
import hashlib
import io
import json
import os
import pickle
import shutil
import tarfile
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest import mock

import requests
from django.conf import settings
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from escr_custom.remote import bundle, reaper, turns
from escr_custom.remote.gpus import in_order
from escr_custom.remote.models import RemoteTrainingJob as Job
from escr_custom.remote.runpod import RunPod, RunPodError
from escr_custom.remote.session import (
    DataRecipe,
    ModuleRecipe,
    RemoteTrainer,
    RemoteTrainingError,
    Session,
    pod_body,
)
from escr_custom.training import hooks, stopping
from escr_custom.training.views import remote_precision

from core import tasks
from core.models import OcrModel, VirtualCollection
from core.tests.factory import CoreFactoryTestCase
from reporting.models import TaskReport

KEY = 'rp-secret-key-for-tests'
MEDIA = tempfile.mkdtemp(prefix='escr-remote-test-')
REMOTE = dict(MEDIA_ROOT=MEDIA, RUNPOD_API_KEY=KEY, RUNPOD_IMAGE='ghcr.io/o/r:sha-1',
              REMOTE_TRAINING=True, REMOTE_TRAINING_SERVER_URL='https://escr.example.org',
              DISABLE_QUOTAS=True)


class DataConfig:
    """Stands in for a kraken data config (picklable: module level)."""

    def __init__(self, **kwargs):
        self.training_data = kwargs.get('training_data')
        self.evaluation_data = kwargs.get('evaluation_data')
        self.test_data = None
        self.num_workers = 0


class FakeRunPod:
    def __init__(self):
        self.created, self.terminated = [], []
        self.pods = []
        self.refused = []  # requests turned down for want of a free GPU
        self.free_after = 0  # how many requests to turn down first
        self.bf16 = None  # whether the GPUs asked for had to have bf16

    def gpus(self, cloud, max_price, min_memory, blackwell=True, bf16=False):
        self.bf16 = bf16
        return [{'id': 'NVIDIA RTX A5000', 'name': 'RTX A5000', 'memory': 24, 'price': 0.27, 'blackwell': False},
                {'id': 'NVIDIA RTX A4000', 'name': 'RTX A4000', 'memory': 16, 'price': 0.25, 'blackwell': False}]

    def create_pod(self, body, idempotency_key):
        if len(self.refused) < self.free_after:
            self.refused.append((body, idempotency_key))
            raise RunPodError('POST /pods: HTTP 400 {"detail":"There are no longer any instances '
                              'available with the requested specifications."}', status=400)
        self.created.append((body, idempotency_key))
        return {'id': f'pod{len(self.created)}', 'cost': 0.27}

    def get_pod(self, pod_id):
        return {'id': pod_id, 'status': 'RUNNING'}

    def terminate_pod(self, pod_id):
        self.terminated.append(pod_id)
        return True

    def list_pods(self):
        return self.pods


def write(path, content=b'x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(content)
    return path


class BundleTestCase(SimpleTestCase):

    def test_paths_and_images_go_into_the_bundle_and_back(self):
        from kraken.containers import Segmentation
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        arrow = write(os.path.join(tmp, 'train.arrow'))
        image = write(os.path.join(tmp, 'page.png'))
        seg = Segmentation(type='baselines', imagename=image, text_direction='horizontal-lr',
                           script_detection=False, lines=[])
        config = DataConfig(training_data=[arrow, {'doc': seg}], evaluation_data=[seg])
        packer = bundle.Packer()
        packed = bundle.pack(config, packer)
        # the original is left alone; each file is packed once
        self.assertEqual(config.training_data[0], arrow)
        self.assertEqual(sorted(packer.files.values()), sorted([os.path.realpath(arrow),
                                                                os.path.realpath(image)]))
        self.assertTrue(packed.training_data[0].startswith('files/'))
        self.assertEqual(packed.training_data[1]['doc'].imagename, packed.evaluation_data[0].imagename)
        local = bundle.unpack(packed, '/data')
        self.assertTrue(local.training_data[0].startswith('/data/files/'))
        self.assertTrue(local.evaluation_data[0].imagename.startswith('/data/files/'))

    def test_versions_must_be_the_servers(self):
        here = bundle.versions_json()
        self.assertEqual(bundle.version_mismatch(here), '')
        other = json.dumps({**json.loads(here), 'kraken': '0.1'})
        self.assertIn('kraken', bundle.version_mismatch(other))

    def test_names_cannot_leave_the_bundle(self):
        with self.assertRaises(ValueError):
            bundle.local_path('/data', '../etc/passwd')
        with self.assertRaises(ValueError):
            bundle.local_path('/data', '/etc/passwd')

    def test_unknown_data_is_refused(self):
        with self.assertRaises(TypeError):
            bundle.pack(DataConfig(training_data=[object()]), bundle.Packer())

    def test_freeze_backbone_trains_only_the_last_layer_first(self):
        # kraken 7.2's own callback indexes the model instead of its layers (net.nn)
        import torch
        from kraken.lib.vgsl import TorchVGSLModel
        module = torch.nn.Module()
        module.net = net = TorchVGSLModel(vgsl='[1,48,0,1 Cr3,3,8 Lbx16 O1c10]')
        trainer = type('Trainer', (), {'global_step': 0, 'optimizers': [torch.optim.AdamW(net.parameters())]})()
        kwargs = bundle.use_freeze_backbone({'freeze_backbone': 5, 'callbacks': ['checkpoint']})
        self.assertNotIn('freeze_backbone', kwargs)
        self.assertEqual(kwargs['callbacks'][0], 'checkpoint')
        callback = kwargs['callbacks'][1]

        callback.on_train_start(trainer, module)
        callback.on_train_batch_start(trainer, module, None, 0)
        self.assertFalse(any(p.requires_grad for p in net.nn[:-1].parameters()))
        self.assertTrue(all(p.requires_grad for p in net.nn[-1].parameters()))
        trainer.global_step = 5
        callback.on_train_batch_start(trainer, module, None, 0)
        self.assertTrue(all(p.requires_grad for p in net.parameters()))

        self.assertEqual(bundle.use_freeze_backbone({'freeze_backbone': 0}), {})


class FakeSession:
    kind = 'recognition'
    job_pk = None

    def stand_ins(self, data_module_class, module_class):
        return 'data-stand-in', 'module-stand-in'

    def trainer(self, **kwargs):
        return ('remote-trainer', kwargs)


class HooksTestCase(SimpleTestCase):

    def tearDown(self):
        hooks._current['remote'] = None

    def test_remote_session_gets_stand_ins_and_the_trainer(self):
        hooks._current['remote'] = FakeSession()
        *_, data_module, module = tasks.recognition_training_classes(None)
        self.assertEqual((data_module, module), ('data-stand-in', 'module-stand-in'))
        self.assertEqual(tasks.KrakenTrainer(max_epochs=3), ('remote-trainer', {'max_epochs': 3}))

    @override_settings(REMOTE_TRAINING_PRECISION='bf16-mixed')
    def test_the_rented_gpus_precision_is_the_one_recorded(self):
        hooks._current['remote'] = FakeSession()
        with mock.patch('escr_custom.runs.recorder.begin') as begin:
            trainer = tasks.KrakenTrainer(max_epochs=3, precision='32')
        self.assertEqual(trainer[1]['precision'], 'bf16-mixed')
        self.assertEqual(begin.call_args.args[0]['precision'], 'bf16-mixed')

    @override_settings(REMOTE_TRAINING_PRECISION='bf16-mixed')
    def test_a_training_chooses_its_precision_on_runpod(self):
        hooks._current['remote'] = FakeSession()
        hooks._current['options'] = {'config': {}, 'data': {}, 'extra': {}, 'trainer': {'precision': '32'}}
        self.addCleanup(hooks._current.update, options=None)
        with mock.patch('escr_custom.runs.recorder.begin'):
            trainer = tasks.KrakenTrainer(max_epochs=3, precision='16-mixed')
        self.assertEqual(trainer[1]['precision'], '32')

    def test_other_job_type_is_left_alone(self):
        hooks._current['remote'] = FakeSession()
        original = tasks.segmentation_training_classes.__wrapped__(None)
        self.assertEqual(tasks.segmentation_training_classes(None), original)

    def test_stand_ins_record_how_upstream_builds(self):
        session = Session(1, 'recognition')
        data_cls, module_cls = session.stand_ins(dict, list)
        self.assertEqual(module_cls.__name__, 'list')
        recipe = module_cls.load_from_weights('/m.safetensors', {'c': 1})
        self.assertEqual((recipe.cls, recipe.load, recipe.config), (list, '/m.safetensors', {'c': 1}))
        self.assertIsNone(module_cls({'c': 2}).load)
        self.assertEqual(data_cls({'d': 1}).config, {'d': 1})
        trainer = session.trainer(callbacks=['cb'], accelerator='cpu', devices='auto', max_epochs=4)
        self.assertEqual(trainer.kwargs, {'max_epochs': 4})
        self.assertEqual(trainer.callbacks, ['cb'])


class PaceTestCase(SimpleTestCase):
    """What the pod says of its speed (runner.py)."""

    def test_an_epoch_says_how_long_it_waits_for_data(self):
        from escr_custom.remote import runner
        pace = runner.make_pace()
        trainer = mock.Mock(current_epoch=0, num_training_batches=100)
        # epoch start; two batches, each fetched (waited for) then computed
        with mock.patch.object(runner.time, 'monotonic', side_effect=[0, 30, 31, 59, 60]), \
                self.assertLogs('escr-runner') as logs:
            pace.on_train_epoch_start(trainer, None)
            for index in range(2):
                pace.on_train_batch_start(trainer, None, None, index)
                pace.on_train_batch_end(trainer, None, None, None, index)
        self.assertEqual(logs.output, ['INFO:escr-runner:Epoch 0: batch 2 of 100, 0.03 batches/s, '
                                       '97% of the time waiting for data'])

    def test_the_cpus_are_the_containers_quota(self):
        from escr_custom.remote import runner
        with mock.patch.object(runner.Path, 'read_text', return_value='800000 100000'):
            self.assertEqual(runner.cpus(), 8)
        with mock.patch.object(runner.Path, 'read_text', return_value='max 100000'), \
                mock.patch.object(runner.os, 'sched_getaffinity', return_value={0, 1, 2}):
            self.assertEqual(runner.cpus(), 3)


class NoGpuTestCase(SimpleTestCase):
    """A pod whose GPU PyTorch cannot use (runner.py)."""

    def test_it_says_why_and_ends_the_pod(self):
        from escr_custom.remote import runner
        api = mock.Mock()
        api.json.side_effect = [{'run': 1, 'size': 1, 'sha256': 'x'}, {}]
        smi = mock.Mock(stdout='NVIDIA A40, 535.154.05\n', stderr='')
        with mock.patch.multiple(runner, SERVER='https://x', JOB='j', TOKEN='t', Api=lambda: api), \
                mock.patch.object(runner, 'heartbeat'), \
                mock.patch.object(runner.subprocess, 'run', return_value=smi), \
                mock.patch('torch.cuda.is_available', return_value=False), \
                mock.patch('torch.cuda.init', side_effect=RuntimeError('Error 802: system not yet initialized')), \
                self.assertLogs('escr-runner'):
            self.assertEqual(runner.main(), 1)
        method, path, payload = api.json.call_args.args
        self.assertEqual((method, path, payload['no_gpu']), ('POST', 'run/1/fail/', True))
        self.assertIn('Error 802', payload['error'])
        self.assertIn('NVIDIA A40, 535.154.05', payload['error'])


@override_settings(**REMOTE)
class PodTestCase(SimpleTestCase):

    def test_pod_ends_itself_and_never_gets_the_key(self):
        job = Job(pk=7, user_id=1)
        deadline = timezone.now() + timedelta(hours=2)
        body = pod_body(job, 'job-token', deadline, 'NVIDIA RTX A5000')
        self.assertEqual(body['restarts'], {'policy': 'NEVER', 'terminateOnExit': True})
        self.assertEqual(body['stopAt'], deadline.isoformat())
        self.assertEqual(body['gpu']['id'], 'NVIDIA RTX A5000')
        self.assertEqual(body['gpu']['count'], 1)
        self.assertEqual(body['image'], 'ghcr.io/o/r:sha-1')
        self.assertTrue(body['name'].startswith('escr-train-7-'))
        self.assertNotIn(KEY, json.dumps(body))

    def test_no_free_gpu_is_told_apart(self):
        full = RunPodError('POST /pods: HTTP 400 {"detail":"There are no longer any instances '
                           'available with the requested specifications."}', status=400)
        self.assertTrue(full.no_capacity)
        self.assertFalse(RunPodError('POST /pods: HTTP 400 {"detail":"bad image"}', 400).no_capacity)
        self.assertFalse(RunPodError('GET /pods: HTTP 500 instances available', 500).no_capacity)

    @override_settings(RUNPOD_CLOUD='community, secure, mars', RUNPOD_MIN_CUDA='')
    def test_clouds_in_order_and_any_cuda(self):
        from escr_custom.remote.session import clouds
        self.assertEqual(clouds(), ['COMMUNITY', 'SECURE'])
        job = Job(pk=7, user_id=1)
        body = pod_body(job, 'job-token', timezone.now(), 'NVIDIA RTX A5000')
        self.assertEqual(body['cloud'], 'COMMUNITY')
        self.assertNotIn('minCudaVersion', body['gpu'])

    def test_gpus_within_price_and_memory_cheapest_first(self):
        def gpu(gpu_id, name, memory, secure_price, community_price, **flags):
            return {'id': gpu_id, 'name': name, 'memory': memory,
                    'price': {'secure': secure_price, 'community': community_price}, **flags}

        catalog = [gpu('NVIDIA GeForce RTX 4090', 'RTX 4090', 24, 0.59, 0.34),
                   gpu('NVIDIA RTX A5000', 'RTX A5000', 24, 0.27, 0.16),
                   gpu('NVIDIA RTX 2000 Ada Generation', 'RTX 2000 Ada', 16, 0.24, 0.0),
                   gpu('NVIDIA GeForce RTX 3080', 'RTX 3080', 10, 0.20, 0.17),  # too small
                   gpu('NVIDIA H100 PCIe', 'H100 PCIe', 80, 2.39, 1.99),  # too dear
                   gpu('NVIDIA GeForce RTX 5090', 'RTX 5090', 32, 0.89, 0.69),  # Blackwell
                   gpu('NVIDIA RTX PRO 4500 Blackwell', 'RTX PRO 4500', 32, 0.64, 0.5),
                   gpu('NVIDIA RTX 5000 Ada Generation', 'RTX 5000 Ada', 32, 0.0, 0.49),  # not Blackwell
                   gpu('Tesla V100-PCIE-16GB', 'Tesla V100', 16, 0.3, 0.2),
                   gpu('NVIDIA TITAN RTX', 'TITAN RTX', 24, 0.25, 0.15),  # no bf16
                   gpu('NVIDIA L4', 'L4', 24, 0.39, 0.3, community=False)]
        client = RunPod()
        with mock.patch.object(RunPod, 'gpu_types', return_value=catalog) as gpu_types:
            secure = [g['name'] for g in client.gpus('SECURE', 1, 16, blackwell=False)]
            community = [(g['name'], g['blackwell']) for g in client.gpus('COMMUNITY', 1, 16)]
        self.assertEqual(secure, ['RTX 2000 Ada', 'TITAN RTX', 'RTX A5000', 'L4', 'RTX 4090'])
        with mock.patch.object(RunPod, 'gpu_types', return_value=catalog):
            bf16 = [g['name'] for g in RunPod().gpus('SECURE', 1, 16, blackwell=False, bf16=True)]
        self.assertEqual(bf16, ['RTX 2000 Ada', 'RTX A5000', 'L4', 'RTX 4090'])
        # the 2000 Ada isn't rented there (no price), nor the L4
        self.assertEqual(community, [('TITAN RTX', False), ('RTX A5000', False), ('RTX 4090', False),
                                     ('RTX 5000 Ada', False), ('RTX PRO 4500', True), ('RTX 5090', True)])
        gpu_types.assert_called_once()

    def test_the_users_choice_orders_the_gpus(self):
        def gpus(*found):
            return [{'id': gpu_id, 'name': name, 'price': price} for gpu_id, name, price in found]

        a4000 = ('NVIDIA RTX A4000', 'RTX A4000', 0.25)
        rtx3090 = ('NVIDIA GeForce RTX 3090', 'RTX 3090', 0.5)
        a40 = ('NVIDIA A40', 'A40', 0.59)
        l4 = ('NVIDIA L4', 'L4', 0.69)
        mig = ('NVIDIA RTX PRO 6000 Blackwell Server Edition MIG 1g.24gb', 'PRO 6000 MIG 24GB', 0.69)
        l40 = ('NVIDIA L40', 'L40', 0.82)
        rtx4090 = ('NVIDIA GeForce RTX 4090', 'RTX 4090', 0.89)
        found = {'SECURE': gpus(a4000, rtx3090, a40, l4, mig, l40, rtx4090),
                 'COMMUNITY': gpus(rtx4090)}

        def order(choice):
            return [f"{gpu['name']} {cloud[0]}" for cloud, gpu in in_order(found, choice)]

        self.assertEqual(order('cheapest'), ['RTX A4000 S', 'RTX 3090 S', 'A40 S', 'L4 S', 'PRO 6000 MIG 24GB S',
                                             'L40 S', 'RTX 4090 S', 'RTX 4090 C'])
        self.assertEqual(order('mid'), ['RTX 3090 S', 'A40 S', 'L40 S', 'RTX 4090 S', 'RTX 4090 C',
                                        'RTX A4000 S', 'L4 S', 'PRO 6000 MIG 24GB S'])
        # the fastest card in either cloud before the next card
        self.assertEqual(order('fastest'), ['RTX 4090 S', 'RTX 4090 C', 'L40 S', 'A40 S', 'RTX 3090 S',
                                            'RTX A4000 S', 'L4 S', 'PRO 6000 MIG 24GB S'])

    @override_settings(RUNPOD_IMAGE_CUDA13='ghcr.io/o/r:pod-cu130-sha-1')
    def test_blackwell_gets_the_cuda13_image(self):
        job = Job(pk=7, user_id=1)
        body = pod_body(job, 'job-token', timezone.now(), 'NVIDIA GeForce RTX 5090', blackwell=True)
        self.assertEqual((body['image'], body['gpu']['minCudaVersion']), ('ghcr.io/o/r:pod-cu130-sha-1', '13.0'))
        body = pod_body(job, 'job-token', timezone.now(), 'NVIDIA RTX A5000')
        self.assertEqual((body['image'], body['gpu']['minCudaVersion']), ('ghcr.io/o/r:sha-1', '12.6'))

    def test_the_pods_job_id_reaches_the_runner_api(self):
        from django.urls import resolve
        job = Job(pk=7, user_id=1)
        env = pod_body(job, 'job-token', timezone.now(), 'NVIDIA RTX A5000')['env']
        # the very URL runner.py builds from ESCR_JOB
        match = resolve(f"/api/custom/remote-training/runner/{env['ESCR_JOB']}/run/")
        self.assertEqual(match.kwargs['uid'], job.uid)

    def test_pod_image_goes_with_the_server_image(self):
        from escr_custom.settings import pod_image
        self.assertEqual(pod_image('ghcr.io/o/r:sha-1234567'), 'ghcr.io/o/r:pod-sha-1234567')
        self.assertEqual(pod_image('localhost:5000/r:main'), 'localhost:5000/r:pod-main')
        self.assertEqual(pod_image('localhost:5000/r'), '')
        # its copy elsewhere (RUNPOD_IMAGE_REPOSITORY): the same tag
        self.assertEqual(pod_image('ghcr.io/o/r:latest', 'docker.io/o/pod'), 'docker.io/o/pod:pod-latest')
        self.assertEqual(pod_image('ghcr.io/o/r@sha256:abc'), '')
        self.assertEqual(pod_image(''), '')
        self.assertEqual(pod_image('ghcr.io/o/r:main', '', 'pod-cu130-'), 'ghcr.io/o/r:pod-cu130-main')

    def test_cuda13_image_follows_the_server_image_unless_set(self):
        from escr_custom.settings import cuda13_image
        env = {'ESCR_IMAGE': 'ghcr.io/o/r:main', 'RUNPOD_IMAGE_REPOSITORY': 'docker.io/o/pod'}
        self.assertEqual(cuda13_image(env), 'docker.io/o/pod:pod-cu130-main')
        self.assertEqual(cuda13_image({**env, 'RUNPOD_IMAGE_CUDA13': 'x/y:z'}), 'x/y:z')
        # set but empty: no Blackwell GPUs
        self.assertEqual(cuda13_image({**env, 'RUNPOD_IMAGE_CUDA13': ''}), '')

    def test_client_keeps_the_key_to_itself(self):
        client = RunPod()
        self.assertNotIn(KEY, repr(client))
        response = mock.Mock(status_code=401, text='unauthorized')
        with mock.patch.object(client._session, 'request', return_value=response):
            with self.assertRaises(RunPodError) as raised:
                client.get_pod('x')
        self.assertNotIn(KEY, str(raised.exception))

    @override_settings(RUNPOD_API_KEY='')
    def test_client_needs_the_key(self):
        with self.assertRaises(RunPodError):
            RunPod()


@override_settings(**REMOTE)
class RemoteTestCase(CoreFactoryTestCase):

    def setUp(self):
        super().setUp()
        self.user = self.factory.make_user()
        self.runpod = FakeRunPod()
        patcher = mock.patch.object(Session, 'client', lambda session: self.runpod)
        patcher.start()
        self.addCleanup(patcher.stop)

    def runner(self, job, token, method, path, **kwargs):
        url = f'/api/custom/remote-training/runner/{job.uid}/{path}'
        return getattr(self.client, method)(url, HTTP_AUTHORIZATION=f'Bearer {token}', **kwargs)

    def checkpoint(self, folder):
        from lightning.pytorch.callbacks import ModelCheckpoint
        return ModelCheckpoint(dirpath=folder, filename='checkpoint_epoch={epoch}',
                               auto_insert_metric_name=False, monitor='val_metric', mode='max',
                               save_top_k=-1, save_weights_only=True,
                               save_on_train_epoch_end=False, enable_version_counter=False)


class SessionTestCase(RemoteTestCase):

    def test_a_fit_on_the_pod(self):
        job = Job.objects.create(user=self.user)
        session = Session.begin(job.pk, 'task-1', 'recognition')
        self.addCleanup(session.close, Job.FAILED)
        arrow = write(os.path.join(MEDIA, 'tmp', 'train.arrow'), b'lines')
        model_dir = os.path.join(MEDIA, 'models', 'm1')
        epochs = []

        class Feedback:
            def on_train_epoch_end(self, trainer, module):
                epochs.append((trainer.current_epoch, trainer.logged_metrics.get('val_accuracy')))

        checkpoint = self.checkpoint(model_dir)
        trainer = RemoteTrainer(session, {'callbacks': [Feedback(), checkpoint],
                                          'accelerator': 'cpu', 'devices': 'auto',
                                          'max_epochs': 2})
        captured = {}
        token = 'pod-token'

        def pod(seconds):
            """The pod's side, one step per wait of the server."""
            job.refresh_from_db()
            if 'bundle' not in captured:
                self.assertEqual(job.message, Job.BOOTING)
                work = self.runner(job, token, 'get', 'run/').json()
                self.assertEqual(Job.objects.get(pk=job.pk).message, Job.LOADING)
                self.assertEqual(work['run'], 1)
                tar = self.runner(job, token, 'get', 'run/1/bundle/')
                data = b''.join(tar.streaming_content)
                self.assertEqual(hashlib.sha256(data).hexdigest(), work['sha256'])
                captured['bundle'] = data
                content = b'weights'
                name = 'checkpoint_epoch=0.ckpt'
                r = self.runner(job, token, 'put', f'run/1/files/{name}/?offset=0', data=content,
                                content_type='application/octet-stream')
                self.assertEqual(r.json()['size'], len(content))
                r = self.runner(job, token, 'post', f'run/1/files/{name}/complete/',
                                data={'size': len(content),
                                      'sha256': hashlib.sha256(content).hexdigest()},
                                content_type='application/json')
                self.assertEqual(r.status_code, 200, r.content)
                self.runner(job, token, 'post', 'run/1/epoch/',
                            data={'epoch': 0, 'metrics': {'val_accuracy': 0.9}, 'files': [name]},
                            content_type='application/json')
                self.runner(job, token, 'post', 'run/1/done/',
                            data={'best': name, 'score': 0.9}, content_type='application/json')

        steps = [Job.objects.get(pk=job.pk).message]
        write_bundle = Session._write_bundle

        def packing(session, *args):
            steps.append(Job.objects.get(pk=job.pk).message)
            return write_bundle(session, *args)

        with mock.patch('escr_custom.remote.models.secrets.token_urlsafe', return_value=token), \
                mock.patch.object(Session, '_sleep', side_effect=pod), \
                mock.patch.object(Session, '_write_bundle', packing):
            trainer.fit(ModuleRecipe(dict, {'c': 1}), DataRecipe(dict, DataConfig(training_data=[arrow])))
        self.assertEqual(steps, [Job.PREPARING, Job.PACKING])

        # upstream's callbacks saw the epoch; the best checkpoint is where upstream looks
        self.assertEqual(epochs, [(0, 0.9)])
        self.assertEqual(checkpoint.best_model_score, 0.9)
        self.assertTrue(os.path.isfile(checkpoint.best_model_path))
        self.assertEqual(os.path.realpath(os.path.dirname(checkpoint.best_model_path)),
                         os.path.realpath(model_dir))
        # the bundle: the settings and the dataset
        with tarfile.open(fileobj=io.BytesIO(captured['bundle'])) as tar:
            self.assertEqual(bundle.version_mismatch(tar.extractfile(bundle.VERSIONS_NAME).read()), '')
            spec = pickle.loads(tar.extractfile(bundle.SPEC_NAME).read())
            self.assertEqual(spec['trainer'], {'max_epochs': 2})
            self.assertEqual(spec['checkpoint']['filename'], 'checkpoint_epoch={epoch}')
            self.assertFalse(spec['checkpoint']['enable_version_counter'])
            name = spec['data']['config'].training_data[0]
            self.assertEqual(tar.extractfile(name).read(), b'lines')
        # one pod, the very image, terminated at the end; the token revoked
        body, _key = self.runpod.created[0]
        self.assertEqual(body['image'], 'ghcr.io/o/r:sha-1')
        session.close(Job.DONE)  # as hooks._end does when the task succeeds
        job.refresh_from_db()
        self.assertEqual(self.runpod.terminated, ['pod1'])
        self.assertEqual((job.status, job.token_hash), (Job.DONE, ''))
        self.assertIsNotNone(job.pod_released_at)
        self.assertEqual(self.runner(job, token, 'get', 'run/').status_code, 403)
        self.assertFalse(os.path.exists(job.work_dir))

    def test_an_ended_training_keeps_its_reason(self):
        job = Job.objects.create(user=self.user, status=Job.CANCELED, message='Canceled by its user.')
        Session.begin(job.pk, 'task-1', 'recognition').close(Job.FAILED)
        job.refresh_from_db()
        self.assertEqual((job.status, job.message), (Job.CANCELED, 'Canceled by its user.'))

    def test_a_failure_on_the_pod_fails_the_training_and_ends_the_pod(self):
        job = Job.objects.create(user=self.user)
        session = Session.begin(job.pk, 'task-1', 'recognition')
        arrow = write(os.path.join(MEDIA, 'tmp', 'train.arrow'))
        trainer = RemoteTrainer(session, {'callbacks': [self.checkpoint(os.path.join(MEDIA, 'm2'))]})

        def pod(seconds):
            Job.objects.filter(pk=job.pk).update(run_state=Job.RUN_FAILED,
                                                 result={'error': 'CUDA out of memory'})

        with mock.patch.object(Session, '_sleep', side_effect=pod):
            with self.assertRaisesRegex(RemoteTrainingError, 'CUDA out of memory'):
                trainer.fit(ModuleRecipe(dict, {}), DataRecipe(dict, DataConfig(training_data=[arrow])))
        job.refresh_from_db()
        self.assertEqual(job.status, Job.FAILED)
        self.assertEqual(self.runpod.terminated, ['pod1'])

    def unusable_gpus(self, folder, count):
        """A fit whose first `count` pods have no usable GPU; the next one fails otherwise."""
        job = Job.objects.create(user=self.user)
        session = Session.begin(job.pk, 'task-1', 'recognition')
        arrow = write(os.path.join(MEDIA, 'tmp', 'train.arrow'))
        trainer = RemoteTrainer(session, {'callbacks': [self.checkpoint(os.path.join(MEDIA, folder))]})
        tokens = [f'token-{i}' for i in range(1, 5)]

        def pod(seconds):
            number = len(self.runpod.created)
            token = tokens[number - 1]
            if number > 1:  # the dropped pod gets no work
                self.assertEqual(self.runner(job, tokens[number - 2], 'get', 'run/').status_code, 403)
            self.assertEqual(self.runner(job, token, 'get', 'run/').json()['run'], 1)
            unusable = number <= count
            self.runner(job, token, 'post', 'run/1/fail/', content_type='application/json',
                        data={'error': 'Error 802' if unusable else 'stop', 'no_gpu': unusable})

        with mock.patch('escr_custom.remote.models.secrets.token_urlsafe', side_effect=tokens), \
                mock.patch.object(Session, '_sleep', side_effect=pod), \
                self.assertRaises(RemoteTrainingError) as failure:
            trainer.fit(ModuleRecipe(dict, {}), DataRecipe(dict, DataConfig(training_data=[arrow])))
        return str(failure.exception)

    def test_an_unusable_gpu_is_replaced(self):
        self.assertIn('stop', self.unusable_gpus('m13', 1))
        self.assertEqual([body['gpu']['id'] for body, _ in self.runpod.created],
                         ['NVIDIA RTX A5000', 'NVIDIA RTX A4000'])
        # another key, or RunPod would answer with the first pod
        self.assertEqual(len({key for _, key in self.runpod.created}), 2)
        self.assertEqual(self.runpod.terminated, ['pod1', 'pod2'])

    def test_unusable_gpus_end_the_training_after_three_pods(self):
        self.assertIn('Error 802', self.unusable_gpus('m14', 5))
        self.assertEqual(self.runpod.terminated, ['pod1', 'pod2', 'pod3'])

    def test_a_cancel_ends_the_pod(self):
        job = Job.objects.create(user=self.user)
        session = Session.begin(job.pk, 'task-1', 'recognition')
        arrow = write(os.path.join(MEDIA, 'tmp', 'train.arrow'))
        trainer = RemoteTrainer(session, {'callbacks': [self.checkpoint(os.path.join(MEDIA, 'm3'))]})

        def sigterm(seconds):
            session._on_sigterm(15, None)
            session._check_signal()

        from escr_custom.remote.session import RemoteTrainingCanceled
        with mock.patch.object(Session, '_sleep', side_effect=sigterm):
            with self.assertRaises(RemoteTrainingCanceled):
                trainer.fit(ModuleRecipe(dict, {}), DataRecipe(dict, DataConfig(training_data=[arrow])))
        job.refresh_from_db()
        self.assertEqual(job.status, Job.CANCELED)
        self.assertEqual(self.runpod.terminated, ['pod1'])

    def epochs_then(self, folder, then, events=2):
        """A fit whose pod sends its epochs, then `then(job)` happens."""
        job = Job.objects.create(user=self.user)
        session = Session.begin(job.pk, 'task-1', 'recognition')
        self.addCleanup(session.close, Job.FAILED)
        arrow = write(os.path.join(MEDIA, 'tmp', 'train.arrow'))
        checkpoint = self.checkpoint(os.path.join(MEDIA, folder))
        trainer = RemoteTrainer(session, {'callbacks': [checkpoint]})
        sent = [{'epoch': epoch, 'metrics': {'val_metric': score}, 'files': [f'checkpoint_epoch={epoch}.ckpt']}
                for epoch, score in enumerate([0.8, 0.7][:events])]

        def pod(seconds):
            Job.objects.filter(pk=job.pk).update(status=Job.RUNNING, run_state=Job.RUN_RUNNING, events=sent,
                                                 files=[name for event in sent for name in event['files']])
            then(job)

        with mock.patch.object(Session, '_sleep', side_effect=pod):
            trainer.fit(ModuleRecipe(dict, {}), DataRecipe(dict, DataConfig(training_data=[arrow])))
        return job, checkpoint

    @override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
    def test_a_stop_ends_the_training_at_once_with_its_best_epoch(self):
        job, checkpoint = self.epochs_then('m8', lambda job: stopping.request('task-1'))
        self.assertEqual(os.path.basename(checkpoint.best_model_path), 'checkpoint_epoch=0.ckpt')
        self.assertEqual(checkpoint.best_model_score, 0.8)

    def test_a_pod_gone_after_its_epochs_keeps_the_best(self):
        report = TaskReport.objects.create(user=self.user, task_id='task-1', label='x', method='m')
        # it exits once it sent its epochs
        self.runpod.get_pod = lambda pod_id: {'status': 'EXITED' if Job.objects.get().events else 'RUNNING'}
        with mock.patch('escr_custom.remote.session.POD_CHECK_SECONDS', -1):
            job, checkpoint = self.epochs_then('m9', lambda job: None)
        self.assertEqual(os.path.basename(checkpoint.best_model_path), 'checkpoint_epoch=0.ckpt')
        report.refresh_from_db()
        self.assertIn('The GPU pod stopped (exited)', report.messages)

    def test_a_pod_gone_before_its_first_epoch_fails_the_training(self):
        # it ends once it reached the server, before an epoch
        self.runpod.get_pod = lambda pod_id: {'status': 'TERMINATED' if Job.objects.get().pod_seen_at else 'RUNNING'}
        seen = lambda job: Job.objects.filter(pk=job.pk).update(pod_seen_at=timezone.now())  # noqa: E731
        with mock.patch('escr_custom.remote.session.POD_CHECK_SECONDS', -1), \
                self.assertRaisesRegex(RemoteTrainingError, 'before its first epoch'):
            self.epochs_then('m10', seen, events=0)
        self.assertEqual(Job.objects.get().status, Job.FAILED)

    def test_a_pod_that_never_starts_fails_the_training(self):
        job = Job.objects.create(user=self.user)
        session = Session.begin(job.pk, 'task-1', 'recognition')
        arrow = write(os.path.join(MEDIA, 'tmp', 'train.arrow'))
        trainer = RemoteTrainer(session, {'callbacks': [self.checkpoint(os.path.join(MEDIA, 'm4'))]})

        def later(seconds):
            Job.objects.filter(pk=job.pk).update(pod_requested_at=timezone.now() - timedelta(hours=1))

        with mock.patch.object(Session, '_sleep', side_effect=later):
            with self.assertRaisesRegex(RemoteTrainingError, 'did not start'):
                trainer.fit(ModuleRecipe(dict, {}), DataRecipe(dict, DataConfig(training_data=[arrow])))
        self.assertEqual(self.runpod.terminated, ['pod1'])

    def start(self, folder, refusals, gpu_choice='cheapest'):
        """A fit whose pod RunPod gives after turning down the first refusals."""
        self.runpod.free_after = refusals
        job = Job.objects.create(user=self.user)
        session = Session.begin(job.pk, 'task-1', 'recognition', gpu_choice)
        arrow = write(os.path.join(MEDIA, 'tmp', 'train.arrow'))
        trainer = RemoteTrainer(session, {'callbacks': [self.checkpoint(os.path.join(MEDIA, folder))]})

        def pod(seconds):
            Job.objects.filter(pk=job.pk).update(run_state=Job.RUN_FAILED, result={'error': 'stop'})

        with mock.patch.object(Session, '_sleep', side_effect=pod):
            with self.assertRaisesRegex(RemoteTrainingError, 'stop'):
                trainer.fit(ModuleRecipe(dict, {}), DataRecipe(dict, DataConfig(training_data=[arrow])))
        job.refresh_from_db()
        return job

    def test_a_bf16_training_asks_for_gpus_with_bf16(self):
        job = Job.objects.create(user=self.user)
        session = Session.begin(job.pk, 'task-1', 'recognition')
        arrow = write(os.path.join(MEDIA, 'tmp', 'train.arrow'))
        trainer = RemoteTrainer(session, {'callbacks': [self.checkpoint(os.path.join(MEDIA, 'm11'))],
                                          'precision': 'bf16-mixed'})
        fail = lambda seconds: Job.objects.filter(pk=job.pk).update(  # noqa: E731
            run_state=Job.RUN_FAILED, result={'error': 'stop'})
        with mock.patch.object(Session, '_sleep', side_effect=fail), self.assertRaises(RemoteTrainingError):
            trainer.fit(ModuleRecipe(dict, {}), DataRecipe(dict, DataConfig(training_data=[arrow])))
        self.assertTrue(self.runpod.bf16)

    def test_the_users_choice_of_gpu_is_rented(self):
        found = [{'id': 'NVIDIA RTX A4000', 'name': 'RTX A4000', 'price': 0.25, 'blackwell': False},
                 {'id': 'NVIDIA GeForce RTX 4090', 'name': 'RTX 4090', 'price': 0.89, 'blackwell': False}]
        with mock.patch.object(self.runpod, 'gpus', return_value=found):
            job = self.start('m12', refusals=0, gpu_choice='fastest')
        self.assertEqual(job.gpu, 'RTX 4090 (secure)')

    def test_the_task_hands_the_choice_to_the_session(self):
        for remote, choice in (({'job': 1, 'gpu': 'fastest'}, 'fastest'), ({'job': 1}, 'cheapest')):
            with mock.patch.object(Session, 'begin') as begin, mock.patch.dict(hooks._current):
                hooks._start(task_id='t', task=tasks.train_from_collection, kwargs={hooks.REMOTE_KWARG: remote})
            self.assertEqual(begin.call_args.args[3], choice)

    def test_no_free_gpu_tries_the_next_gpu(self):
        job = self.start('m5', refusals=1)
        (refused, first_key), = self.runpod.refused
        (body, key), = self.runpod.created
        self.assertEqual((refused['gpu']['id'], refused['cloud']), ('NVIDIA RTX A5000', 'SECURE'))
        self.assertEqual((body['gpu']['id'], body['cloud']), ('NVIDIA RTX A4000', 'SECURE'))
        self.assertNotEqual(first_key, key)
        self.assertEqual(job.gpu, 'RTX A4000 (secure)')

    @override_settings(RUNPOD_CLOUD='SECURE,COMMUNITY')
    def test_then_the_next_cloud(self):
        job = self.start('m7', refusals=2)
        self.assertEqual([(b['gpu']['id'], b['cloud']) for b, _ in self.runpod.refused],
                         [('NVIDIA RTX A5000', 'SECURE'), ('NVIDIA RTX A4000', 'SECURE')])
        (body, _key), = self.runpod.created
        self.assertEqual((body['gpu']['id'], body['cloud']), ('NVIDIA RTX A5000', 'COMMUNITY'))
        self.assertEqual(job.gpu, 'RTX A5000 (community)')

    def test_no_free_gpu_waits_then_gives_up(self):
        self.runpod.free_after = 1000
        job = Job.objects.create(user=self.user)
        session = Session.begin(job.pk, 'task-1', 'recognition')
        arrow = write(os.path.join(MEDIA, 'tmp', 'train.arrow'))
        trainer = RemoteTrainer(session, {'callbacks': [self.checkpoint(os.path.join(MEDIA, 'm6'))]})
        waits = []

        def later(seconds):
            job.refresh_from_db()
            waits.append(job.message)
            Job.objects.filter(pk=job.pk).update(
                pod_requested_at=job.pod_requested_at - timedelta(minutes=20))

        with mock.patch.object(Session, '_sleep', side_effect=later):
            with self.assertRaisesRegex(RemoteTrainingError, 'No GPU was free'):
                trainer.fit(ModuleRecipe(dict, {}), DataRecipe(dict, DataConfig(training_data=[arrow])))
        self.assertEqual(len(waits), 2)  # asked again after each wait, then 30 minutes were up
        self.assertIn('Waiting', waits[0])
        self.assertEqual(len(self.runpod.refused), 6)  # both GPUs, three times
        self.assertEqual(self.runpod.created, [])
        job.refresh_from_db()
        self.assertEqual((job.status, job.token_hash), (Job.FAILED, ''))

    @override_settings(RUNPOD_API_KEY='')
    def test_without_the_key_nothing_starts(self):
        job = Job.objects.create(user=self.user)
        session = Session.begin(job.pk, 'task-1', 'recognition')
        trainer = RemoteTrainer(session, {'callbacks': []})
        with self.assertRaisesRegex(RemoteTrainingError, 'RUNPOD_API_KEY'):
            trainer.fit(ModuleRecipe(dict, {}), DataRecipe(dict, DataConfig()))
        self.assertEqual(self.runpod.created, [])


class RunnerApiTestCase(RemoteTestCase):

    def setUp(self):
        super().setUp()
        self.job = Job.objects.create(user=self.user, status=Job.RUNNING, run=1,
                                      run_state=Job.RUN_RUNNING, run_dir='models/x')
        self.token = self.job.new_token()
        self.job.save()

    def test_only_the_jobs_token_opens_it(self):
        self.assertEqual(self.runner(self.job, 'wrong', 'get', 'run/').status_code, 403)
        self.assertEqual(self.client.get(f'/api/custom/remote-training/runner/{self.job.uid}/run/')
                         .status_code, 403)
        other = Job.objects.create(user=self.user)
        other_token = other.new_token()
        other.save()
        self.assertEqual(self.runner(self.job, other_token, 'get', 'run/').status_code, 403)
        self.assertEqual(self.runner(self.job, self.token, 'get', 'run/').status_code, 200)

    def test_an_ended_training_tells_the_pod_to_stop(self):
        Job.objects.filter(pk=self.job.pk).update(status=Job.CANCELED)
        self.assertEqual(self.runner(self.job, self.token, 'get', 'run/').json(), {'stop': True})
        self.assertEqual(self.runner(self.job, self.token, 'post', 'run/1/heartbeat/').status_code, 410)

    def test_checkpoints_only(self):
        r = self.runner(self.job, self.token, 'put', 'run/1/files/evil.py/?offset=0', data=b'x',
                        content_type='application/octet-stream')
        self.assertEqual(r.status_code, 400)
        self.assertFalse(os.path.exists(os.path.join(MEDIA, 'models', 'x', 'evil.py.part')))

    def test_chunks_resume_and_damage_is_refused(self):
        name = 'checkpoint_epoch=1.ckpt'
        url = f'run/1/files/{name}/'
        put = lambda offset, data: self.runner(  # noqa: E731
            self.job, self.token, 'put', f'{url}?offset={offset}', data=data,
            content_type='application/octet-stream')
        self.assertEqual(put(0, b'abc').json()['size'], 3)
        self.assertEqual(put(0, b'abc').json()['size'], 3)  # sent again: ignored
        r = put(5, b'zz')
        self.assertEqual((r.status_code, r.json()['size']), (409, 3))
        self.assertEqual(put(3, b'def').json()['size'], 6)
        r = self.runner(self.job, self.token, 'post', url + 'complete/',
                        data={'size': 6, 'sha256': 'bad'}, content_type='application/json')
        self.assertEqual(r.status_code, 409)
        self.assertNotIn(name, Job.objects.get(pk=self.job.pk).files)

    def test_the_bundle_survives_a_broken_connection(self):
        from escr_custom.remote import runner
        data = b'0123456789'
        write(os.path.join(self.job.work_dir, 'run-1.tar'), data)
        Job.objects.filter(pk=self.job.pk).update(bundle={'name': 'run-1.tar'})
        offsets = []

        def request(method, url, params, **kwargs):
            offsets.append(params['offset'])
            if len(offsets) == 2:
                raise requests.exceptions.ChunkedEncodingError('Connection broken')
            return self.runner(self.job, self.token, 'get', 'run/1/bundle/', data=params)

        api = runner.Api()
        target = Path(MEDIA) / 'arrived.tar'
        with mock.patch.object(api.session, 'request', side_effect=request), \
                mock.patch.object(runner.time, 'sleep'), \
                mock.patch('escr_custom.remote.views.BUNDLE_CHUNK', 4):
            runner.download(api, 1, target, len(data), hashlib.sha256(data).hexdigest())
        self.assertEqual(target.read_bytes(), data)
        self.assertEqual(offsets, [0, 4, 4, 8])  # only the broken chunk again
        r = self.runner(self.job, self.token, 'get', 'run/1/bundle/?offset=-1')
        self.assertEqual(r.status_code, 400)

    def test_epoch_needs_its_files_and_plain_metrics(self):
        r = self.runner(self.job, self.token, 'post', 'run/1/epoch/',
                        data={'epoch': 1, 'metrics': {}, 'files': ['checkpoint_epoch=1.ckpt']},
                        content_type='application/json')
        self.assertEqual(r.status_code, 400)
        r = self.runner(self.job, self.token, 'post', 'run/1/epoch/',
                        data={'epoch': 1, 'metrics': {'a': 'x'}}, content_type='application/json')
        self.assertEqual(r.status_code, 400)

    @override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
    def test_a_stop_asked_ends_the_fit_on_the_pod(self):
        Job.objects.filter(pk=self.job.pk).update(task_id='task-r')
        post = lambda epoch: self.runner(  # noqa: E731
            self.job, self.token, 'post', 'run/1/epoch/', data={'epoch': epoch, 'metrics': {}},
            content_type='application/json').json()
        self.assertEqual(post(1), {'stop': False, 'finish': False})
        stopping.request('task-r')
        self.assertEqual(post(2), {'stop': False, 'finish': True})

    def test_another_run_is_refused(self):
        self.assertEqual(self.runner(self.job, self.token, 'post', 'run/2/heartbeat/').status_code, 409)


class ReaperTestCase(RemoteTestCase):

    def test_orphan_pods_are_terminated(self):
        now = timezone.now()
        running = Job.objects.create(user=self.user, status=Job.RUNNING, pod_id='mine',
                                     worker_seen_at=now)
        old = (now - timedelta(hours=1)).isoformat()
        self.runpod.pods = [
            {'id': 'mine', 'name': 'escr-train-1-a', 'createdAt': old},
            {'id': 'orphan', 'name': 'escr-train-2-b', 'createdAt': old},
            {'id': 'young', 'name': 'escr-train-3-c', 'createdAt': now.isoformat()},
            {'id': 'theirs', 'name': 'someone-elses-pod', 'createdAt': old},
        ]
        reaper.reap(client=self.runpod, now=now)
        self.assertEqual(self.runpod.terminated, ['orphan'])
        running.refresh_from_db()
        self.assertEqual(running.status, Job.RUNNING)

    def test_a_training_whose_worker_died_fails(self):
        model = OcrModel.objects.create(name='m', owner=self.user, job=OcrModel.MODEL_JOB_RECOGNIZE,
                                        file_size=0, training=True)
        now = timezone.now()
        job = Job.objects.create(user=self.user, model=model, status=Job.RUNNING, pod_id='p1',
                                 worker_seen_at=now - timedelta(hours=1), token_hash='x')
        reaper.reap(client=self.runpod, now=now)
        job.refresh_from_db()
        model.refresh_from_db()
        self.assertEqual((job.status, job.token_hash), (Job.FAILED, ''))
        self.assertFalse(model.training)
        self.assertIn('p1', self.runpod.terminated)

    def test_a_queued_training_canceled_before_it_started(self):
        job = Job.objects.create(user=self.user, task_id='t1')
        TaskReport.objects.create(user=self.user, task_id='t1', label='x', method='m',
                                  workflow_state=TaskReport.WORKFLOW_STATE_CANCELED)
        reaper.reap(client=self.runpod)
        job.refresh_from_db()
        self.assertEqual(job.status, Job.CANCELED)

    def test_ended_trainings_pods_are_terminated_again(self):
        Job.objects.create(user=self.user, status=Job.FAILED, pod_id='p9')
        reaper.reap(client=self.runpod)
        self.assertIn('p9', self.runpod.terminated)
        self.assertIsNotNone(Job.objects.get(pod_id='p9').pod_released_at)


@override_settings(**REMOTE)
class ApiTestCase(CoreFactoryTestCase):

    def setUp(self):
        super().setUp()
        self.user = self.factory.make_user()
        self.user.is_superuser = True
        self.user.save()
        self.client.force_login(self.user)
        self.collection = VirtualCollection.objects.create(owner=self.user, name='c')
        self.url = reverse('custom-collection-train-recognizer', args=[self.collection.pk])

    def post(self, **data):
        return self.client.post(self.url, {'model_name': 'm', **data}, content_type='application/json')

    def test_info_offers_runpod(self):
        remote = self.client.get(reverse('custom-training-info')).json()['remote']
        self.assertEqual((remote['available'], remote['max_price'], remote['min_memory'], remote['active']),
                         (True, 1.0, 16, 0))
        self.assertNotIn(KEY, json.dumps(remote))

    @override_settings(REMOTE_TRAINING=False)
    def test_not_offered(self):
        self.assertFalse(self.client.get(reverse('custom-training-info')).json()['remote']['available'])
        self.assertEqual(self.post(target='runpod').status_code, 400)

    def test_runpod_training_is_queued_for_the_remote_worker(self):
        with mock.patch.object(tasks.train_from_collection, 'apply_async',
                               return_value=mock.Mock(id='task-9')) as apply_async:
            response = self.post(target='runpod', options={'epochs': 5})
        self.assertEqual(response.status_code, 200, response.content)
        job = Job.objects.get(user=self.user)
        self.assertEqual((job.status, job.task_id), (Job.QUEUED, 'task-9'))
        self.assertEqual(apply_async.call_args.kwargs['queue'], 'remote-gpu')
        kwargs = apply_async.call_args.kwargs['kwargs']
        self.assertEqual(kwargs[hooks.REMOTE_KWARG], {'job': job.pk, 'gpu': 'cheapest'})
        # with the defaults the page showed, whatever this worker's environment says
        options = kwargs[hooks.OPTIONS_KWARG]
        self.assertEqual((options['epochs'], options['batch_size'], options['precision']),
                         (5, 8, remote_precision()))
        self.assertNotIn('target', kwargs)

    def test_a_users_next_training_waits_its_turn(self):
        Job.objects.create(user=self.user, status=Job.RUNNING)
        with mock.patch.object(tasks.train_from_collection, 'apply_async') as apply_async:
            response = self.post(target='runpod', options={'epochs': 5})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()['waiting'])
        apply_async.assert_not_called()
        job = Job.objects.get(user=self.user, status=Job.WAITING)
        self.assertEqual(job.held['task'], 'train_from_collection')
        self.assertEqual(job.held['kwargs'][hooks.REMOTE_KWARG], {'job': job.pk, 'gpu': 'cheapest'})

    def test_the_users_choice_of_gpu(self):
        with mock.patch.object(tasks.train_from_collection, 'apply_async',
                               return_value=mock.Mock(id='task-9')) as apply_async:
            response = self.post(target='runpod', gpu='fastest')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(apply_async.call_args.kwargs['kwargs'][hooks.REMOTE_KWARG]['gpu'], 'fastest')
        self.assertEqual(self.post(target='runpod', gpu='H100').status_code, 400)

    def test_unknown_target(self):
        self.assertEqual(self.post(target='colab').status_code, 400)


class TurnsTestCase(RemoteTestCase):
    """Trainings on RunPod take turns between users (remote/turns.py)."""

    def waiting(self, user=None):
        job = Job.objects.create(user=user or self.user)
        turns.hold(job, 'train_from_collection', {'model_pk': 1, hooks.REMOTE_KWARG: {'job': job.pk}})
        return job

    def send(self, user=None):
        with mock.patch.object(tasks.train_from_collection, 'apply_async',
                               return_value=mock.Mock(id='task-1')) as apply_async:
            sent = turns.send_next((user or self.user).pk)
        return sent, apply_async

    def test_sent_when_the_users_training_ends_behind_others(self):
        running = Job.objects.create(user=self.user, status=Job.RUNNING)
        first, second = self.waiting(), self.waiting()
        self.assertEqual(self.send()[0], [])
        Job.objects.filter(pk=running.pk).update(status=Job.DONE)
        sent, apply_async = self.send()
        self.assertEqual(sent, [first.pk])  # the oldest, alone
        self.assertEqual(apply_async.call_args.kwargs['queue'], 'remote-gpu')
        first.refresh_from_db()
        self.assertEqual((first.status, first.task_id, first.held), (Job.QUEUED, 'task-1', {}))
        self.assertEqual(Job.objects.get(pk=second.pk).status, Job.WAITING)

    def test_the_ghost_task_cleanup_knows_the_queue(self):
        # upstream's cleanup_ghost_tasks takes a task waiting in any other for lost
        self.assertIn(turns.QUEUE, [queue.name for queue in settings.CELERY_TASK_QUEUES])

    def test_another_users_training_is_not_held_back(self):
        Job.objects.create(user=self.user, status=Job.RUNNING)
        self.waiting()
        other = self.factory.make_user()
        theirs = self.waiting(other)
        self.assertEqual(self.send(other)[0], [theirs.pk])

    def test_a_failed_send_leaves_it_waiting(self):
        job = self.waiting()
        with mock.patch.object(tasks.train_from_collection, 'apply_async', side_effect=OSError('no broker')):
            self.assertEqual(turns.try_send_next(self.user.pk), [])
        self.assertEqual(Job.objects.get(pk=job.pk).status, Job.WAITING)

    def test_the_end_of_a_training_sends_the_next(self):
        running = Job.objects.create(user=self.user, status=Job.RUNNING)
        job = self.waiting()
        with mock.patch.object(tasks.train_from_collection, 'apply_async',
                               return_value=mock.Mock(id='task-2')):
            Session(running.pk, 'recognition').close(Job.DONE)
        self.assertEqual(Job.objects.get(pk=job.pk).status, Job.QUEUED)

    def test_the_reaper_sends_a_missed_turn_and_leaves_waiting_ones_alone(self):
        Job.objects.create(user=self.user, status=Job.RUNNING, worker_seen_at=timezone.now())
        job = self.waiting()
        Job.objects.filter(pk=job.pk).update(created_at=timezone.now() - timedelta(days=5))
        reaper.reap(client=self.runpod)
        self.assertEqual(Job.objects.get(pk=job.pk).status, Job.WAITING)
        other = self.factory.make_user()
        theirs = self.waiting(other)
        with mock.patch.object(tasks.train_from_collection, 'apply_async',
                               return_value=mock.Mock(id='task-3')):
            reaper.reap(client=self.runpod)
        self.assertEqual(Job.objects.get(pk=theirs.pk).status, Job.QUEUED)

    def test_only_its_user_cancels_a_waiting_training(self):
        Job.objects.create(user=self.user, status=Job.RUNNING)
        job = self.waiting()
        url = reverse('remote-training-cancel', args=[job.pk])
        self.client.force_login(self.factory.make_user())
        self.assertEqual(self.client.post(url).status_code, 404)
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse('report-list')), 'Waiting for its turn')
        self.assertRedirects(self.client.post(url), reverse('report-list'))
        self.assertEqual(Job.objects.get(pk=job.pk).status, Job.CANCELED)
        self.assertEqual(self.client.post(url).status_code, 404)
