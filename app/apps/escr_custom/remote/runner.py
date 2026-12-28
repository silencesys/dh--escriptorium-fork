"""
Runs on a RunPod pod, as its only process: trains what this deployment's
server sends and sends back the checkpoints.

The pod runs this deployment's own image, so kraken, PyTorch and the training
code are the very versions the server has. It knows nothing but its
environment (ESCR_SERVER, ESCR_JOB, ESCR_JOB_TOKEN, ESCR_DEADLINE, ...) and
talks only to the server's runner API (escr_custom/remote/views.py):

1. asks for work: a run, wait, or stop;
2. downloads the run's bundle (bundle.py), checks it, trains it on the GPU
   as upstream's task would here, uploading each epoch's checkpoint and
   metrics as the epoch ends;
3. reports the best checkpoint, and asks again.

When this process exits, for any reason, RunPod terminates the pod (its
restart policy). It exits when the server says stop, when no work comes for a
while, at the deadline, when the server can't be reached for long, or on any
error it cannot report. Nothing here holds a RunPod key.
"""
import hashlib
import logging
import os
import pickle
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import traceback
from pathlib import Path
from urllib.parse import quote

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bundle  # noqa: E402  (next to this file, imports nothing of Django)

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('escr-runner')

SERVER = os.environ.get('ESCR_SERVER', '').rstrip('/')
JOB = os.environ.get('ESCR_JOB', '')
TOKEN = os.environ.get('ESCR_JOB_TOKEN', '')
DEADLINE = float(os.environ.get('ESCR_DEADLINE') or time.time() + 12 * 3600)
IDLE_SECONDS = float(os.environ.get('ESCR_IDLE_SECONDS') or 600)
LOAD_THREADS = int(os.environ.get('ESCR_LOAD_THREADS') or 4)
WORK = Path(os.environ.get('ESCR_WORK_DIR') or '/tmp/escr-training')
CHUNK = 32 * 1024 * 1024
HEARTBEAT_SECONDS = 60
# how long the server may be unreachable before the pod gives up
UNREACHABLE_SECONDS = 15 * 60


class Stop(Exception):
    """The server ended the training, or no longer knows it."""


class NoGpu(RuntimeError):
    """This pod's GPU cannot be used: the server tries another pod."""


class Api:
    def __init__(self):
        self.base = f'{SERVER}/api/custom/remote-training/runner/{JOB}/'
        self.session = requests.Session()
        self.session.headers['Authorization'] = f'Bearer {TOKEN}'

    def call(self, method, path, expect=(200,), **kwargs):
        """A request, retried while the server is unreachable or busy."""
        give_up = time.monotonic() + UNREACHABLE_SECONDS
        wait = 2
        while True:
            try:
                response = self.session.request(method, self.base + path, timeout=(30, 300), **kwargs)
            except requests.RequestException as e:
                problem = type(e).__name__
            else:
                if response.status_code in (403, 404, 410):
                    raise Stop(f'{method} {path}: HTTP {response.status_code}')
                if response.status_code in expect:
                    return response
                if response.status_code < 500 and response.status_code != 429:
                    return response  # the caller reads the error
                problem = f'HTTP {response.status_code}'
            if time.monotonic() > give_up or time.time() > DEADLINE:
                raise Stop(f'{method} {path}: server unreachable ({problem})')
            log.warning('%s %s: %s, retrying in %ss', method, path, problem, wait)
            time.sleep(wait)
            wait = min(wait * 2, 60)

    def json(self, method, path, payload=None):
        response = self.call(method, path, json=payload)
        data = response.json() if response.content else {}
        if response.status_code >= 400:
            raise RuntimeError(f'{method} {path}: {data.get("error") or response.status_code}')
        return data


def stop_if_told(data):
    if data.get('stop'):
        log.info('The server ended the training.')
        os._exit(0)


def heartbeat(api, run, done):
    while not done.wait(HEARTBEAT_SECONDS):
        if time.time() > DEADLINE:
            log.error('Deadline reached.')
            os._exit(2)
        try:
            stop_if_told(api.json('POST', f'run/{run}/heartbeat/'))
        except Stop as e:
            log.error('Stopping: %s', e)
            os._exit(0)
        except Exception as e:
            log.warning('Heartbeat: %s', e)


def download(api, run, target, size, sha256):
    """The bundle, in chunks, so a broken connection costs one chunk (`call`
    asks for it again) and not the training."""
    digest = hashlib.sha256()
    with open(target, 'wb') as f:
        while f.tell() < size:
            response = api.call('GET', f'run/{run}/bundle/', params={'offset': f.tell()})
            if response.status_code != 200:
                raise RuntimeError(f'Bundle: HTTP {response.status_code}')
            if not response.content:
                break
            f.write(response.content)
            digest.update(response.content)
    if target.stat().st_size != size or digest.hexdigest() != sha256:
        raise RuntimeError('The bundle arrived damaged.')


def upload(api, run, path):
    """A checkpoint, in chunks; the server checks it whole at the end."""
    name = path.name
    url = f'run/{run}/files/{quote(name)}/'
    size = path.stat().st_size
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            digest.update(block)
    for _attempt in range(3):
        offset = 0
        with open(path, 'rb') as f:
            while True:
                f.seek(offset)
                chunk = f.read(CHUNK)
                response = api.call('PUT', url, params={'offset': offset}, data=chunk)
                data = response.json()
                if response.status_code == 409:
                    if data.get('size') is None:
                        return name  # already complete
                    offset = data['size']
                    continue
                if response.status_code != 200:
                    raise RuntimeError(f'Upload of {name}: {data.get("error")}')
                offset = data['size']
                if offset >= size:
                    break
        response = api.call('POST', url + 'complete/', json={'size': size, 'sha256': digest.hexdigest()})
        if response.status_code == 200:
            return name
        log.warning('Upload of %s rejected (%s), sending again', name, response.json().get('error'))
    raise RuntimeError(f'Could not upload {name}.')


def make_reporter(api, run, folder):
    from lightning.pytorch.callbacks import Callback

    class Reporter(Callback):
        """Each epoch's new checkpoints and metrics, to the server."""

        def __init__(self):
            self.sent = set()
            self.started = None

        def on_train_epoch_start(self, trainer, pl_module):
            self.started = time.monotonic()

        def on_train_epoch_end(self, trainer, pl_module):
            files = []
            for path in sorted(folder.glob('*.ckpt')):
                if path.name not in self.sent:
                    files.append(upload(api, run, path))
                    self.sent.add(path.name)
            seconds = time.monotonic() - self.started if self.started else None
            metrics = bundle.epoch_metrics(trainer, seconds)
            log.info('Epoch %s: %s', trainer.current_epoch, metrics)
            answer = api.json('POST', f'run/{run}/epoch/', {
                'epoch': int(trainer.current_epoch), 'metrics': metrics, 'files': files})
            stop_if_told(answer)
            if answer.get('finish'):
                log.info('Its user stopped the training: it ends after this epoch.')
                bundle.finish(trainer)

    return Reporter()


# how often an epoch says how fast it goes
PACE_SECONDS = 60


def make_pace():
    from lightning.pytorch.callbacks import Callback

    class Pace(Callback):
        """Every minute of an epoch, its speed and the share of the time spent
        waiting for the next batch: high, the data loading holds the GPU back
        (more CPUs, ESCR_LOAD_THREADS); low, the GPU itself is the limit."""

        def on_train_epoch_start(self, trainer, pl_module):
            self.waiting = self.computing = 0.0
            self.batches = 0
            self.mark = self.logged = time.monotonic()

        def on_train_batch_start(self, trainer, pl_module, batch, batch_idx):
            now = time.monotonic()
            self.waiting += now - self.mark
            self.mark = now

        def on_train_batch_end(self, trainer, pl_module, outputs, batch, batch_idx):
            now = time.monotonic()
            self.computing += now - self.mark
            self.mark = now
            self.batches += 1
            if now - self.logged >= PACE_SECONDS:
                self.logged = now
                spent = self.waiting + self.computing
                log.info('Epoch %s: batch %s of %s, %.2f batches/s, %d%% of the time waiting for data',
                         trainer.current_epoch, batch_idx + 1, trainer.num_training_batches,
                         self.batches / spent, round(100 * self.waiting / spent))

    return Pace()


def cpus():
    """The CPUs this pod may use: its container's quota, else those it sees."""
    try:
        quota, period = Path('/sys/fs/cgroup/cpu.max').read_text().split()
        if quota != 'max':
            return int(quota) / int(period)
    except (OSError, ValueError):
        pass
    return float(len(os.sched_getaffinity(0)))


def check_gpu():
    """Raises NoGpu, with PyTorch's own reason and the host's driver."""
    import torch
    if torch.cuda.is_available():
        return
    try:
        torch.cuda.init()  # is_available only says no; this says why
        reason = 'no reason given'
    except Exception as e:
        reason = str(e)
    try:
        smi = subprocess.run(['nvidia-smi', '--query-gpu=name,driver_version', '--format=csv,noheader'],
                             capture_output=True, text=True, timeout=30)
        host = (smi.stdout + smi.stderr).strip()
    except (OSError, subprocess.SubprocessError) as e:
        host = f'nvidia-smi: {type(e).__name__}'
    raise NoGpu(f'No usable GPU on the pod: {reason} (GPU and driver: {host or "none"}; '
                f'PyTorch {torch.__version__} for CUDA {torch.version.cuda})')


def train(api, run, size, sha256):
    check_gpu()
    import torch
    from kraken.train import KrakenTrainer
    from lightning.pytorch.callbacks import ModelCheckpoint

    folder = WORK / f'run-{run}'
    shutil.rmtree(folder, ignore_errors=True)
    data_dir, checkpoints = folder / 'data', folder / 'checkpoints'
    data_dir.mkdir(parents=True)
    tar_path = folder / 'bundle.tar'
    log.info('Run %s: downloading %.1f MB', run, size / 1e6)
    download(api, run, tar_path, size, sha256)
    with tarfile.open(tar_path) as tar:
        tar.extractall(data_dir, filter='data')
    tar_path.unlink()

    # the spec's pickle unpacks only with the server's very versions
    versions = data_dir / bundle.VERSIONS_NAME
    if versions.exists():
        mismatch = bundle.version_mismatch(versions.read_text())
        if mismatch:
            raise RuntimeError(f'This pod image does not match the server ({mismatch}): '
                               'RUNPOD_IMAGE must be the pod image built with the '
                               "server's (its :pod-<tag>).")
    # the server's own bundle, fetched with this training's token over HTTPS
    spec = pickle.loads((data_dir / bundle.SPEC_NAME).read_bytes())
    if spec.get('version') != 1:
        raise RuntimeError(f'Unknown bundle version {spec.get("version")}.')
    data_config = bundle.unpack(spec['data']['config'], data_dir)
    if hasattr(data_config, 'num_workers'):
        data_config.num_workers = LOAD_THREADS
    module_spec = spec['module']
    if module_spec['load']:
        module = module_spec['cls'].load_from_weights(
            bundle.local_path(data_dir, module_spec['load']), module_spec['config'])
    else:
        module = module_spec['cls'](module_spec['config'])
    data_module = spec['data']['cls'](data_config)

    checkpoint = ModelCheckpoint(dirpath=str(checkpoints), **spec['checkpoint'])
    callbacks = [checkpoint, bundle.plateau_rule(), bundle.validation_loss(), bundle.training_accuracy(),
                 make_reporter(api, run, checkpoints), make_pace()]
    trainer = KrakenTrainer(accelerator='gpu', devices=[0],
                            **bundle.use_freeze_backbone({**spec['trainer'], 'callbacks': callbacks}))
    log.info('Run %s: training %s on %s, %g CPUs, %s data loading workers', run, type(module).__name__,
             torch.cuda.get_device_name(0), cpus(), getattr(data_config, 'num_workers', None))
    trainer.fit(module, data_module)

    best = Path(checkpoint.best_model_path).name if checkpoint.best_model_path else None
    score = checkpoint.best_model_score
    if best and not (checkpoints / best).exists():
        best = None
    if best:
        upload(api, run, checkpoints / best)  # sent already at its epoch; checked again
    api.json('POST', f'run/{run}/done/', {'best': best, 'score': float(score) if score is not None else None})
    log.info('Run %s done: best %s (%s)', run, best, score)
    shutil.rmtree(folder, ignore_errors=True)


def main():
    if not (SERVER and JOB and TOKEN):
        log.error('ESCR_SERVER, ESCR_JOB and ESCR_JOB_TOKEN are required.')
        return 1
    api = Api()
    idle_since = time.monotonic()
    while time.time() < DEADLINE:
        try:
            work = api.json('GET', 'run/')
        except Stop as e:
            log.info('Stopping: %s', e)
            return 0
        stop_if_told(work)
        if work.get('run'):
            run = work['run']
            done = threading.Event()
            threading.Thread(target=heartbeat, args=(api, run, done), daemon=True).start()
            try:
                train(api, run, work['size'], work['sha256'])
            except Stop as e:
                log.info('Stopping: %s', e)
                return 0
            except NoGpu as e:
                log.error('%s', e)
                api.json('POST', f'run/{run}/fail/', {'error': str(e)[-3000:], 'no_gpu': True})
                return 1
            except Exception:
                trace = traceback.format_exc()
                log.error('Run %s failed:\n%s', run, trace)
                try:
                    api.json('POST', f'run/{run}/fail/', {'error': trace[-3000:]})
                except Exception as e:
                    log.error('Could not report the failure: %s', e)
            finally:
                done.set()
            idle_since = time.monotonic()
            continue
        if time.monotonic() - idle_since > IDLE_SECONDS:
            log.info('No more work.')
            return 0
        time.sleep(5)
    log.error('Deadline reached.')
    return 2


if __name__ == '__main__':
    sys.exit(main())
