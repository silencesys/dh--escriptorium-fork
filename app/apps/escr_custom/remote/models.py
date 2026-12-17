import hashlib
import hmac
import os
import secrets
import uuid

from django.conf import settings
from django.db import models


class RemoteTrainingJob(models.Model):
    """
    One training sent to RunPod: upstream's task, waiting in our
    remote-training worker, and the pod that runs its `fit`.

    A task may fit more than once (a segmentation model made of several parts
    trains each in turn): each is a run, numbered from 1, on the same pod.

    The worker and the web process both write here: the worker only with
    queryset updates of its own fields, the runner API under a row lock, so
    neither overwrites the other.
    """
    QUEUED = 'queued'      # sent to the worker, not started yet
    STARTING = 'starting'  # pod requested, not claimed its work yet
    RUNNING = 'running'    # the pod is training
    DONE = 'done'
    FAILED = 'failed'
    CANCELED = 'canceled'
    STATUSES = [(s, s) for s in (QUEUED, STARTING, RUNNING, DONE, FAILED, CANCELED)]
    FINAL = (DONE, FAILED, CANCELED)

    # a run: the server prepared it, the pod works on it, how it ended
    RUN_PENDING = 'pending'
    RUN_RUNNING = 'running'
    RUN_DONE = 'done'
    RUN_FAILED = 'failed'

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name='remote_trainings')
    model = models.ForeignKey('core.OcrModel', null=True, blank=True, on_delete=models.SET_NULL,
                              related_name='remote_trainings')
    task_id = models.CharField(max_length=64, blank=True, db_index=True)
    status = models.CharField(max_length=16, choices=STATUSES, default=QUEUED, db_index=True)
    message = models.TextField(blank=True)

    # sha256 of the pod's token; emptied when the training ends, which
    # revokes the token
    token_hash = models.CharField(max_length=64, blank=True)
    pod_id = models.CharField(max_length=64, blank=True, db_index=True)
    pod_cost_per_hour = models.FloatField(null=True, blank=True)
    # the GPU RunPod gave the pod, and in which cloud
    gpu = models.CharField(max_length=100, blank=True)
    pod_released_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    pod_requested_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    deadline = models.DateTimeField(null=True, blank=True)
    pod_seen_at = models.DateTimeField(null=True, blank=True)
    worker_seen_at = models.DateTimeField(null=True, blank=True)

    run = models.PositiveIntegerField(default=0)
    run_state = models.CharField(max_length=16, blank=True)
    # where this run's checkpoints go, relative to MEDIA_ROOT
    run_dir = models.CharField(max_length=512, blank=True)
    # this run's bundle: {name, size, sha256}
    bundle = models.JSONField(default=dict, blank=True)
    # this run's epochs as the pod reported them: [{epoch, metrics, files}]
    events = models.JSONField(default=list, blank=True)
    # how this run ended: {best, score} or {error}
    result = models.JSONField(default=dict, blank=True)
    # checkpoints the pod uploaded completely in this run
    files = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ('-created_at',)

    def __str__(self):
        return f'Remote training {self.pk} ({self.status})'

    @property
    def is_final(self):
        return self.status in self.FINAL

    @property
    def work_dir(self):
        """Where this training's bundles are written (served to its pod only)."""
        return os.path.join(settings.MEDIA_ROOT, 'remote-training', self.uid.hex)

    def new_token(self):
        """A token for the pod; only its hash is kept."""
        token = secrets.token_urlsafe(32)
        self.token_hash = hash_token(token)
        return token

    def token_matches(self, token):
        return bool(self.token_hash) and hmac.compare_digest(self.token_hash, hash_token(token))


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()
