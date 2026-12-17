"""
Applies a training's options inside upstream's training tasks, without
changing them.

Our API queues upstream's own task with one more keyword argument,
`training_options`, which the task accepts and ignores (it takes **kwargs).
In the worker, a Celery signal picks the options up before the task runs and
drops them after. While they are set, the names upstream's training code looks
up in core.tasks at run time are wrapped:

- recognition_training_classes / segmentation_training_classes: the config
  classes they return are replaced by factories that add our settings, and a
  recognition model trained from scratch can get another architecture;
- recognition_batch_size: the training's own batch size, if chosen; else it
  follows that architecture, and leaves PP-OCR its own batch size (see
  OWN_BATCH_SIZE), with or without options;
- KrakenTrainer: gets the epoch limits and the backbone freezing, and (for
  every training, with options or not) our recorder of each epoch's figures
  (escr_custom/runs).

Apart from that batch size, the wrapped names behave exactly like the
originals when no options are set.

A training sent to RunPod carries `remote_training` too ({'job': pk}): for
it, the training classes also hand back stand-ins for kraken's data module and
training module, and KrakenTrainer one for kraken's trainer, so that the fit
runs on a pod (see escr_custom/remote/session.py).
If upstream renames any of them, nothing is wrapped, an error is logged and
our API refuses options (see `available()`), so training keeps working the
upstream way.
"""
import logging

from celery.signals import task_postrun, task_prerun
from django.conf import settings

from .options import RECOGNITION, SEGMENTATION, split

logger = logging.getLogger(__name__)

OPTIONS_KWARG = 'training_options'
REMOTE_KWARG = 'remote_training'
TRAINING_TASKS = {
    'core.tasks.train': RECOGNITION,
    'core.tasks.train_from_collection': RECOGNITION,
    'core.tasks.segtrain': SEGMENTATION,
    'core.tasks.segtrain_from_collection': SEGMENTATION,
}
SEAMS = (
    'recognition_training_classes',
    'segmentation_training_classes',
    'recognition_batch_size',
    'KrakenTrainer',
)

# Architectures whose kraken defaults are tuned to a batch size of their own:
# PP-OCR trains in batches of 64, with BatchNorm layers and a warmup and
# learning rate made for them; in batches of one (variables.env_example's
# KRAKEN_TRAINING_BATCH_SIZE, which is sized for VGSL) it learns far worse. The
# general setting doesn't apply to them, only their own one does; unset, they
# keep kraken's default.
OWN_BATCH_SIZE = {
    'PPOCRv6Model': 'KRAKEN_TRAINING_BATCH_SIZE_PPOCR',
}

# the running training's options and remote session (a worker process runs
# one task at a time)
_current = {'options': None, 'architecture': None, 'remote': None, 'task_id': None, 'kind': None}
_installed = {'ok': False}


def available():
    """True when the hooks are in place, so options will take effect."""
    return _installed['ok']


def current():
    return _current['options']


def remote_session():
    return _current['remote']


# ---- the wrapped names ---------------------------------------------------

def _with(config_class, settings):
    """A stand-in for a kraken config class that adds our settings."""
    if not settings:
        return config_class

    def make(*args, **kwargs):
        kwargs.update(settings)
        return config_class(*args, **kwargs)
    # still an instance of kraken's own class, so checkpoints pickle as usual
    make.__wrapped__ = config_class
    return make


def _for_config(config_class, named, extra):
    """Our settings for one config class: the named ones, and the extra ones
    the class actually has."""
    if not (named or extra):
        return config_class
    known = vars(config_class())
    return _with(config_class, {**named, **{k: v for k, v in extra.items() if k in known}})


def _wrap_classes(original, job):
    def training_classes(architecture):
        options = current()
        if options and options['job'] != job:
            options = None
        remote = remote_session()
        if remote and remote.kind != job:
            remote = None
        if not options and not remote:
            return original(architecture)
        if options and architecture is None and options['architecture']:
            architecture = options['architecture']
        _current['architecture'] = architecture
        train_config_class, data_config_class, *rest = original(architecture)
        if options:
            train_config_class = _for_config(train_config_class, options['config'], options['extra'])
            data_config_class = _for_config(data_config_class, options['data'], options['extra'])
        if remote:
            # (data module class, training module class), as upstream unpacks them
            if len(rest) != 2:
                raise RuntimeError('Upstream changed its training classes: update '
                                   'escr_custom/remote before training remotely.')
            rest = list(remote.stand_ins(*rest))
        return (train_config_class, data_config_class, *rest)
    training_classes.__wrapped__ = original
    return training_classes


def _wrap_batch_size(original):
    def batch_size(architecture):
        options = current()
        if options and options.get('batch_size'):
            return options['batch_size']
        if options and architecture is None and options['architecture']:
            architecture = options['architecture']
        own = OWN_BATCH_SIZE.get(architecture)
        if own and not getattr(settings, own, None):
            # None: upstream's task then takes the architecture's kraken default
            logger.info('%s trains with its own default batch size (%s is not set)',
                        architecture, own)
            return None
        return original(architecture)
    batch_size.__wrapped__ = original
    return batch_size


def _wrap_trainer(original):
    def trainer(*args, **kwargs):
        options = current()
        if options:
            settings = dict(options['trainer'])
            # kraken freezes all but the last layer of `net`, which only VGSL
            # recognition models have
            if 'freeze_backbone' in settings and _current['architecture'] not in (None, 'TorchVGSLModel'):
                logger.info('Not freezing the backbone: %s has none to freeze', _current['architecture'])
                settings.pop('freeze_backbone')
            kwargs.update(settings)
            logger.info('Training with options %s', {k: v for k, v in options.items() if v})
        remote = remote_session()
        from escr_custom.runs import recorder
        recorder.begin(kwargs, _current['kind'], _current['task_id'], _current['architecture'],
                       options, remote.job_pk if remote else None)
        if remote:
            if args:
                raise RuntimeError('Upstream passes the trainer positional arguments: update '
                                   'escr_custom/remote before training remotely.')
            return remote.trainer(**kwargs)
        return original(*args, **kwargs)
    trainer.__wrapped__ = original
    return trainer


# ---- the task's options --------------------------------------------------

@task_prerun.connect
def _start(sender=None, task=None, kwargs=None, task_id=None, **_):
    name = getattr(task, 'name', None)
    if name not in TRAINING_TASKS:
        return
    # every training's epochs are recorded (escr_custom/runs)
    _current['task_id'], _current['kind'] = task_id, TRAINING_TASKS[name]
    if not available():
        return
    kwargs = kwargs or {}
    options = kwargs.get(OPTIONS_KWARG)
    if options:
        _current['options'] = {**split(options), 'job': TRAINING_TASKS[name]}
        _current['architecture'] = None
    remote = kwargs.get(REMOTE_KWARG)
    if remote:
        from escr_custom.remote.session import Session
        try:
            _current['remote'] = Session.begin(remote['job'], task_id, TRAINING_TASKS[name])
        except Exception as e:
            # Celery only logs a signal handler's errors: without a session
            # the training would quietly run on this worker's CPU instead
            logger.exception('Remote training %s could not begin', remote)
            _current['remote'] = Session.broken(remote.get('job'), TRAINING_TASKS[name], e)


@task_postrun.connect
def _end(sender=None, task=None, state=None, retval=None, **_):
    if getattr(task, 'name', None) not in TRAINING_TASKS:
        return
    _current['options'] = None
    _current['architecture'] = None
    task_id, _current['task_id'], _current['kind'] = _current['task_id'], None, None
    session, _current['remote'] = _current['remote'], None
    from escr_custom.runs import recorder
    recorder.finish(task_id, state, retval, canceled=bool(session and session.canceled))
    if session:
        from escr_custom.remote.models import RemoteTrainingJob as Job
        if session.canceled:
            session.close(Job.CANCELED, 'Canceled.')
        elif session.error or state != 'SUCCESS':
            session.close(Job.FAILED, session.error or str(retval or 'The task failed.'))
        else:
            session.close(Job.DONE)


def install():
    """Wrap upstream's names, once per process."""
    if _installed['ok']:
        return
    from core import tasks
    missing = [name for name in SEAMS if not hasattr(tasks, name)]
    if missing:
        logger.error('Training options are off: core.tasks no longer has %s', ', '.join(missing))
        return
    tasks.recognition_training_classes = _wrap_classes(tasks.recognition_training_classes, RECOGNITION)
    tasks.segmentation_training_classes = _wrap_classes(tasks.segmentation_training_classes, SEGMENTATION)
    tasks.recognition_batch_size = _wrap_batch_size(tasks.recognition_batch_size)
    tasks.KrakenTrainer = _wrap_trainer(tasks.KrakenTrainer)
    _installed['ok'] = True
