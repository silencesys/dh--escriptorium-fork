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
- KrakenTrainer: gets the epoch limits, the backbone freezing and, if chosen,
  the gradient clipping and accumulation, and (for every training, with
  options or not) our recorder of each epoch's figures (escr_custom/runs), the
  check for a stop asked from its task page (stopping.py) and, for recognition,
  our rule for what a plateau is (remote/bundle.py, plateau_rule);
- train_ / segtrain_ and the dataset builders they call with upstream's
  training and validation slices (make_recognition_segmentation,
  make_segmentation_training_data): every training, with options or not,
  validates on whole images held out by a rule, or on another collection's
  (validation.py) instead, unless its options ask for upstream's random lines.

Apart from that batch size and those images, the wrapped names behave
exactly like the originals when no options are set.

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
from django.utils.translation import gettext as _

from . import stopping, validation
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
TRAINER_FROM_CONFIG = ('gradient_clip_val', 'accumulate_grad_batches')
SEAMS = (
    'recognition_training_classes',
    'segmentation_training_classes',
    'recognition_batch_size',
    'KrakenTrainer',
    'train_',
    'segtrain_',
    'make_recognition_segmentation',
    'make_segmentation_training_data',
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

# the running training's options, remote session, validation rule and images
# held out (a worker process runs one task at a time)
_current = {'options': None, 'architecture': None, 'remote': None, 'task_id': None, 'kind': None,
            'validation': None, 'held_out': None}
_installed = {'ok': False}


def available():
    """True when the hooks are in place, so options will take effect."""
    return _installed['ok']


def current():
    return _current['options']


def remote_session():
    return _current['remote']


def validated_on():
    """How the training about to start validates, in words: its held-out
    images, or upstream's random lines; None when upstream chose."""
    held_out = _current['held_out']
    if held_out and held_out['split'] and not callable(held_out['split']):
        return held_out['split'][2]
    if _current['kind'] == RECOGNITION and _current['options'] and _current['validation'] is None:
        return _('random lines')
    return None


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


def _from_config(options):
    """The gradient clipping and accumulation a training chose: kraken's
    modules never read them from its config, only `ketos train` passes them
    on (clipping at 1.0 unless told otherwise). Unchosen, the trainer gets
    none, as upstream trains: without clipping."""
    chosen = {**options['extra'], **options['config']} if options else {}
    return {name: chosen[name] for name in TRAINER_FROM_CONFIG if name in chosen}


def _wrap_trainer(original):
    def trainer(*args, **kwargs):
        options = current()
        for name, value in _from_config(options).items():
            kwargs.setdefault(name, value)
        if options:
            chosen = dict(options['trainer'])
            # kraken freezes all but the last layer of `net`, which only VGSL
            # recognition models have
            if 'freeze_backbone' in chosen and _current['architecture'] not in (None, 'TorchVGSLModel'):
                logger.info('Not freezing the backbone: %s has none to freeze', _current['architecture'])
                chosen.pop('freeze_backbone')
            kwargs.update(chosen)
            logger.info('Training with options %s', {k: v for k, v in options.items() if v})
        remote = remote_session()
        if remote and settings.REMOTE_TRAINING_PRECISION and 'precision' not in (options or {}).get('trainer', {}):
            # the rented GPU's precision wins over the server's, unless the
            # training chose one; the run shows the one used
            kwargs['precision'] = settings.REMOTE_TRAINING_PRECISION
        from escr_custom.runs import recorder
        recorder.begin(kwargs, _current['kind'], _current['task_id'], _current['architecture'],
                       options, remote.job_pk if remote else None, validated_on())
        if remote:
            if args:
                raise RuntimeError('Upstream passes the trainer positional arguments: update '
                                   'escr_custom/remote before training remotely.')
            return remote.trainer(**kwargs)
        if _current['kind'] == RECOGNITION:
            # on RunPod the pod adds it (remote/runner.py)
            from escr_custom.remote.bundle import plateau_rule
            kwargs['callbacks'] = [*(kwargs.get('callbacks') or []), plateau_rule()]
        if _current['task_id']:
            # on RunPod the pod is told instead (remote/views.py)
            kwargs['callbacks'] = [*(kwargs.get('callbacks') or []), stopping.callback(_current['task_id'])]
        from escr_custom.remote.bundle import use_freeze_backbone
        return original(*args, **use_freeze_backbone(kwargs))
    trainer.__wrapped__ = original
    return trainer


def _wrap_ground_truth(original, make_split):
    """train_ / segtrain_: their queryset (first argument), for the dataset
    builders to split by images."""
    def run(*args, **kwargs):
        rule = _current['validation']
        if rule:
            qs = kwargs['qs'] if 'qs' in kwargs else args[0]
            _current['held_out'] = {'split': lambda: make_split(qs, rule), 'next': None}
        try:
            return original(*args, **kwargs)
        finally:
            _current['held_out'] = None
    run.__wrapped__ = original
    return run


def _wrap_dataset(original, is_training_slice, unit):
    """
    A dataset builder upstream calls with its training slice, then with its
    validation slice (once per model segtrain_ fits): builds our training
    images instead, then our validation images.
    """
    def build(data):
        held_out = _current['held_out']
        if held_out is None:
            return original(data)
        if held_out['next'] == 'validation':
            held_out['next'] = 'training'
            return original(held_out['split'][1])
        if callable(held_out['split']):
            held_out['split'] = held_out['split']()
            if held_out['split']:
                training, validating, *_rest = held_out['split']
                logger.info('Validating on %s held-out %s, training on %s',
                            len(validating), unit, len(training))
        split = held_out['split']
        if split and is_training_slice(data, split):
            held_out['next'] = 'validation'
            return original(split[0])
        if split:
            logger.error('Upstream\'s training slice is not what we expected (the lines changed '
                         'meanwhile, or upstream splits differently now): validating on its own '
                         'choice. If it persists, update escr_custom/training/hooks.py.')
        else:
            logger.info('Too few images to hold one out: validating on upstream\'s own choice.')
        _current['held_out'] = None
        return original(data)
    build.__wrapped__ = original
    return build


def _is_training_lines(lines, split):
    # upstream's training slice: all its lines but the first tenth
    total = split[3]
    return len(lines) == total - int(total / 10)


def _is_training_parts(parts, split):
    # upstream's training slice: its queryset from `partition` on
    return getattr(getattr(parts, 'query', None), 'low_mark', 0) > 0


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
    _current['validation'] = validation.DEFAULT_RULE
    if options:
        _current['options'] = {**split(options), 'job': TRAINING_TASKS[name]}
        _current['architecture'] = None
        _current['validation'] = _current['options']['validation']
    remote = kwargs.get(REMOTE_KWARG)
    if remote:
        from escr_custom.remote.gpus import CHEAPEST
        from escr_custom.remote.session import Session
        try:
            _current['remote'] = Session.begin(remote['job'], task_id, TRAINING_TASKS[name],
                                               remote.get('gpu', CHEAPEST))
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
    _current['validation'] = _current['held_out'] = None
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
    tasks.train_ = _wrap_ground_truth(tasks.train_, validation.recognition_split)
    tasks.segtrain_ = _wrap_ground_truth(tasks.segtrain_, validation.segmentation_split)
    tasks.make_recognition_segmentation = _wrap_dataset(
        tasks.make_recognition_segmentation, _is_training_lines, 'lines')
    tasks.make_segmentation_training_data = _wrap_dataset(
        tasks.make_segmentation_training_data, _is_training_parts, 'images')
    _installed['ok'] = True
