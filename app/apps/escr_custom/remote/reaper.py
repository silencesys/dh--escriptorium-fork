"""
Cleans up after remote trainings whose worker could not (it was killed or
restarted, or RunPod didn't answer at the time). Run every few minutes by the
remote-training-reaper service (`manage.py remote_training_reaper --loop 120`).

- A training whose worker has not been heard of for a while, or that ran
  past its deadline, fails: its pod is terminated, its token revoked, its
  model no longer marked as training, and its owner told.
- A queued training whose task was canceled before it started is canceled.
- A waiting training whose user's turn has come is sent (remote/turns.py).
- Every pod in the account named like ours (RUNPOD_POD_PREFIX) that no
  running training of this server owns is terminated, once it is a few minutes
  old (a pod is named before its training records it).
- Bundles of ended trainings are deleted.

The pods themselves end with runner.py, and RunPod stops any of them at its
deadline: this is the third line of defence, not the first.
"""
import logging
import os
import shutil
from datetime import datetime, timedelta

from django.conf import settings
from django.utils import timezone

from . import turns
from .models import RemoteTrainingJob as Job
from .runpod import RunPod, RunPodError

logger = logging.getLogger(__name__)

# a worker updates its training every few seconds while it waits
WORKER_SILENCE = timedelta(minutes=10)
# a pod not yet recorded by a training is left alone this long
POD_GRACE = timedelta(minutes=10)
# a queued training never started after this long has failed
QUEUED_MAX = timedelta(days=3)


def parse_time(value):
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (AttributeError, ValueError):
        return None


def end(job, status, message, client, now):
    """Ends a training here: pod, token, model flag, owner."""
    updates = {'status': status, 'message': message, 'finished_at': now, 'token_hash': ''}
    if job.pod_id and not job.pod_released_at and client:
        try:
            client.terminate_pod(job.pod_id)
            updates['pod_released_at'] = now
        except RunPodError as e:
            logger.error('Reaper: could not terminate pod %s: %s', job.pod_id, e)
    Job.objects.filter(pk=job.pk).update(**updates)
    if job.model_id and status == Job.FAILED:
        from core.models import OcrModel
        OcrModel.objects.filter(pk=job.model_id, training=True).update(training=False)
    if status == Job.FAILED:
        try:
            job.user.notify(f'Training on the GPU failed: {message}',
                            id='remote-training-error', level='danger')
        except Exception:
            logger.exception('Reaper: could not notify user %s', job.user_id)
    logger.warning('Reaper: remote training %s %s: %s', job.pk, status, message)
    turns.try_send_next(job.user_id)


def reap(client=None, now=None):
    """One pass; returns what it did, for the log."""
    from reporting.models import TASK_FINAL_STATES, TaskReport

    now = now or timezone.now()
    done = []
    if client is None:
        try:
            client = RunPod()
        except RunPodError as e:
            logger.error('Reaper: %s', e)

    for job in Job.objects.exclude(status__in=Job.FINAL).select_related('user'):
        if job.status == Job.WAITING:
            continue  # its turn comes below
        if job.status == Job.QUEUED:
            report = TaskReport.objects.filter(task_id=job.task_id).first() if job.task_id else None
            if report and report.workflow_state in TASK_FINAL_STATES:
                end(job, Job.CANCELED, 'Canceled before it started.', client, now)
                done.append(f'job {job.pk} canceled (never started)')
            elif now - job.created_at > QUEUED_MAX:
                end(job, Job.FAILED, 'It never started.', client, now)
                done.append(f'job {job.pk} failed (never started)')
            continue
        seen = job.worker_seen_at or job.created_at
        if now - seen > WORKER_SILENCE:
            end(job, Job.FAILED, 'The server stopped following the training '
                                 '(its worker was restarted).', client, now)
            done.append(f'job {job.pk} failed (worker gone)')
        elif job.deadline and now > job.deadline + timedelta(minutes=5):
            end(job, Job.FAILED, f'The training reached its time limit of '
                                 f'{settings.REMOTE_TRAINING_MAX_HOURS:g} hours.', client, now)
            done.append(f'job {job.pk} failed (deadline)')

    # waiting trainings whose turn came while no one sent them
    done += [f'job {pk} sent (its turn)' for pk in turns.send_all()]

    # ended trainings whose pod could not be terminated at the time
    if client:
        for job in Job.objects.filter(status__in=Job.FINAL, pod_released_at=None).exclude(pod_id=''):
            try:
                client.terminate_pod(job.pod_id)
                Job.objects.filter(pk=job.pk).update(pod_released_at=now)
                done.append(f'pod {job.pod_id} of ended job {job.pk} terminated')
            except RunPodError as e:
                logger.error('Reaper: could not terminate pod %s: %s', job.pod_id, e)

    # pods no running training owns
    if client:
        prefix = f'{settings.RUNPOD_POD_PREFIX}-'
        try:
            pods = client.list_pods()
        except RunPodError as e:
            logger.error('Reaper: cannot list pods: %s', e)
            pods = []
        running = set(Job.objects.exclude(status__in=Job.FINAL).exclude(pod_id='')
                      .values_list('pod_id', flat=True))
        for pod in pods:
            if not (pod.get('name') or '').startswith(prefix) or pod.get('id') in running:
                continue
            created = parse_time(pod.get('createdAt'))
            if created and now - created < POD_GRACE:
                continue
            try:
                client.terminate_pod(pod['id'])
                Job.objects.filter(pod_id=pod['id'], pod_released_at=None).update(pod_released_at=now)
                done.append(f'orphan pod {pod["id"]} ({pod.get("name")}) terminated')
            except RunPodError as e:
                logger.error('Reaper: could not terminate pod %s: %s', pod.get('id'), e)

    # bundles of ended trainings
    root = os.path.join(settings.MEDIA_ROOT, 'remote-training')
    if os.path.isdir(root):
        active = {uid.hex for uid in Job.objects.exclude(status__in=Job.FINAL).values_list('uid', flat=True)}
        for name in os.listdir(root):
            if name not in active:
                shutil.rmtree(os.path.join(root, name), ignore_errors=True)

    for line in done:
        logger.info('Reaper: %s', line)
    return done
