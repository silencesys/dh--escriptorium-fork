# The GPU pod's image, for training on RunPod (app/apps/escr_custom/remote).
#
# The pod unpickles what this deployment's server packed (kraken's and
# D-FINE's training settings), so it needs exactly the server image's kraken,
# dfine-kraken, lightning, numpy...: their versions are read from that image.
# Only PyTorch differs, in its build: the same version for an older CUDA
# (CUDA below), which far more RunPod hosts can run than the server's. And
# none of the server's own packages (Django, Spark, a JVM...): a slim image
# that a pod pulls quickly.
#
# Built by .github/workflows/image.yml from the image it has just built, and
# pushed next to it as :pod-<tag>. By hand:
#
#   docker buildx build --builder default -f deploy/pod/Dockerfile \
#     --build-arg SERVER_IMAGE=ghcr.io/<owner>/<repo>:<tag> -t <repo>:pod-<tag> .
#
# Changing CUDA here? Change RUNPOD_MIN_CUDA's default in
# app/apps/escr_custom/settings.py to match.
#
# Quick to pull: PyTorch and its CUDA libraries are three layers of their own
# (a host downloads and unpacks up to three at once), built from the previous
# pod image's cache (CI), so they stay the very same from one release to the
# next while PyTorch's version does: a host that ran a pod before downloads
# only what changed (kraken and the rest, runner.py). The base image is pinned
# for the same reason; to update it, take the digest of
# `docker buildx imagetools inspect python:3.12-slim`.

ARG SERVER_IMAGE=escriptorium:ci
ARG PYTHON_IMAGE=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# the server's packages, as pins for the pod
FROM ${SERVER_IMAGE} AS server
ARG CUDA=cu126
COPY deploy/pod/pins.py /tmp/pins.py
RUN mkdir /pins && pip list --format=freeze | python /tmp/pins.py "${CUDA}" /pins

FROM ${PYTHON_IMAGE}
ARG CUDA=cu126
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_ROOT_USER_ACTION=ignore \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# PyTorch for this CUDA from PyTorch's own index: first what it depends on,
# split in two layers (the CUDA libraries; cuDNN and Triton), then PyTorch
COPY --from=server /pins/torch.txt /pins/
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --dry-run --ignore-installed --quiet --report /pins/torch.json \
        -r /pins/torch.txt --index-url "https://download.pytorch.org/whl/${CUDA}" && \
    python -c "import json, re; \
        deps = [p['metadata'] for p in json.load(open('/pins/torch.json'))['install']]; \
        pins = lambda pattern: '\\n'.join(d['name'] + '==' + d['version'] for d in deps \
            if re.match(pattern, d['name'].lower())) + '\\n'; \
        open('/pins/cuda.txt', 'w').write(pins(r'nvidia-(?!cudnn)')); \
        open('/pins/cudnn.txt', 'w').write(pins(r'(nvidia-cudnn|triton)'))" && \
    pip install --no-deps -r /pins/cuda.txt --index-url "https://download.pytorch.org/whl/${CUDA}"
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --no-deps -r /pins/cudnn.txt --index-url "https://download.pytorch.org/whl/${CUDA}"
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r /pins/torch.txt --index-url "https://download.pytorch.org/whl/${CUDA}"

# the rest from PyPI, every version the server's
COPY --from=server /pins/requirements.txt /pins/constraints.txt /pins/
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -c /pins/constraints.txt -r /pins/requirements.txt && \
    pip check

# runner.py where the worker's pods start it (session.RUNNER); bundle.py next
# to it. Neither imports Django.
WORKDIR /usr/src/app/apps/escr_custom/remote
COPY app/apps/escr_custom/remote/runner.py app/apps/escr_custom/remote/bundle.py ./

# a pod is started with: python /usr/src/app/apps/escr_custom/remote/runner.py
CMD ["python", "/usr/src/app/apps/escr_custom/remote/runner.py"]
