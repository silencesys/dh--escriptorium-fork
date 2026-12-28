"""
Training settings a user may choose, on top of what upstream's training
tasks use (kraken's defaults, plus what the tasks set themselves).

What the user leaves out keeps the default of the architecture being trained
(PP-OCR, for one, has defaults of its own, such as a 1000 step warmup). The
form shows those defaults (`effective_defaults`), and they are sent with the
training (`with_defaults`): the worker trains with what the form showed, even
where its environment differs from web's, and the run records it.

Settings that size the job for the server (device, precision, threads, data
loading) stay with the administrator and are refused here. The batch size of
a recognition training may be chosen, up to the server's
KRAKEN_TRAINING_BATCH_SIZE_MAX, and so may the precision of a training on
RunPod, whose pod is then a GPU that has it (remote/runpod.py).
"""
import inspect

from django.conf import settings
from rest_framework import serializers

from .validation import DEFAULT_RULE, SPREADS

RECOGNITION = 'recognition'
SEGMENTATION = 'segmentation'

SCHEDULES = ['constant', 'cosine', 'reduceonplateau', '1cycle', 'exponential', 'step']
OPTIMIZERS = ['AdamW', 'Adam', 'SGD', 'RMSprop']
# the only schedules kraken trains some optimizers with: PP-OCR's default one
# (kraken.train.ppocr, configure_optimizers) fails with any other
OPTIMIZER_SCHEDULES = {'AdamW+Muon': ['constant', 'cosine']}
# and the settings it doesn't read, by schedule: its cosine always ends with
# the training, and only its cosine warms up
OPTIMIZER_IGNORES = {'AdamW+Muon': {'cosine': ['cos_t_max'], 'constant': ['warmup']}}
# the settings each schedule reads
SCHEDULE_SETTINGS = {
    'reduceonplateau': ['rop_patience', 'rop_factor'],
    'step': ['step_size', 'gamma'],
    'exponential': ['gamma'],
    'cosine': ['cos_t_max', 'cos_min_lr'],
}
NORMALIZATIONS = ['NFC', 'NFD', 'NFKC', 'NFKD']
# Lightning's precisions a training on RunPod may choose
PRECISIONS = ['32', 'bf16-mixed']
# recognition architectures for a model trained from scratch (a base model
# brings its own); values are the names upstream's tasks use for them
ARCHITECTURES = {
    'vgsl': 'TorchVGSLModel',
    'ppocrv6': 'PPOCRv6Model',
}
# our defaults for VGSL recognition, where they aren't kraken's. The learning
# rate drops sooner than with kraken's patience of 5, and by less (its factor is
# 0.1), as it can drop again; see plateau_rule in remote/bundle.py
VGSL_DEFAULTS = {'schedule': 'reduceonplateau', 'rop_patience': 3, 'rop_factor': 0.3}
# PP-OCR's sizes, some with defaults of their own
VARIANTS = ['tiny', 'small', 'medium']

# options for kraken's training config
CONFIG_FIELDS = [
    'epochs', 'min_epochs', 'quit', 'lag',
    'optimizer', 'lrate', 'momentum', 'weight_decay', 'gradient_clip_val',
    'accumulate_grad_batches',
    'schedule', 'warmup', 'step_size', 'gamma', 'rop_factor', 'rop_patience',
    'cos_t_max', 'cos_min_lr',
]
# options for kraken's training data config
DATA_FIELDS = ['augment', 'normalization']

# ketos's names for config fields, so `ketos train` options can be pasted
KETOS_ALIASES = {
    'sched_patience': 'rop_patience',
    'cos_max': 'cos_t_max',
    'N': 'epochs',
    'r': 'lrate',
    'B': 'batch_size',
    'q': 'quit',
    'g': 'gamma',
    'pad': 'padding',
    'reorder': 'bidi_reordering',
    'arch': 'architecture',
}

# config fields "extra" may not set: they size the job for the server, or the
# training task sets them from the data
BLOCKED_EXTRA = {
    'accelerator', 'device', 'precision', 'batch_size', 'num_threads',
    'num_workers', 'compile_config', 'raise_on_error',
    'checkpoint_path', 'weights_format', 'completed_epochs', 'freq',
    'resize', 'topline', 'padding', 'legacy_polygons', 'linetype',
    'training_data', 'evaluation_data', 'test_data', 'format_type',
    'binary_dataset_split', 'partition', 'codec', 'bidi_reordering',
}
# those kraken takes from a base model's file, whatever its config says
FROM_SCRATCH_EXTRA = {'spec', 'variant', 'height', 'model_variant', 'num_top_queries'}
# those kraken's config has but its training never reads
UNUSED_EXTRA = {'min_delta'}


class TrainingOptionsSerializer(serializers.Serializer):
    """
    Validates the options of one training. The context carries `job`
    (RECOGNITION or SEGMENTATION), `has_base_model`, its `architecture` and
    `on_gpu` (on RunPod).
    """
    # how long
    epochs = serializers.IntegerField(required=False, min_value=1, max_value=1000)
    min_epochs = serializers.IntegerField(required=False, min_value=0, max_value=1000)
    quit = serializers.ChoiceField(required=False, choices=['early', 'fixed'])
    lag = serializers.IntegerField(required=False, min_value=1, max_value=200)
    # optimizer
    optimizer = serializers.ChoiceField(required=False, choices=OPTIMIZERS)
    lrate = serializers.FloatField(required=False, min_value=1e-8, max_value=1)
    momentum = serializers.FloatField(required=False, min_value=0, max_value=1)
    weight_decay = serializers.FloatField(required=False, min_value=0, max_value=1)
    gradient_clip_val = serializers.FloatField(required=False, min_value=0, max_value=100)
    accumulate_grad_batches = serializers.IntegerField(required=False, min_value=1, max_value=256)
    # learning rate schedule
    schedule = serializers.ChoiceField(required=False, choices=SCHEDULES)
    warmup = serializers.IntegerField(required=False, min_value=0, max_value=1_000_000)
    step_size = serializers.IntegerField(required=False, min_value=1, max_value=1000)
    gamma = serializers.FloatField(required=False, min_value=0, max_value=1)
    rop_factor = serializers.FloatField(required=False, min_value=0, max_value=1)
    rop_patience = serializers.IntegerField(required=False, min_value=1, max_value=200)
    cos_t_max = serializers.IntegerField(required=False, min_value=1, max_value=1000)
    cos_min_lr = serializers.FloatField(required=False, min_value=0, max_value=1)
    # data
    augment = serializers.BooleanField(required=False)
    normalization = serializers.ChoiceField(required=False, choices=NORMALIZATIONS)
    # validation: whole images held out (validation.py), another collection
    # of the user's (checked by the view), or upstream's random lines
    # (recognition only)
    validation = serializers.ChoiceField(required=False, choices=['pages', 'collection', 'lines'])
    validation_collection = serializers.IntegerField(required=False, min_value=1)
    validation_pages = serializers.IntegerField(required=False, min_value=1, max_value=10_000)
    validation_spread = serializers.ChoiceField(required=False, choices=SPREADS)
    # recognition only
    batch_size = serializers.IntegerField(required=False, min_value=1)
    freeze_backbone = serializers.IntegerField(required=False, min_value=0, max_value=1_000_000)
    architecture = serializers.ChoiceField(required=False, choices=list(ARCHITECTURES))
    # on RunPod only
    precision = serializers.ChoiceField(required=False, choices=PRECISIONS)
    # any other field of kraken's configs, as {name: value}
    extra = serializers.DictField(required=False)

    def to_internal_value(self, data):
        """Settings typed among the extra ones (in kraken's or ketos's
        spelling) that have a field of their own are validated as that field."""
        data = dict(data)
        extra = data.get('extra')
        if isinstance(extra, dict):
            rest = {}
            for key, value in extra.items():
                key = KETOS_ALIASES.get(key.replace('-', '_'), key.replace('-', '_'))
                if key.startswith('no_') and value in (True, '', 'true'):
                    key, value = key[3:], False
                elif value == '':
                    value = True  # a bare flag, such as --augment
                if key in self.fields and key != 'extra':
                    data.setdefault(key, value)
                else:
                    rest[key] = value
            data['extra'] = rest
        return super().to_internal_value(data)

    def validate(self, data):
        job = self.context.get('job', RECOGNITION)
        has_base_model = self.context.get('has_base_model', False)
        epochs, min_epochs = data.get('epochs'), data.get('min_epochs')
        if epochs is not None and min_epochs is not None and min_epochs > epochs:
            raise serializers.ValidationError(
                {'min_epochs': 'Must not be more than the maximum number of epochs.'})
        if job != RECOGNITION:
            for field in ('batch_size', 'freeze_backbone', 'architecture', 'normalization'):
                if field in data:
                    raise serializers.ValidationError(
                        {field: 'Only for recognition training.'})
            if data.get('validation') == 'lines':
                raise serializers.ValidationError(
                    {'validation': 'Segmentation always validates on whole images.'})
        if data.get('validation') == 'collection' and 'validation_collection' not in data:
            raise serializers.ValidationError({'validation_collection': 'Pick a collection to validate on.'})
        if data.get('validation') != 'collection' and 'validation_collection' in data:
            raise serializers.ValidationError(
                {'validation_collection': 'Only when validating on a collection (validation: "collection").'})
        if 'precision' in data and not self.context.get('on_gpu'):
            raise serializers.ValidationError(
                {'precision': 'Only for a training on RunPod: this server trains at its own precision.'})
        limit = max_batch_size()
        if data.get('batch_size', 0) > limit:
            raise serializers.ValidationError(
                {'batch_size': f'At most {limit} on this server.'})
        if data.get('freeze_backbone') and not has_base_model:
            raise serializers.ValidationError(
                {'freeze_backbone': 'Only when fine-tuning a base model.'})
        if data.get('freeze_backbone') and short_name(job, self.context.get('architecture')) != 'vgsl':
            raise serializers.ValidationError(
                {'freeze_backbone': 'Only for VGSL models: this base model has no backbone to freeze.'})
        if 'architecture' in data and has_base_model:
            raise serializers.ValidationError(
                {'architecture': 'A base model brings its own architecture: '
                                 'leave this out when fine-tuning.'})
        self._validate_schedule(data, job)
        extra = self._validate_extra(data.pop('extra', None) or {})
        if extra:
            data['extra'] = extra
        return data

    def _validate_schedule(self, data, job):
        architecture = ARCHITECTURES.get(data.get('architecture')) or self.context.get('architecture')
        defaults = kraken_defaults(job, architecture)[0]
        optimizer = data.get('optimizer') or defaults['optimizer']
        schedule = data.get('schedule') or defaults['schedule']
        for field in OPTIMIZER_IGNORES.get(optimizer, {}).get(schedule, ()):
            if field in data:
                raise serializers.ValidationError(
                    {field: f'The {optimizer} optimizer of this model ignores it with the {schedule} schedule.'})
        allowed = OPTIMIZER_SCHEDULES.get(optimizer, SCHEDULES)
        if schedule not in allowed:
            raise serializers.ValidationError(
                {'schedule': f'This model trains with the {optimizer} optimizer, which only supports: '
                             f'{", ".join(allowed)}. Pick one of them, or add "optimizer = AdamW" '
                             'to the other kraken settings.'})

    def _validate_extra(self, extra):
        """Other settings of kraken's configs, typed like their defaults."""
        defaults = all_defaults(self.context.get('job', RECOGNITION))
        errors, cleaned = {}, {}
        for key, value in extra.items():
            if key in BLOCKED_EXTRA:
                errors[key] = 'Set by the server, not per training.'
            elif key in UNUSED_EXTRA:
                errors[key] = 'kraken does not use it.'
            elif key in FROM_SCRATCH_EXTRA and self.context.get('has_base_model'):
                errors[key] = 'Only for a model trained from scratch.'
            elif key not in defaults:
                errors[key] = 'Not a training setting of this model type.'
            else:
                try:
                    cleaned[key] = coerce(value, defaults[key])
                except (TypeError, ValueError):
                    errors[key] = f'Expected a value like {defaults[key]!r}.'
        if cleaned.get('variant', VARIANTS[0]) not in VARIANTS:
            errors['variant'] = f'One of: {", ".join(VARIANTS)}.'
        if errors:
            raise serializers.ValidationError({'extra': errors})
        return cleaned


def max_batch_size():
    """The largest batch a training may ask for (server setting)."""
    return getattr(settings, 'KRAKEN_TRAINING_BATCH_SIZE_MAX', 64)


def coerce(value, default):
    """A value from the form ("10", "true", ...) as the type of the default."""
    if isinstance(default, bool):
        if isinstance(value, str):
            if value.strip().lower() in ('true', '1', 'yes', 'on'):
                return True
            if value.strip().lower() in ('false', '0', 'no', 'off'):
                return False
            raise ValueError(value)
        return bool(value)
    if isinstance(default, int):
        if isinstance(value, float) and not value.is_integer():
            raise ValueError(value)
        return int(value)
    if isinstance(default, float):
        return float(value)
    if isinstance(value, (bool, int, float, str)):
        return value
    raise TypeError(value)


def all_defaults(job):
    """The settings of every architecture of a job, merged: a base model's
    architecture is only known in the worker, which applies to each config
    just the settings it has."""
    from core import tasks
    if job == RECOGNITION:
        architectures = list(ARCHITECTURES.values())
    else:
        architectures = [None, *getattr(tasks, 'SEGMENTATION_TRAINING_CLASSES', {})]
    merged = {}
    for architecture in architectures:
        train, data = kraken_defaults(job, architecture)
        merged.update(data)
        merged.update(train)
    return merged


def kraken_defaults(job, architecture=None, **chosen):
    """
    The default settings of kraken's training config and data config for a
    job, as upstream's tasks pick them for an architecture (None: training
    from scratch) and the settings `chosen` that other defaults depend on.
    Only plain values, for display and validation.
    """
    from core import tasks
    pick = (tasks.recognition_training_classes if job == RECOGNITION
            else tasks.segmentation_training_classes)
    train_config_class, data_config_class, *_ = pick(architecture)

    def plain(obj):
        return {k: v for k, v in vars(obj).items()
                if not k.startswith('_') and (v is None or isinstance(v, (bool, int, float, str)))}

    return plain(train_config_class(**chosen)), plain(data_config_class())


def base_architectures(job, path):
    """The architectures a training of the model file `path` fits, read from the
    file as upstream's tasks do: several for a segmentation model of parts."""
    from core import tasks
    if job == RECOGNITION:
        return [tasks.detect_model_architecture(path)]
    parts = tasks.segmentation_parts(path)
    if len(parts) < 2:
        return [parts[0][0] if parts else None]
    return [part[0] for part, targets in zip(parts, tasks.split_segmentation_targets(parts)) if any(targets)]


def short_name(job, architecture):
    """An architecture as the form names it; upstream trains those it doesn't
    know as VGSL models."""
    if job == RECOGNITION:
        return next((name for name, value in ARCHITECTURES.items() if value == architecture), 'vgsl')
    return 'dfine' if architecture == 'DFINEModel' else 'blla'


def effective_defaults(job, architecture=None, **chosen):
    """What a training uses for the settings its user leaves out: kraken's
    defaults, with what upstream's tasks set themselves, and ours."""
    from core import tasks
    train, data = kraken_defaults(job, architecture, **chosen)
    if job == RECOGNITION:
        # upstream gives the trainer no epoch limits: the trainer's own apply
        trainer = getattr(tasks.KrakenTrainer, '__wrapped__', tasks.KrakenTrainer)
        params = inspect.signature(trainer.__init__).parameters
        limits = {name: params[name].default for name in ('min_epochs', 'max_epochs')}
        # the batch size upstream's task uses: the server's, or the config's
        train['batch_size'] = tasks.recognition_batch_size(architecture) or train['batch_size']
        if short_name(job, architecture) == 'vgsl':
            train.update(VGSL_DEFAULTS)
    else:
        # upstream passes the config's limits to the trainer, and stops early
        limits = {'min_epochs': train['min_epochs'], 'max_epochs': train['epochs']}
        train['quit'] = 'early'
    limits = tasks.training_epochs(**limits)
    return {
        **{k: v for k, v in train.items() if k not in ('spec', *UNUSED_EXTRA)},
        'epochs': limits['max_epochs'],
        'min_epochs': limits['min_epochs'],
        # kraken's modules never read it from the config (hooks.py, _from_config)
        'gradient_clip_val': None,
        'augment': data.get('augment'),
        'normalization': data.get('normalization'),
    }


def shared_defaults(job, architectures, **chosen):
    """The defaults of a training that fits these architectures; None where
    they differ."""
    first, *others = [effective_defaults(job, architecture, **chosen) for architecture in architectures]
    return {k: v if all(other.get(k) == v for other in others) else None for k, v in first.items()}


def with_defaults(job, architectures, options):
    """Validated options, with the defaults the form shows for what they leave
    out. Settings the training wouldn't read are not added."""
    variant = (options.get('extra') or {}).get('variant')
    defaults = shared_defaults(job, architectures, **({'variant': variant} if variant else {}))
    merged = {**defaults, **options}
    names = ['epochs', 'min_epochs', 'quit', 'optimizer', 'lrate', 'schedule', 'warmup',
             *SCHEDULE_SETTINGS.get(merged['schedule'], ())]
    if merged['quit'] == 'early':
        names.append('lag')
    if job == RECOGNITION:
        names.append('batch_size')
    ignored = OPTIMIZER_IGNORES.get(merged['optimizer'], {}).get(merged['schedule'], ())
    filled = {name: defaults[name] for name in names
              if name not in options and name not in ignored and defaults[name] is not None}
    if 'min_epochs' in filled:
        filled['min_epochs'] = min(filled['min_epochs'], merged['epochs'])
    return {**filled, **options}


def split(options):
    """
    Split validated options into what goes to kraken's training config, its
    data config and the trainer, the architecture to train from scratch, the
    extra settings (applied to whichever config has them), and the
    validation rule (None: upstream's random lines).
    """
    options = dict(options or {})
    extra = options.pop('extra', None) or {}
    trainer = {}
    if options.get('epochs') is not None:
        trainer['max_epochs'] = options['epochs']
    if options.get('min_epochs') is not None:
        trainer['min_epochs'] = options['min_epochs']
    if options.get('freeze_backbone'):
        trainer['freeze_backbone'] = options['freeze_backbone']
    if options.get('precision'):
        trainer['precision'] = options['precision']
    return {
        'config': {k: options[k] for k in CONFIG_FIELDS if k in options},
        'data': {k: options[k] for k in DATA_FIELDS if k in options},
        'extra': extra,
        'trainer': trainer,
        'architecture': ARCHITECTURES.get(options.get('architecture')),
        'batch_size': options.get('batch_size'),
        'validation': None if options.get('validation') == 'lines' else {
            'collection': options['validation_collection'],
        } if options.get('validation') == 'collection' else {
            'pages': options.get('validation_pages', DEFAULT_RULE['pages']),
            'spread': options.get('validation_spread', DEFAULT_RULE['spread']),
        },
    }
