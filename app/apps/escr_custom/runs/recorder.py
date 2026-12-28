"""
Records each training's epochs (escr_custom/runs/models.py).

training/hooks.py calls `begin` where upstream makes its KrakenTrainer, which
adds our callback to the trainer's, and `finish` when the task ends. Training
on RunPod goes through the same callbacks: the remote session plays the pod's
epochs to them (remote/session.py `_apply`), with the figures the pod read
(remote/bundle.py `epoch_metrics`).

Recording never stops a training: any error here is logged and dropped.
"""
import json
import logging
import time

from escr_custom.remote.bundle import epoch_metrics, training_accuracy, validation_loss
from lightning.pytorch.callbacks import Callback

from .models import TrainingRun

logger = logging.getLogger(__name__)

# what the trainer is asked for that's worth showing beside the curves
TRAINER_SETTINGS = ('min_epochs', 'max_epochs', 'precision', 'freeze_backbone',
                    'accumulate_grad_batches', 'gradient_clip_val')
# the model's hyperparameters worth showing (kraken keeps its config there)
HPARAMS = ('lrate', 'lr', 'batch_size', 'optimizer', 'schedule', 'weight_decay', 'momentum',
           'augment', 'quit', 'lag', 'warmup', 'freeze_backbone', 'normalization',
           'normalize_whitespace', 'line_height', 'pad')


class Recorder(Callback):
    def __init__(self, run_pk):
        self.run_pk = run_pk
        self.started = None

    def on_fit_start(self, trainer, pl_module):
        hparams = getattr(pl_module, 'hparams', None)
        if not hparams:
            return
        try:
            found = {}
            flat = dict(hparams)
            for value in list(flat.values()):
                # kraken nests its config objects in the hyperparameters
                if hasattr(value, '__dict__') and not isinstance(value, type):
                    flat.update({k: v for k, v in vars(value).items() if k not in flat})
            for key in HPARAMS:
                if key in flat and plain(flat[key]) is not None:
                    found[key] = plain(flat[key])
            # the trainer's limits: a VGSL recognition config has none of its own
            for key in ('min_epochs', 'max_epochs'):
                if getattr(trainer, key, None) is not None:
                    found[key] = plain(getattr(trainer, key))
            if found:
                run = TrainingRun.objects.get(pk=self.run_pk)
                run.settings = {**run.settings, 'hyperparameters': found}
                run.save(update_fields=['settings', 'updated_at'])
        except Exception:
            logger.exception('Training run %s: could not record the settings', self.run_pk)

    def on_train_epoch_start(self, trainer, pl_module):
        self.started = time.monotonic()

    def on_train_epoch_end(self, trainer, pl_module):
        try:
            seconds = time.monotonic() - self.started if self.started else None
            metrics = epoch_metrics(trainer, seconds)
            TrainingRun.add_epoch(self.run_pk, int(trainer.current_epoch), metrics)
        except Exception:
            logger.exception('Training run %s: could not record epoch', self.run_pk)
        self.started = None


def plain(value):
    """A value as JSON keeps it, or None."""
    if isinstance(value, (bool, int, float, str)) or value is None:
        return value if not isinstance(value, str) or len(value) <= 200 else value[:200]
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return str(value)[:200]
    return value


def begin(kwargs, kind, task_id, architecture=None, options=None, remote_job=None, validation=None):
    """A new run for the trainer about to be made with `kwargs`; adds the
    recorder to its callbacks. Only inside a training task."""
    if not task_id:
        return None
    try:
        from reporting.models import TaskReport
        callbacks = list(kwargs.get('callbacks') or [])
        es_model = next((cb.es_model for cb in callbacks if getattr(cb, 'es_model', None) is not None), None)
        report = TaskReport.objects.filter(task_id=task_id).only('user_id').first()
        settings = {key: plain(kwargs[key]) for key in TRAINER_SETTINGS if key in kwargs}
        if options:
            settings['options'] = {key: plain(value) for key, value in {
                **(options.get('config') or {}), **(options.get('data') or {}),
                **(options.get('extra') or {}),
            }.items()}
            if options.get('batch_size'):
                settings['options']['batch_size'] = options['batch_size']
        if validation:
            settings['validation'] = validation
        max_epochs = kwargs.get('max_epochs')
        run = TrainingRun.objects.create(
            user_id=report.user_id if report else getattr(es_model, 'owner_id', None),
            model=es_model,
            model_name=getattr(es_model, 'name', '') or '',
            task_id=task_id,
            part=TrainingRun.objects.filter(task_id=task_id).count() + 1,
            kind=kind or '',
            architecture=architecture or getattr(es_model, 'architecture', None) or '',
            remote_job_id=remote_job,
            max_epochs=max_epochs if isinstance(max_epochs, int) and max_epochs > 0 else None,
            settings=settings,
        )
        # a training on the pod measures them there (remote/runner.py)
        measure = [validation_loss(), training_accuracy()] if kind == 'recognition' and not remote_job else []
        kwargs['callbacks'] = [*callbacks, *measure, Recorder(run.pk)]
        return run.pk
    except Exception:
        logger.exception('Could not record the training of task %s', task_id)
        return None


def finish(task_id, state, retval=None, canceled=False):
    """Ends the task's runs still open, as the task ended."""
    if not task_id:
        return
    try:
        if canceled or state == 'REVOKED':
            status, message = TrainingRun.CANCELED, ''
        elif state == 'SUCCESS':
            status, message = TrainingRun.DONE, ''
        else:
            status, message = TrainingRun.FAILED, str(retval or '')
        for run in TrainingRun.objects.filter(task_id=task_id).exclude(status__in=TrainingRun.FINAL):
            run.end(status, message)
    except Exception:
        logger.exception('Could not end the training runs of task %s', task_id)
