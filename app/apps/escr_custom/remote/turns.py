"""
Trainings on RunPod take turns between users. A user has at most
REMOTE_TRAINING_PER_USER of them sent to the remote-training queue at once;
the others wait here (WAITING, their task in `held`) and are sent one by one
as the user's sent ones end, each joining the queue behind the trainings that
other users sent meanwhile. So one user's many trainings never hold back
another's.

The training view, the worker (when a training ends) and the reaper (after it
ends one, and on every pass, in case a send was missed) all call `send_next`.
"""
import logging

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import RemoteTrainingJob as Job

logger = logging.getLogger(__name__)

QUEUE = settings.REMOTE_TRAINING_QUEUE


def hold(job, task_name, kwargs):
    """Keeps the job's task here until `send_next` sends it."""
    Job.objects.filter(pk=job.pk).update(status=Job.WAITING, held={'task': task_name, 'kwargs': kwargs})


def send_next(user_id):
    """Sends the user's oldest waiting trainings while they have fewer than
    REMOTE_TRAINING_PER_USER sent; returns the pks sent."""
    from core import tasks

    sent = []
    with transaction.atomic():
        # the user's unended trainings, locked: whoever calls at the same
        # time waits, then sees what was sent here
        jobs = list(Job.objects.select_for_update().filter(user_id=user_id)
                    .exclude(status__in=Job.FINAL).order_by('created_at', 'pk'))
        free = settings.REMOTE_TRAINING_PER_USER - sum(job.status in Job.SENT for job in jobs)
        for job in [job for job in jobs if job.status == Job.WAITING][:max(free, 0)]:
            task = getattr(tasks, job.held['task'])
            # on failure the whole send is undone: the training waits for the next try
            result = task.apply_async(kwargs=job.held['kwargs'], queue=QUEUE)
            Job.objects.filter(pk=job.pk).update(status=Job.QUEUED, task_id=result.id, held={})
            sent.append(job.pk)
    if sent:
        logger.info('Remote trainings %s of user %s sent to the queue', sent, user_id)
    return sent


def try_send_next(user_id):
    """`send_next` where a failure must not stop the caller (it is logged; the
    reaper tries again)."""
    try:
        return send_next(user_id)
    except Exception:
        logger.exception('Could not send the next remote training of user %s', user_id)
        return []


def cancel_waiting(job_pk, user):
    """Cancels a waiting training of the user's; False if it is not waiting
    (any more)."""
    return bool(Job.objects.filter(pk=job_pk, user=user, status=Job.WAITING).update(
        status=Job.CANCELED, message='Canceled before it was sent.', held={},
        finished_at=timezone.now()))


def send_all():
    """`send_next` for every user with a waiting training (the reaper's pass)."""
    users = Job.objects.filter(status=Job.WAITING).order_by().values_list('user_id', flat=True).distinct()
    return [pk for user_id in users for pk in try_send_next(user_id)]
