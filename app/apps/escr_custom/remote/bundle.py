"""
The files a training needs, as they travel to the pod.

Shared by the server (which packs them) and the pod (runner.py, which unpacks
them), so it imports neither Django nor anything kraken doesn't.

A training's data config names files on the server: the compiled datasets of a
recognition training (paths), the page images of a segmentation training
(`Segmentation.imagename`, alone or as `{'doc': Segmentation}`). `pack` swaps
each for a name inside the bundle and lists the files to put there; `unpack`
turns those names back into paths under the folder the bundle was opened in.
"""
import copy
import dataclasses
import json
import logging
import os
from importlib import metadata

DATA_FIELDS = ('training_data', 'evaluation_data', 'test_data')
SPEC_NAME = 'spec.pkl'
# the server's versions of what the spec's pickle is made of, read by the pod
# before it unpickles anything (the pod image's must be the same)
VERSIONS_NAME = 'versions.json'
PICKLED_BY = ('kraken', 'dfine-kraken', 'lightning', 'torchmetrics', 'numpy')
FILES_DIR = 'files'


class Packer:
    """Gives each file a name inside the bundle, once per file."""

    def __init__(self):
        self.files = {}  # bundle name -> path on the server
        self._names = {}  # real path -> bundle name

    def add(self, path):
        path = os.path.realpath(os.fspath(path))
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        if path not in self._names:
            base = os.path.basename(path)
            name = f'{FILES_DIR}/{len(self._names)}-{base}'
            self._names[path] = name
            self.files[name] = path
        return self._names[path]


def _map_item(item, swap):
    from kraken.containers import Segmentation
    if isinstance(item, (str, os.PathLike)):
        return swap(item)
    if isinstance(item, Segmentation):
        if item.imagename is None:
            return item
        return dataclasses.replace(item, imagename=swap(item.imagename))
    if isinstance(item, dict) and isinstance(item.get('doc'), Segmentation):
        return {**item, 'doc': _map_item(item['doc'], swap)}
    raise TypeError(f'Training data of type {type(item).__name__} cannot be sent to a pod.')


def _map_config(config, swap):
    config = copy.copy(config)
    for field in DATA_FIELDS:
        value = getattr(config, field, None)
        if value:
            setattr(config, field, [_map_item(item, swap) for item in value])
    return config


def pack(config, packer):
    """A copy of a data config naming bundle files instead of server paths."""
    return _map_config(config, packer.add)


def unpack(config, root):
    """A copy of a packed data config naming the files under `root`."""
    return _map_config(config, lambda name: local_path(root, name))


def local_path(root, name):
    """A bundle name as a path under root; refuses names leading out of it."""
    root = os.path.realpath(root)
    path = os.path.realpath(os.path.join(root, os.fspath(name)))
    if not path.startswith(root + os.sep):
        raise ValueError(f'{name!r} is not inside the bundle.')
    return path


def versions():
    """This side's versions of the packages the spec's pickle is made of."""
    found = {}
    for name in PICKLED_BY:
        try:
            found[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            found[name] = None
    return found


def versions_json():
    return json.dumps(versions()).encode()


def version_mismatch(server_json):
    """What differs between the server's versions and this side's, in words, or ''."""
    server = json.loads(server_json)
    here = versions()
    return ', '.join(f'{name} {here.get(name)} here, {version} on the server'
                     for name, version in sorted(server.items()) if here.get(name) != version)


# ---- an epoch's figures --------------------------------------------------
# Read the same way on the pod (runner.py sends them to the server) and on the
# server for trainings on its own GPU (escr_custom/runs records them).

# the character accuracy on training lines, measured like kraken's validation
TRAIN_ACCURACY = 'train_accuracy'
# on a fixed sample of training lines: as many as the validation set, at most
TRAIN_SAMPLE_MAX = 1000


def training_accuracy():
    """A callback that measures, after each validation, the character accuracy
    on a sample of the training lines (logged as TRAIN_ACCURACY), the way
    kraken's recognition validation measures val_accuracy. Next to it, it tells
    a model that learns from one that memorises its training lines.

    The same lines every epoch, without augmentation. Recognition only; on any
    error it switches itself off rather than stop the training."""
    from lightning.pytorch.callbacks import Callback

    class TrainingAccuracy(Callback):
        def __init__(self):
            self.indices = None
            self.off = False

        def on_validation_epoch_end(self, trainer, pl_module):
            if self.off or trainer.sanity_checking:
                return
            try:
                accuracy = self.measure(trainer, pl_module)
            except Exception:
                logging.getLogger(__name__).warning('No training accuracy from now on', exc_info=True)
                self.off = True
                return
            if accuracy is not None:
                pl_module.log(TRAIN_ACCURACY, accuracy, on_step=False, on_epoch=True)

        def measure(self, trainer, module):
            import random

            import torch
            from kraken.configs import RecognitionInferenceConfig
            from kraken.lib.dataset import collate_sequences
            from torch.utils.data import DataLoader, Subset
            from torchmetrics.text import CharErrorRate

            data = trainer.datamodule
            train_set, val_set = getattr(data, 'train_set', None), getattr(data, 'val_set', None)
            codec = getattr(getattr(module, 'net', None), 'codec', None)
            if not hasattr(module, 'val_cer') or codec is None or not train_set or not val_set:
                self.off = True
                return None
            if self.indices is None:
                count = min(len(train_set), len(val_set), TRAIN_SAMPLE_MAX)
                self.indices = sorted(random.Random(0).sample(range(len(train_set)), count))
            loader = DataLoader(Subset(train_set, self.indices), shuffle=False,
                                batch_size=module.hparams.config.batch_size,
                                num_workers=data.hparams.data_config.num_workers,
                                collate_fn=collate_sequences)
            dataset = train_set.dataset if isinstance(train_set, Subset) else train_set
            augment = getattr(dataset, 'aug', None)
            training = module.training
            decoder = RecognitionInferenceConfig().decoder
            cer = CharErrorRate()
            try:
                if augment is not None:
                    dataset.aug = None
                module.eval()
                with torch.inference_mode():
                    for batch in loader:
                        preds, olens = module.net.forward(batch['image'].to(module.device),
                                                          batch['seq_lens'].to(module.device))
                        if isinstance(batch['target'], list):
                            targets = batch['target']
                        else:
                            targets, start = [], 0
                            for length in batch['target_lens'].tolist():
                                labels = batch['target'][start:start + length]
                                targets.append(''.join(c[0] for c in codec.decode([(x, 0, 0, 0) for x in labels])))
                                start += length
                        for locs, target in zip(decoder(preds.squeeze(2), olens), targets):
                            cer.update(''.join(c[0] for c in codec.decode(locs)), target)
            finally:
                if augment is not None:
                    dataset.aug = augment
                module.train(training)
            return 1.0 - float(cer.compute())

    return TrainingAccuracy()


# the loss on the validation lines, which kraken's recognition training doesn't log
VAL_LOSS = 'val_loss'


def validation_loss():
    """A callback that logs VAL_LOSS: the CTC loss of the outputs kraken's
    validation computes anyway (no second pass over the lines), per batch and
    averaged as kraken's `train_loss`, so the two curves compare.

    Recognition only; on any error it switches itself off rather than stop
    the training."""
    from lightning.pytorch.callbacks import Callback

    class ValidationLoss(Callback):
        def __init__(self):
            self.off = False
            self.net = None
            self.outputs = None
            self.total = self.lines = 0

        def on_validation_epoch_start(self, trainer, pl_module):
            import torch

            if self.off or trainer.sanity_checking:
                return
            net = getattr(pl_module, 'net', None)
            if not isinstance(getattr(net, 'criterion', None), torch.nn.CTCLoss):
                self.off = True
                return
            forward = net.forward

            def capture(*args, **kwargs):
                self.outputs = forward(*args, **kwargs)
                return self.outputs

            # kraken's validation calls net.forward itself: a forward hook wouldn't see it
            net.forward = capture
            self.net, self.total, self.lines = net, 0.0, 0

        def on_validation_batch_end(self, trainer, pl_module, outputs, batch, batch_idx, dataloader_idx=0):
            if self.net is None or self.outputs is None:
                return
            try:
                (logits, olens), self.outputs = self.outputs, None
                loss = self.net.criterion(logits.squeeze(2).log_softmax(1).permute(2, 0, 1),
                                          batch['target'], olens, batch['target_lens'])
                lines = len(batch['target_lens'])
                self.total += float(loss) * lines
                self.lines += lines
            except Exception:
                logging.getLogger(__name__).warning('No validation loss from now on', exc_info=True)
                self.off = True
                self.restore()

        def on_validation_epoch_end(self, trainer, pl_module):
            measured = self.net is not None and self.lines
            self.restore()
            if measured:
                pl_module.log(VAL_LOSS, self.total / self.lines, on_step=False, on_epoch=True)

        def restore(self):
            if self.net is not None:
                del self.net.forward
            self.net = self.outputs = None

    return ValidationLoss()


# what counts as an improvement for the "reduce on plateau" schedule: a tenth
# fewer errors than the best epoch so far
PLATEAU_GAIN = 0.1
# the character accuracy below which a model hasn't started to learn yet
LEARNING_FROM = 0.2


def plateau_rule():
    """A callback that has a recognition training's "reduce on plateau" schedule
    count an epoch as better only with clearly fewer errors, and only once the
    model learns. By kraken's rule any gain counts, so a CER creeping down by
    0.1 points an epoch never lowers the learning rate, and the first epochs,
    all at 100%, lower it before the model has learned anything."""
    from lightning.pytorch.callbacks import Callback
    from torch.optim.lr_scheduler import ReduceLROnPlateau

    class PlateauRule(Callback):
        # Lightning steps the schedule right after the validation
        def on_validation_end(self, trainer, pl_module):
            accuracy = trainer.callback_metrics.get('val_metric')
            if trainer.sanity_checking or accuracy is None or not hasattr(pl_module, 'val_cer'):
                return
            for config in trainer.lr_scheduler_configs:
                scheduler = config.scheduler
                if not isinstance(scheduler, ReduceLROnPlateau):
                    continue
                scheduler.threshold_mode = 'abs'
                # before the first step, its best is -inf
                scheduler.threshold = PLATEAU_GAIN * (1 - scheduler.best) if scheduler.best >= 0 else 0
                if float(accuracy) < LEARNING_FROM:
                    scheduler.num_bad_epochs = 0

    return PlateauRule()


def use_freeze_backbone(kwargs):
    """Takes `freeze_backbone` out of a KrakenTrainer's keyword arguments and
    adds our callback for it instead: kraken 7.2's own one indexes the model
    (`net[:-1]`) where a VGSL model keeps its layers in `net.nn`, and fails
    before the first step."""
    steps = kwargs.pop('freeze_backbone', 0) or 0
    if steps > 0:
        kwargs['callbacks'] = [*(kwargs.get('callbacks') or []), freeze_backbone(steps)]
    return kwargs


def freeze_backbone(steps):
    """A callback that trains only the model's last layer for its first
    `steps` steps, as kraken's KrakenFreezeBackbone means to."""
    from kraken.train.utils import KrakenFreezeBackbone

    class FreezeBackbone(KrakenFreezeBackbone):
        def on_train_start(self, trainer, pl_module):
            self.freeze(pl_module.net.nn[:-1])

        def on_train_batch_start(self, trainer, pl_module, batch, batch_idx):
            if trainer.global_step == self.unfreeze_at_iteration:
                for opt_idx, optimizer in enumerate(trainer.optimizers):
                    num_param_groups = len(optimizer.param_groups)
                    self.unfreeze_and_add_param_group(modules=pl_module.net.nn[:-1], optimizer=optimizer,
                                                      train_bn=True)
                    self._store(pl_module, opt_idx, num_param_groups, optimizer.param_groups)

    return FreezeBackbone(steps)


# what the training's numbers say besides lightning's own metrics
EXTRA_PREFIX = 'escr_'
MAX_METRICS = 60


def finish(trainer):
    """Ends a fit after the current epoch, before its minimum of epochs too,
    as when it stops improving: the best checkpoint is the model."""
    trainer.fit_loop.min_epochs = 0
    trainer.fit_loop.epoch_loop.min_steps = None
    trainer.should_stop = True


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float('inf') else None


def _dataset_size(loader):
    try:
        return len(loader.dataset)
    except Exception:
        return None


def epoch_metrics(trainer, seconds=None):
    """An epoch's figures as plain numbers, read at `on_train_epoch_end`.

    Lightning's logged metrics, then its callback metrics over them: at that
    point only those hold the epoch's mean training loss (`train_loss`,
    `train_loss_epoch`). Our own figures start with EXTRA_PREFIX: the epoch's
    time, the learning rate, the dataset sizes and the epoch limit."""
    metrics = {}
    for source in (getattr(trainer, 'logged_metrics', None), getattr(trainer, 'callback_metrics', None)):
        for key, value in dict(source or {}).items():
            number = _number(value)
            if number is not None and isinstance(key, str) and len(key) <= 64:
                metrics[key] = number
    extra = {'epoch_seconds': seconds}
    try:
        extra['lr'] = trainer.optimizers[0].param_groups[0]['lr']
    except Exception:
        pass
    extra['max_epochs'] = getattr(trainer, 'max_epochs', None)
    extra['train_samples'] = _dataset_size(getattr(trainer, 'train_dataloader', None))
    val = getattr(trainer, 'val_dataloaders', None)
    extra['val_samples'] = _dataset_size(val[0] if isinstance(val, (list, tuple)) and val else val)
    for key, value in extra.items():
        number = _number(value)
        if number is not None:
            metrics[EXTRA_PREFIX + key] = number
    if len(metrics) > MAX_METRICS:
        # step metrics first out: the epoch's figures matter
        keep = sorted(metrics, key=lambda key: (key.endswith('_step'), key))[:MAX_METRICS]
        metrics = {key: metrics[key] for key in keep}
    return metrics
