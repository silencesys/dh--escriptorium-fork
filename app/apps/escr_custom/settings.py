"""
Settings for this deployment: upstream's, plus our app and URLs.

Select them with the environment variable

    DJANGO_SETTINGS_MODULE=apps.escr_custom.settings

for every service (web, channelserver, celery workers). Upstream's entry
points only set a default, so nothing in their code changes.
"""
import os

from kombu import Queue

from escriptorium.settings import *  # noqa: F401,F403
from escriptorium.settings import (
    CELERY_TASK_QUEUES,
    INSTALLED_APPS,
    KRAKEN_TRAINING_BATCH_SIZE_VGSL,
)

INSTALLED_APPS = [*INSTALLED_APPS, 'escr_custom']

# VGSL recognition trains in batches of 8 (our best results; kraken's default
# is 1). The variable still sizes it otherwise, and wins over
# KRAKEN_TRAINING_BATCH_SIZE, which then only applies to other architectures.
KRAKEN_TRAINING_BATCH_SIZE_VGSL = KRAKEN_TRAINING_BATCH_SIZE_VGSL or 8

# the largest batch size one training may choose (training page, "Custom")
KRAKEN_TRAINING_BATCH_SIZE_MAX = int(os.getenv('KRAKEN_TRAINING_BATCH_SIZE_MAX', 64))
ROOT_URLCONF = 'escr_custom.urls'

# ---- email ---------------------------------------------------------------
# Upstream reads only EMAIL_HOST and EMAIL_PORT: enough for the stack's mail
# container, which delivers straight to the recipients' servers on port 25.
# Where outbound port 25 is blocked, mail goes through a relay (a provider,
# the institution's), which mostly wants a login and TLS. See deploy/README.md.
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = os.getenv('EMAIL_USE_TLS', '').lower() in ('true', '1')  # STARTTLS, port 587
EMAIL_USE_SSL = os.getenv('EMAIL_USE_SSL', '').lower() in ('true', '1')  # TLS from the start, port 465

# ---- training on a rented GPU (escr_custom/remote) -----------------------
# A training sent to RunPod gets a pod of its own (one GPU, see RUNPOD_MAX_GPU_PRICE) that is
# terminated when the training ends. See deploy/README.md.
#
# Not secret, every service: offers the choice in the training page.
REMOTE_TRAINING = os.getenv('REMOTE_TRAINING', '') == 'runpod'
# the address the pod reaches this server at, e.g. https://escriptorium.example.org
REMOTE_TRAINING_SERVER_URL = os.getenv('REMOTE_TRAINING_SERVER_URL', '').rstrip('/')
# the queue of these trainings (remote/turns.py), known to upstream's
# cleanup_ghost_tasks: it takes a task waiting in any other for lost
REMOTE_TRAINING_QUEUE = 'remote-gpu'
CELERY_TASK_QUEUES = (*CELERY_TASK_QUEUES, Queue(REMOTE_TRAINING_QUEUE, routing_key=REMOTE_TRAINING_QUEUE))
# trainings one user may have queued or running on RunPod at once (the
# remote-training worker's concurrency caps them for everyone)
REMOTE_TRAINING_PER_USER = int(os.getenv('REMOTE_TRAINING_PER_USER', 1))
# a pod is stopped by RunPod itself after this long, whatever happens here
REMOTE_TRAINING_MAX_HOURS = float(os.getenv('REMOTE_TRAINING_MAX_HOURS', 12))
# the pod has this long to download the image and claim its work
REMOTE_TRAINING_START_MINUTES = float(os.getenv('REMOTE_TRAINING_START_MINUTES', 30))
# without word from the pod for this long, the training has failed
REMOTE_TRAINING_SILENCE_MINUTES = float(os.getenv('REMOTE_TRAINING_SILENCE_MINUTES', 15))
# precision on the GPU (Lightning's names, e.g. bf16-mixed); empty keeps
# KRAKEN_TRAINING_PRECISION
REMOTE_TRAINING_PRECISION = os.getenv('REMOTE_TRAINING_PRECISION', '')
# data loading workers on the pod
REMOTE_TRAINING_LOAD_THREADS = int(os.getenv('REMOTE_TRAINING_LOAD_THREADS', 4))

# Secret: only for the remote-training worker and the reaper (runpod.env, see
# deploy/README.md), never for web. Never sent to a pod, a browser or a log.
RUNPOD_API_KEY = os.getenv('RUNPOD_API_KEY', '')


def pod_image(server_image, repository='', prefix='pod-'):
    """The pod image built with a server image (deploy/pod/Dockerfile): the same
    repository (or the one given, e.g. its copy on Docker Hub), its tag
    prefixed with prefix."""
    server_repository, colon, tag = (server_image or '').rpartition(':')
    if not colon or '/' in tag or '@' in server_image:
        return ''  # no tag (or a digest): RUNPOD_IMAGE must be given
    return f'{repository or server_repository}:{prefix}{tag}'


# the pod's image: by default the one built with this deployment's (ESCR_IMAGE)
RUNPOD_IMAGE = os.getenv('RUNPOD_IMAGE', '') or pod_image(os.getenv('ESCR_IMAGE', ''),
                                                          os.getenv('RUNPOD_IMAGE_REPOSITORY', ''))


def cuda13_image(env):
    """RUNPOD_IMAGE_CUDA13 as set, even empty (Blackwell GPUs never rented),
    else the one built with ESCR_IMAGE."""
    if 'RUNPOD_IMAGE_CUDA13' in env:
        return env['RUNPOD_IMAGE_CUDA13'].strip()
    return pod_image(env.get('ESCR_IMAGE', ''), env.get('RUNPOD_IMAGE_REPOSITORY', ''), 'pod-cu130-')


# the pod's image for Blackwell GPUs (RTX 50xx, RTX PRO...), whose kernels only
# PyTorch for CUDA 13 has: on hosts with CUDA 13 or later
RUNPOD_IMAGE_CUDA13 = cuda13_image(os.environ)
# RunPod's id of the registry credential that pulls RUNPOD_IMAGE, if private
RUNPOD_REGISTRY_ID = os.getenv('RUNPOD_REGISTRY_ID', '')
# where the pod may run, tried in this order: SECURE (RunPod's own data
# centers) and/or COMMUNITY (hosts run by others), e.g. "SECURE,COMMUNITY"
RUNPOD_CLOUD = os.getenv('RUNPOD_CLOUD', 'SECURE')
# lowest CUDA version of the pod's host: the pod image's PyTorch is built for
# CUDA 12.6 (deploy/pod/Dockerfile), "" accepts any host
RUNPOD_MIN_CUDA = os.getenv('RUNPOD_MIN_CUDA', '12.6')
RUNPOD_DISK_GB = int(os.getenv('RUNPOD_DISK_GB', 40))
# the GPUs a training may get: every type RunPod rents for at most this many USD
# an hour in the cloud tried, with at least RUNPOD_MIN_GPU_MEMORY GB; the
# user chooses whether the cheapest, a mid-range or the fastest one is tried first
# (remote/gpus.py)
RUNPOD_MAX_GPU_PRICE = float(os.getenv('RUNPOD_MAX_GPU_PRICE', 1))
RUNPOD_MIN_GPU_MEMORY = int(os.getenv('RUNPOD_MIN_GPU_MEMORY', 16))
# names our pods start with; the reaper terminates pods so named that no
# training of this server owns. Give each deployment sharing an account its own.
RUNPOD_POD_PREFIX = os.getenv('RUNPOD_POD_PREFIX', 'escr-train')
