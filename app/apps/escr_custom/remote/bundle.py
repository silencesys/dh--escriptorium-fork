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
import os

DATA_FIELDS = ('training_data', 'evaluation_data', 'test_data')
SPEC_NAME = 'spec.pkl'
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
