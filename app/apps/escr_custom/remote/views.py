"""
The API a training's pod talks to (runner.py), under
/api/custom/remote-training/runner/<job uid>/.

Only the training's own token opens it (`Authorization: Bearer ...`, given to
its pod alone). The token works while the training runs and is revoked when it
ends; no session, cookie or user is involved. Whatever the pod sends is
checked: names of its own checkpoints only, written into the folder the
server chose, in chunks of bounded size, verified by size and SHA-256 before
they count; metrics as plain numbers.
"""
import hashlib
import json
import math
import os
import re

from django.conf import settings
from django.db import transaction
from django.http import FileResponse, HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from escr_custom.training import stopping

from .models import RemoteTrainingJob as Job

CHUNK_MAX = 64 * 1024 * 1024
BUNDLE_CHUNK = 32 * 1024 * 1024
FILE_MAX = 8 * 1024 * 1024 * 1024
JSON_MAX = 256 * 1024
CHECKPOINT_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.=-]{0,150}\.ckpt$')


def error(message, status=400, **extra):
    return JsonResponse({'error': message, **extra}, status=status)


@method_decorator(csrf_exempt, name='dispatch')
class RunnerView(View):
    """The job's token, then the view; `run` views only for the current run."""
    http_method_names = ['get', 'post', 'put']
    run_view = True

    def dispatch(self, request, uid, run=None, **kwargs):
        header = request.META.get('HTTP_AUTHORIZATION', '')
        token = header[7:] if header.startswith('Bearer ') else ''
        job = Job.objects.filter(uid=uid).first()
        if job is None:
            return error('Unknown training.', 404)
        if not token or not job.token_matches(token):
            return error('Not allowed.', 403)
        Job.objects.filter(pk=job.pk).update(pod_seen_at=timezone.now())
        self.job = job
        if self.run_view:
            if job.is_final:
                return JsonResponse({'stop': True}, status=410)
            if run != job.run or job.run_state not in (Job.RUN_RUNNING, Job.RUN_DONE, Job.RUN_FAILED):
                return error('Not the current run.', 409, stop=False)
            self.run = run
        return super().dispatch(request, **kwargs)

    def body(self):
        if len(request_body := self.request.body) > JSON_MAX:
            raise ValueError('Too large.')
        data = json.loads(request_body or b'{}')
        if not isinstance(data, dict):
            raise ValueError('Expected an object.')
        return data

    def checkpoint_dir(self):
        root = os.path.realpath(settings.MEDIA_ROOT)
        path = os.path.realpath(os.path.join(root, self.job.run_dir))
        if not self.job.run_dir or not path.startswith(root + os.sep):
            raise ValueError('No checkpoint folder.')
        return path


class RunView(RunnerView):
    """The work to do next: a run, wait, or stop."""
    run_view = False

    def get(self, request):
        with transaction.atomic():
            job = Job.objects.select_for_update().get(pk=self.job.pk)
            if job.is_final:
                return JsonResponse({'stop': True})
            if job.run_state == Job.RUN_PENDING:
                now = timezone.now()
                job.run_state = Job.RUN_RUNNING
                job.status = Job.RUNNING
                job.started_at = job.started_at or now
                job.message = Job.LOADING
                job.save(update_fields=['run_state', 'status', 'started_at', 'message'])
                return JsonResponse({'run': job.run, 'size': job.bundle.get('size'),
                                     'sha256': job.bundle.get('sha256')})
        return JsonResponse({'wait': True})


class BundleView(RunnerView):
    """A chunk of the bundle, from `offset`; all of it without (older pods)."""

    def get(self, request):
        name = self.job.bundle.get('name')
        path = os.path.join(self.job.work_dir, name) if name else None
        if not path or not os.path.isfile(path):
            return error('No bundle.', 404)
        if 'offset' not in request.GET:
            return FileResponse(open(path, 'rb'), content_type='application/x-tar')
        if not request.GET['offset'].isdecimal():
            return error('Bad offset.')
        with open(path, 'rb') as f:
            f.seek(int(request.GET['offset']))
            return HttpResponse(f.read(BUNDLE_CHUNK), content_type='application/x-tar')


class HeartbeatView(RunnerView):
    def post(self, request):
        return JsonResponse({'stop': False})


class FileView(RunnerView):
    """A chunk of a checkpoint, appended at `offset`."""

    def put(self, request, name):
        if not CHECKPOINT_NAME.match(name):
            return error('Not a checkpoint name.')
        if name in self.job.files:
            return error('Already complete.', 409, size=None)
        try:
            folder = self.checkpoint_dir()
            offset = int(request.GET.get('offset', ''))
            length = int(request.META.get('CONTENT_LENGTH') or 0)
        except ValueError as e:
            return error(str(e))
        if length > CHUNK_MAX:
            return error('Chunk too large.', 413)
        os.makedirs(folder, exist_ok=True)
        part = os.path.join(folder, name + '.part')
        size = os.path.getsize(part) if os.path.exists(part) else 0
        if offset < size and offset + length <= size:
            return JsonResponse({'size': size})  # a chunk sent again
        if offset != size:
            return error('Wrong offset.', 409, size=size)
        if size + length > FILE_MAX:
            return error('File too large.', 413)
        written = 0
        with open(part, 'ab') as f:
            while written < length:
                block = request.read(min(1 << 20, length - written))
                if not block:
                    break
                f.write(block)
                written += len(block)
        return JsonResponse({'size': size + written})


class FileCompleteView(RunnerView):
    def post(self, request, name):
        if not CHECKPOINT_NAME.match(name):
            return error('Not a checkpoint name.')
        try:
            data = self.body()
            folder = self.checkpoint_dir()
        except ValueError as e:
            return error(str(e))
        part = os.path.join(folder, name + '.part')
        if name in self.job.files:
            return JsonResponse({'ok': True})
        if not os.path.isfile(part):
            return error('Nothing uploaded.', 404)
        if os.path.getsize(part) != data.get('size'):
            return error('Size differs.', 409, size=os.path.getsize(part))
        digest = hashlib.sha256()
        with open(part, 'rb') as f:
            for block in iter(lambda: f.read(1 << 20), b''):
                digest.update(block)
        if digest.hexdigest() != data.get('sha256'):
            os.remove(part)
            return error('Checksum differs: send it again.', 409, size=0)
        os.replace(part, os.path.join(folder, name))
        with transaction.atomic():
            job = Job.objects.select_for_update().get(pk=self.job.pk)
            if name not in job.files:
                job.files = [*job.files, name]
                job.save(update_fields=['files'])
        return JsonResponse({'ok': True})


def clean_metrics(metrics):
    if not isinstance(metrics, dict) or len(metrics) > 64:
        raise ValueError('Bad metrics.')
    cleaned = {}
    for key, value in metrics.items():
        if not isinstance(key, str) or len(key) > 64 or isinstance(value, bool) \
                or not isinstance(value, (int, float)):
            raise ValueError('Bad metrics.')
        if math.isfinite(value):
            cleaned[key] = float(value)
    return cleaned


class EpochView(RunnerView):
    def post(self, request):
        try:
            data = self.body()
            epoch = data.get('epoch')
            if not isinstance(epoch, int) or isinstance(epoch, bool) or epoch < 0:
                raise ValueError('Bad epoch.')
            metrics = clean_metrics(data.get('metrics') or {})
            files = data.get('files') or []
            if not isinstance(files, list) or any(f not in self.job.files for f in files):
                raise ValueError('Unknown files.')
        except ValueError as e:
            return error(str(e))
        with transaction.atomic():
            job = Job.objects.select_for_update().get(pk=self.job.pk)
            if not any(event['epoch'] == epoch for event in job.events):
                job.events = [*job.events, {'epoch': epoch, 'metrics': metrics, 'files': files}]
                job.save(update_fields=['events'])
        # its user asked it to stop: the pod ends the fit, keeping the best
        return JsonResponse({'stop': False, 'finish': stopping.requested(self.job.task_id)})


class DoneView(RunnerView):
    def post(self, request):
        try:
            data = self.body()
            best, score = data.get('best'), data.get('score')
            if best is not None and best not in self.job.files:
                raise ValueError('Unknown best checkpoint.')
            if score is not None and (isinstance(score, bool) or not isinstance(score, (int, float))
                                      or not math.isfinite(score)):
                raise ValueError('Bad score.')
        except ValueError as e:
            return error(str(e))
        with transaction.atomic():
            job = Job.objects.select_for_update().get(pk=self.job.pk)
            if job.run_state == Job.RUN_RUNNING:
                job.run_state = Job.RUN_DONE
                job.result = {'best': best, 'score': score}
                job.save(update_fields=['run_state', 'result'])
        return JsonResponse({'ok': True})


class FailView(RunnerView):
    def post(self, request):
        try:
            data = self.body()
        except ValueError:
            data = {}
        message = str(data.get('error') or 'No reason given.')[:4000]
        with transaction.atomic():
            job = Job.objects.select_for_update().get(pk=self.job.pk)
            if job.run_state == Job.RUN_RUNNING:
                job.run_state = Job.RUN_FAILED
                job.result = {'error': message, 'no_gpu': data.get('no_gpu') is True}
                job.save(update_fields=['run_state', 'result'])
        return JsonResponse({'ok': True})
