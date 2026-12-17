"""
The pod image's pins, from the server image's packages (deploy/pod/Dockerfile).

Reads `pip list --format=freeze` of the server image on stdin and writes into
the given folder:

- torch.txt: torch and torchvision, the server's versions built for CUDA
  (argv[1], e.g. cu126);
- requirements.txt: what the pod installs besides (what training needs);
- constraints.txt: every other package of the server at its exact version, so
  that kraken, dfine-kraken, lightning, numpy... are the server's. PyTorch's
  CUDA libraries are left out: the pod's PyTorch brings its own.
"""
import os
import re
import sys

# what the pod's runner.py imports, besides the standard library
REQUIRED = ('kraken', 'dfine-kraken', 'requests')
TORCH = ('torch', 'torchvision')
# the server's CUDA build of PyTorch and its libraries, and packaging tools
SKIP = re.compile(r'^(torchaudio|triton|nvidia-.+|cuda-.+|pip|setuptools|wheel)$')


def normalize(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def main(cuda, folder):
    versions = {}
    for line in sys.stdin:
        name, sep, version = line.strip().partition('==')
        if sep:
            versions[normalize(name)] = version
    missing = [name for name in REQUIRED + TORCH if name not in versions]
    if missing:
        sys.exit(f'The server image has no {", ".join(missing)}.')

    torch = [f'{name}=={versions[name].split("+")[0]}+{cuda}' for name in TORCH]
    constraints = [f'{name}=={version}' for name, version in sorted(versions.items())
                   if name not in TORCH and not SKIP.match(name) and '+' not in version]
    files = {'torch.txt': torch, 'requirements.txt': list(REQUIRED),
             'constraints.txt': torch + constraints}
    for filename, lines in files.items():
        with open(os.path.join(folder, filename), 'w') as f:
            f.write('\n'.join(lines) + '\n')
    print('pod pins:', ', '.join(torch), '|', ', '.join(
        f'{name}=={versions[name]}' for name in REQUIRED))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
