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

# what the training's numbers say besides lightning's own metrics
EXTRA_PREFIX = 'escr_'
MAX_METRICS = 60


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
