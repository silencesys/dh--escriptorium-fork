"""
Stopping a training from its task page or its model (escr_custom/tasks/views.py,
stop_training).

A training that runs keeps its best model, as when it stops improving:
upstream's task then saves it as usual. The request travels in the cache,
which the web server and the workers share. On this server the trainer reads
it after each epoch (hooks.py), so the training ends after its current one.
On RunPod the worker reads it as it waits, and ends the training at once with
the best epoch the pod sent (remote/session.py); its pod is then terminated.
"""
from django.core.cache import cache

TIMEOUT = 7 * 24 * 3600


def _key(task_id):
    return f'escr-training-stop:{task_id}'


def request(task_id):
    cache.set(_key(task_id), True, TIMEOUT)


def requested(task_id):
    return bool(task_id) and bool(cache.get(_key(task_id)))


def callback(task_id):
    """Ends the fit after the epoch in which the stop was asked for."""
    from escr_custom.remote.bundle import finish
    from lightning.pytorch.callbacks import Callback

    class StopWhenAsked(Callback):
        def on_train_epoch_end(self, trainer, pl_module):
            if requested(task_id):
                finish(trainer)

    return StopWhenAsked()
