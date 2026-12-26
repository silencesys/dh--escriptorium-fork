"""
A training sent to RunPod, on the server's side.

Upstream's task runs as usual in our remote-training worker: it reads the
ground truth, compiles the dataset, loads the base model's file, and saves,
converts and reports the model when training ends. Only kraken's `fit` moves:
while a remote training runs, hooks.py hands upstream's code stand-ins for
kraken's training module, data module and trainer, which record how upstream
built them. `Session.fit` then

1. packs what the training needs (its settings and files, bundle.py) into a
   bundle for the pod;
2. starts the pod, at the first fit: one GPU (the first RunPod has free, in
   the order of the user's choice (gpus.py), within RUNPOD_MAX_GPU_PRICE and
   RUNPOD_MIN_GPU_MEMORY) running this deployment's own image with runner.py,
   terminated by RunPod as soon as runner.py exits, and stopped by RunPod at
   the deadline whatever happens here;
3. waits, passing each epoch the pod reports (with its checkpoint, uploaded
   into the model's folder) to upstream's callbacks, which save the model's
   versions and tell the browser, as when training here;
4. hands upstream's code the best checkpoint, as kraken's trainer would.

When the task ends, however it ends, `close` terminates the pod and revokes
its token. The reaper (reaper.py) catches what is left over if this process
dies first.
"""
import hashlib
import io
import logging
import os
import pickle
import shutil
import signal
import tarfile
import time
from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from escr_custom.training import stopping

from reporting.models import TaskReport

from . import bundle, turns
from .gpus import CHEAPEST, in_order
from .models import RemoteTrainingJob as Job
from .runpod import RunPod, RunPodError

logger = logging.getLogger(__name__)

# runner.py's place in the image
RUNNER = '/usr/src/app/apps/escr_custom/remote/runner.py'
# the lowest host CUDA of RUNPOD_IMAGE_CUDA13 (deploy/pod, CUDA=cu130)
CUDA13 = '13.0'
POLL_SECONDS = 3
POD_CHECK_SECONDS = 60
# how often to ask RunPod again while none of our GPUs is free
CAPACITY_RETRY_SECONDS = 60
# how long the pod waits for the task's next fit before it ends itself
IDLE_SECONDS = 600
# how many pods a fit may get, when their GPUs turn out to be unusable
MAX_PODS = 3


class RemoteTrainingError(Exception):
    """The remote part of a training failed; upstream's task reports it."""


class UnusableGpu(RemoteTrainingError):
    """The pod's host has a GPU that PyTorch cannot use; another may do."""


class RemoteTrainingCanceled(BaseException):
    """
    The training was canceled. Not an Exception, so upstream's task doesn't
    report it as a crash; its `finally` still clears the model's training
    flag.
    """


# ---- stand-ins for what upstream's code builds -----------------------------

class ModuleRecipe:
    """How upstream built kraken's training module."""

    def __init__(self, cls, config, load=None):
        self.cls, self.config, self.load = cls, config, load


class DataRecipe:
    """How upstream built kraken's data module."""

    def __init__(self, cls, config):
        self.cls, self.config = cls, config


class ModuleClass:
    """Stands in for a kraken training module class."""

    def __init__(self, cls):
        self.cls = cls
        self.__name__ = cls.__name__  # upstream logs it

    def __call__(self, config):
        return ModuleRecipe(self.cls, config)

    def load_from_weights(self, path, config):
        return ModuleRecipe(self.cls, config, load=os.fspath(path))


class DataModuleClass:
    """Stands in for a kraken data module class."""

    def __init__(self, cls):
        self.cls = cls
        self.__name__ = cls.__name__

    def __call__(self, config):
        return DataRecipe(self.cls, config)


class RemoteTrainer:
    """Stands in for kraken's trainer: what upstream's code reads of it
    during and after `fit`."""

    def __init__(self, session, kwargs):
        kwargs = dict(kwargs)
        self.callbacks = list(kwargs.pop('callbacks', None) or [])
        kwargs.pop('accelerator', None)
        kwargs.pop('devices', None)
        self.kwargs = kwargs
        self.session = session
        self.current_epoch = 0
        self.logged_metrics = {}
        self.callback_metrics = {}

    @property
    def checkpoint_callback(self):
        from lightning.pytorch.callbacks import ModelCheckpoint
        return next((cb for cb in self.callbacks if isinstance(cb, ModelCheckpoint)), None)

    def fit(self, model, datamodule=None, *args, **kwargs):
        if args or kwargs:
            raise RemoteTrainingError('Upstream calls fit() in a way remote training does not '
                                      'know: update escr_custom/remote.')
        self.session.fit(self, model, datamodule)


def checkpoint_settings(checkpoint):
    """Upstream's checkpoint callback, as the pod rebuilds it."""
    return {
        'filename': checkpoint.filename,
        'monitor': checkpoint.monitor,
        'mode': checkpoint.mode,
        'save_top_k': checkpoint.save_top_k,
        'save_weights_only': checkpoint.save_weights_only,
        'auto_insert_metric_name': checkpoint.auto_insert_metric_name,
        'save_on_train_epoch_end': getattr(checkpoint, '_save_on_train_epoch_end', None),
        'enable_version_counter': getattr(checkpoint, '_enable_version_counter', True),
    }


def missing_settings():
    names = ('RUNPOD_API_KEY', 'RUNPOD_IMAGE', 'REMOTE_TRAINING_SERVER_URL')
    return [name for name in names if not getattr(settings, name, '')]


def clouds():
    """RUNPOD_CLOUD: where a pod may run, in the order to try."""
    names = [c.strip().upper() for c in settings.RUNPOD_CLOUD.split(',')]
    return [c for c in dict.fromkeys(names) if c in ('SECURE', 'COMMUNITY')] or ['SECURE']


def min_cuda():
    """The lowest CUDA a pod's host may have (RUNPOD_MIN_CUDA), or '' for any."""
    return settings.RUNPOD_MIN_CUDA.strip()


def names(gpus):
    """The GPU types of {cloud: gpus}, each named once."""
    return ', '.join(dict.fromkeys(gpu['name'] for found in gpus.values() for gpu in found))


def pod_body(job, token, deadline, gpu_id, cloud=None, blackwell=False):
    gpu = {'id': gpu_id, 'count': 1}
    # a Blackwell GPU gets the CUDA 13 image, on a host that runs it
    cuda = CUDA13 if blackwell else min_cuda()
    if cuda:
        gpu['minCudaVersion'] = cuda
    body = {
        'name': f'{settings.RUNPOD_POD_PREFIX}-{job.pk}-{job.uid.hex[:8]}',
        'image': settings.RUNPOD_IMAGE_CUDA13 if blackwell else settings.RUNPOD_IMAGE,
        'cloud': cloud or clouds()[0],
        'gpu': gpu,
        'disk': settings.RUNPOD_DISK_GB,
        'entrypoint': ['python', RUNNER],
        'cmd': [],
        'ports': [],
        'env': {
            'ESCR_SERVER': settings.REMOTE_TRAINING_SERVER_URL,
            # as the runner's URLs take it (runner/<uuid:uid>/...: with dashes)
            'ESCR_JOB': str(job.uid),
            'ESCR_JOB_TOKEN': token,
            'ESCR_DEADLINE': str(int(deadline.timestamp())),
            'ESCR_IDLE_SECONDS': str(IDLE_SECONDS),
            'ESCR_LOAD_THREADS': str(settings.REMOTE_TRAINING_LOAD_THREADS),
            'PYTHONUNBUFFERED': '1',
        },
        # runner.py exiting, for whatever reason, ends the pod for good
        'restarts': {'policy': 'NEVER', 'terminateOnExit': True},
        # and RunPod stops it at the deadline even if nothing else does
        'stopAt': deadline.isoformat(),
    }
    if settings.RUNPOD_REGISTRY_ID:
        body['registry'] = settings.RUNPOD_REGISTRY_ID
    return body


def file_digest(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def media_relative(path):
    """A folder inside MEDIA_ROOT, relative to it."""
    root = os.path.realpath(settings.MEDIA_ROOT)
    path = os.path.realpath(path)
    if not path.startswith(root + os.sep):
        raise RemoteTrainingError(f'{path} is not inside MEDIA_ROOT.')
    return os.path.relpath(path, root)


class Session:
    """One remote training, for the lifetime of its Celery task."""

    def __init__(self, job_pk, kind, gpu_choice=CHEAPEST):
        self.job_pk = job_pk
        self.kind = kind  # recognition or segmentation, as hooks.py names them
        self.gpu_choice = gpu_choice
        self.canceled = False
        self.error = None
        self.closed = False
        self._client = None
        self._previous_handler = None
        self._attempts = 0  # pods asked for
        self._gpu = None  # the pod's (cloud, GPU id)
        self._unusable = []  # those whose pod had no usable GPU

    @classmethod
    def begin(cls, job_pk, task_id, kind, gpu_choice=CHEAPEST):
        session = cls(job_pk, kind, gpu_choice)
        updates = {'worker_seen_at': timezone.now()}
        if task_id:
            updates['task_id'] = task_id
        Job.objects.filter(pk=job_pk).update(**updates)
        session._say(Job.PREPARING)
        session._catch_sigterm()
        return session

    @classmethod
    def broken(cls, job_pk, kind, error):
        """A session that could not begin: its fit fails at once."""
        session = cls(job_pk, kind)
        session.error = f'Remote training could not begin: {error}'
        return session

    # ---- what hooks.py hands upstream's code -----------------------------

    def stand_ins(self, data_module_class, module_class):
        return DataModuleClass(data_module_class), ModuleClass(module_class)

    def trainer(self, **kwargs):
        return RemoteTrainer(self, kwargs)

    # ---- a fit -----------------------------------------------------------

    def fit(self, trainer, module, data):
        try:
            if self.error:
                raise RemoteTrainingError(self.error)
            if not isinstance(module, ModuleRecipe) or not isinstance(data, DataRecipe):
                raise RemoteTrainingError('Upstream built the training in a way remote training '
                                          'does not know: update escr_custom/remote.')
            missing = missing_settings()
            if missing:
                raise RemoteTrainingError(f'Remote training is not set up: {", ".join(missing)} '
                                          'missing for the remote-training worker.')
            job = self._job()
            self._check_stop(job)
            checkpoint = trainer.checkpoint_callback
            if checkpoint is None or not checkpoint.dirpath:
                raise RemoteTrainingError('Upstream trains without a checkpoint folder: '
                                          'update escr_custom/remote.')
            run = job.run + 1
            run_dir = media_relative(checkpoint.dirpath)
            self._say(Job.PACKING)
            info = self._write_bundle(job, run, trainer, module, data, checkpoint)
            bf16 = str(trainer.kwargs.get('precision', '')).startswith('bf16')
            if not job.pod_id:
                self._start_pod(job, bf16)
            while True:
                Job.objects.filter(pk=job.pk).update(
                    run=run, run_state=Job.RUN_PENDING, run_dir=run_dir, bundle=info,
                    events=[], result={}, files=[], worker_seen_at=timezone.now())
                try:
                    self._wait(trainer, checkpoint, run)
                    break
                except UnusableGpu as e:
                    self._unusable.append(self._gpu)
                    if len(self._unusable) >= MAX_PODS:
                        raise
                    self._drop_pod(e)
                    self._start_pod(job, bf16)
        except RemoteTrainingCanceled:
            self.close(Job.CANCELED, 'Canceled.')
            raise
        except Exception as e:
            message = str(e) if isinstance(e, (RemoteTrainingError, RunPodError)) else \
                f'{type(e).__name__}: {e}'
            self.error = message
            self.close(Job.FAILED, message)
            self._notify(message)
            if isinstance(e, RemoteTrainingError):
                raise
            raise RemoteTrainingError(message) from e

    def _write_bundle(self, job, run, trainer, module, data, checkpoint):
        packer = bundle.Packer()
        data_config = bundle.pack(data.config, packer)
        load = packer.add(module.load) if module.load else None
        spec = {
            'version': 1,
            'module': {'cls': module.cls, 'config': module.config, 'load': load},
            'data': {'cls': data.cls, 'config': data_config},
            'trainer': dict(trainer.kwargs),
            'checkpoint': checkpoint_settings(checkpoint),
        }
        os.makedirs(job.work_dir, exist_ok=True)
        for old in os.listdir(job.work_dir):  # earlier runs' bundles
            os.remove(os.path.join(job.work_dir, old))
        name = f'run-{run}.tar'
        path = os.path.join(job.work_dir, name)
        payload = pickle.dumps(spec)
        with tarfile.open(path, 'w') as tar:
            for arcname, content in ((bundle.VERSIONS_NAME, bundle.versions_json()),
                                     (bundle.SPEC_NAME, payload)):
                member = tarfile.TarInfo(arcname)
                member.size = len(content)
                tar.addfile(member, io.BytesIO(content))
            for arcname, source in packer.files.items():
                tar.add(source, arcname=arcname, recursive=False)
        logger.info('Remote training %s: run %s bundle of %s files, %.1f MB',
                    job.pk, run, len(packer.files), os.path.getsize(path) / 1e6)
        return {'name': name, 'size': os.path.getsize(path), 'sha256': file_digest(path),
                # for My Tasks: how far the training may go
                'kind': self.kind, 'max_epochs': trainer.kwargs.get('max_epochs')}

    def _start_pod(self, job, bf16=False):
        """Asks RunPod for a pod on the first of our GPUs it has free (with
        bf16, for a bf16 training), in the order of the user's choice, those
        that proved unusable last; while none is free, asks again."""
        self._say(Job.LOOKING)
        token = job.new_token()
        client = self.client()
        gpus = {cloud: client.gpus(cloud, settings.RUNPOD_MAX_GPU_PRICE, settings.RUNPOD_MIN_GPU_MEMORY,
                                   blackwell=bool(settings.RUNPOD_IMAGE_CUDA13), bf16=bf16)
                for cloud in clouds()}
        if not any(gpus.values()):
            raise RemoteTrainingError(
                f'RunPod rents no GPU{" with bf16" if bf16 else ""} with '
                f'{settings.RUNPOD_MIN_GPU_MEMORY} GB or more for '
                f'${settings.RUNPOD_MAX_GPU_PRICE:g} an hour or less (RUNPOD_MAX_GPU_PRICE, '
                'RUNPOD_MIN_GPU_MEMORY).')
        # the token works from now on, so the pod is never refused
        Job.objects.filter(pk=job.pk).update(
            token_hash=job.token_hash, pod_requested_at=timezone.now(), status=Job.STARTING)
        order = sorted(in_order(gpus, self.gpu_choice),
                       key=lambda pair: (pair[0], pair[1]['id']) in self._unusable)
        while True:
            for cloud, gpu in order:
                self._attempts += 1
                now = timezone.now()
                deadline = now + timedelta(hours=settings.REMOTE_TRAINING_MAX_HOURS)
                body = pod_body(job, token, deadline, gpu['id'], cloud, gpu['blackwell'])
                Job.objects.filter(pk=job.pk).update(deadline=deadline, worker_seen_at=now)
                try:
                    # one key per attempt: the client's own retries of it never
                    # make a second pod, and RunPod does not replay a refusal
                    pod = client.create_pod(body, idempotency_key=f'escr-{job.uid.hex}-{self._attempts}')
                except RunPodError as e:
                    if not e.no_capacity:
                        raise
                    logger.info('Remote training %s: no %s free in %s cloud',
                                job.pk, gpu['id'], cloud.lower())
                    continue
                self._gpu = (cloud, gpu['id'])
                # the pod's own time to start counts from here
                Job.objects.filter(pk=job.pk).update(
                    pod_id=pod['id'], pod_cost_per_hour=pod.get('cost'), pod_requested_at=now,
                    gpu=f"{gpu['name']} ({cloud.lower()})"[:100], message=Job.BOOTING)
                logger.info('Remote training %s: pod %s requested (%s, %s cloud, until %s)',
                            job.pk, pod['id'], gpu['id'], cloud.lower(), deadline.isoformat())
                return
            job = self._job()
            self._check_stop(job)
            waited = timezone.now() - job.pod_requested_at
            if waited > timedelta(minutes=settings.REMOTE_TRAINING_START_MINUTES):
                where = ' or '.join(c.lower() for c in clouds())
                raise RemoteTrainingError(
                    f'No GPU was free on RunPod ({names(gpus)}; {where} '
                    f'cloud) for {settings.REMOTE_TRAINING_START_MINUTES:g} minutes. Try again later.')
            Job.objects.filter(pk=job.pk).update(
                message=Job.NO_GPU_FREE, worker_seen_at=timezone.now())
            self._sleep(CAPACITY_RETRY_SECONDS)

    def _drop_pod(self, error):
        """Terminates a pod whose GPU is unusable, before asking for another."""
        job = self._job()
        logger.warning('Remote training %s: pod %s (%s): %s', job.pk, job.pod_id, job.gpu, error)
        self._report(f'{job.gpu}: {error}\nTrying another GPU.')
        try:
            self.client().terminate_pod(job.pod_id)
        except RunPodError as e:
            logger.error('Remote training %s: could not terminate pod %s (%s); '
                         'the reaper will retry.', job.pk, job.pod_id, e)
        Job.objects.filter(pk=job.pk).update(pod_id='', pod_seen_at=None, gpu='', token_hash='')

    def _wait(self, trainer, checkpoint, run):
        applied = 0
        last_pod_check = time.monotonic()
        pod_stopped = None
        while True:
            self._check_signal()
            job = self._job()
            self._check_stop(job)
            if job.run != run:
                raise RemoteTrainingError('The training lost track of its run.')
            for event in job.events[applied:]:
                self._apply(trainer, event)
                applied += 1
            if job.run_state == Job.RUN_DONE:
                best = job.result.get('best')
                score = job.result.get('score')
                checkpoint.best_model_path = os.path.join(checkpoint.dirpath, best) if best else ''
                checkpoint.best_model_score = float(score) if score is not None else None
                return
            if job.run_state == Job.RUN_FAILED:
                failure = UnusableGpu if job.result.get('no_gpu') else RemoteTrainingError
                raise failure(
                    f"The training failed on the GPU: {job.result.get('error') or 'no reason given'}")
            # stopped by its user, or its pod gone: it ends at once with its best epoch so far
            asked = stopping.requested(job.task_id)
            if (asked or pod_stopped) and self._keep_best(job, checkpoint):
                if not asked:
                    self._report(f'The GPU pod stopped ({pod_stopped}) before the training ended: '
                                 'the training keeps its best model so far.')
                return
            if pod_stopped:
                self._pod_failed(job, pod_stopped)
            now = timezone.now()
            self._check_time(job, now)
            if time.monotonic() - last_pod_check > POD_CHECK_SECONDS:
                last_pod_check = time.monotonic()
                pod_stopped = self._stopped_pod(job)
                if pod_stopped:
                    continue  # read the job again: it may have ended, or sent epochs, meanwhile
            Job.objects.filter(pk=job.pk).update(worker_seen_at=now)
            self._sleep(POLL_SECONDS)

    def _apply(self, trainer, event):
        """An epoch on the pod, for upstream's callbacks."""
        from lightning.pytorch.callbacks import ModelCheckpoint
        trainer.current_epoch = event['epoch']
        trainer.logged_metrics = dict(event.get('metrics') or {})
        trainer.callback_metrics = dict(trainer.logged_metrics)
        for callback in trainer.callbacks:
            if isinstance(callback, ModelCheckpoint):
                continue  # it ran on the pod
            hook = getattr(callback, 'on_train_epoch_end', None)
            if hook:
                hook(trainer, None)

    def _check_stop(self, job):
        if job.status == Job.CANCELED:
            raise RemoteTrainingCanceled()
        if job.is_final:
            raise RemoteTrainingError(job.message or f'The training was ended ({job.status}).')

    def _check_time(self, job, now):
        if job.status == Job.STARTING and job.pod_requested_at and \
                now - job.pod_requested_at > timedelta(minutes=settings.REMOTE_TRAINING_START_MINUTES):
            raise RemoteTrainingError(
                f'The GPU pod did not start within {settings.REMOTE_TRAINING_START_MINUTES:g} '
                'minutes (the image could not be pulled, or the GPU never came up).')
        if job.status == Job.RUNNING and job.pod_seen_at and \
                now - job.pod_seen_at > timedelta(minutes=settings.REMOTE_TRAINING_SILENCE_MINUTES):
            raise RemoteTrainingError(
                f'No word from the GPU pod for {settings.REMOTE_TRAINING_SILENCE_MINUTES:g} minutes.')
        if job.deadline and now > job.deadline:
            raise RemoteTrainingError(
                f'The training reached its time limit of {settings.REMOTE_TRAINING_MAX_HOURS:g} hours.')

    def _stopped_pod(self, job):
        """How the pod stopped (exited, error, terminated), or None while it runs."""
        try:
            pod = self.client().get_pod(job.pod_id)
        except RunPodError as e:
            logger.warning('Remote training %s: cannot check pod %s: %s', job.pk, job.pod_id, e)
            return None
        status = (pod or {}).get('status', 'TERMINATED')
        return status.lower() if status in ('EXITED', 'ERROR', 'TERMINATED') else None

    def _pod_failed(self, job, how):
        if job.pod_seen_at is None:
            raise RemoteTrainingError(
                f'The GPU pod stopped ({how}) without ever reaching this server '
                f'({settings.REMOTE_TRAINING_SERVER_URL}): check that the pod can reach it.')
        raise RemoteTrainingError(f'The GPU pod stopped ({how}) before the training ended '
                                  'and before its first epoch.')

    def _keep_best(self, job, checkpoint):
        """The best epoch the pod sent becomes upstream's best checkpoint, as
        at the end of a fit; False when no epoch sent a checkpoint."""
        sign = -1 if checkpoint.mode == 'min' else 1
        best = score = None
        for event in job.events:
            files = [name for name in event.get('files') or [] if name in job.files]
            value = (event.get('metrics') or {}).get(checkpoint.monitor)
            if files and value is not None and (score is None or sign * value > sign * score):
                best, score = files[-1], value
        if best is None:
            return False
        checkpoint.best_model_path = os.path.join(checkpoint.dirpath, best)
        checkpoint.best_model_score = float(score)
        return True

    # ---- the end ---------------------------------------------------------

    def close(self, status, message=''):
        """Terminates the pod and ends the job; safe to call again."""
        if self.closed:
            return
        self.closed = True
        self._restore_sigterm()
        job = Job.objects.filter(pk=self.job_pk).first()
        if job is None:
            return
        now = timezone.now()
        updates = {'token_hash': '', 'worker_seen_at': now}
        if job.pod_id and not job.pod_released_at:
            try:
                self.client().terminate_pod(job.pod_id)
                updates['pod_released_at'] = now
            except RunPodError as e:
                logger.error('Remote training %s: could not terminate pod %s (%s); '
                             'the reaper will retry.', job.pk, job.pod_id, e)
        if not job.is_final:
            updates.update(status=status, message=message[:4000], finished_at=now)
        Job.objects.filter(pk=job.pk).update(**updates)
        shutil.rmtree(job.work_dir, ignore_errors=True)
        logger.info('Remote training %s ended: %s %s', job.pk, status, message)
        # its user's next training, if one waits, takes its turn
        turns.try_send_next(job.user_id)

    # ---- helpers ---------------------------------------------------------

    def client(self):
        if self._client is None:
            self._client = RunPod()
        return self._client

    def _say(self, step):
        """What the training is doing now, for My Tasks; an ended one keeps its reason."""
        Job.objects.filter(pk=self.job_pk).exclude(status__in=Job.FINAL).update(message=step)

    def _job(self):
        return Job.objects.get(pk=self.job_pk)

    def _report(self, text):
        task_id = Job.objects.filter(pk=self.job_pk).values_list('task_id', flat=True).first()
        for report in TaskReport.objects.filter(task_id=task_id) if task_id else ():
            report.append(text)

    def _notify(self, message):
        job = Job.objects.select_related('user').filter(pk=self.job_pk).first()
        if job:
            try:
                job.user.notify(f'Training on the GPU failed: {message}',
                                id='remote-training-error', level='danger')
            except Exception:  # a notification never hides the failure
                logger.exception('Remote training %s: could not notify', self.job_pk)

    def _sleep(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self._check_signal()
            time.sleep(min(1, end - time.monotonic()))

    def _check_signal(self):
        if self.canceled:
            raise RemoteTrainingCanceled()

    def _on_sigterm(self, signum, frame):
        # Celery terminates a canceled task's process with SIGTERM: note it,
        # and end at the next safe point (the pod must be terminated first)
        self.canceled = True

    def _catch_sigterm(self):
        try:
            self._previous_handler = signal.signal(signal.SIGTERM, self._on_sigterm)
        except ValueError:  # not the main thread (tests, thread pools)
            self._previous_handler = None

    def _restore_sigterm(self):
        if self._previous_handler is not None:
            try:
                signal.signal(signal.SIGTERM, self._previous_handler)
            except ValueError:
                pass
            self._previous_handler = None
