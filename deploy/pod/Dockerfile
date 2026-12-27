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
# pushed next to it as :pod-<tag>, and again with CUDA=cu130 as
# :pod-cu130-<tag> for Blackwell GPUs (RUNPOD_IMAGE_CUDA13). By hand:
#
#   docker buildx build --builder default -f deploy/pod/Dockerfile \
#     --build-arg SERVER_IMAGE=ghcr.io/<owner>/<repo>:<tag> -t <repo>:pod-<tag> .
#
# Changing CUDA here? Change RUNPOD_MIN_CUDA's default in
# app/apps/escr_custom/settings.py to match (and CUDA13 in remote/session.py
# for the cu130 build).

ARG SERVER_IMAGE=escriptorium:ci
ARG PYTHON_IMAGE=python:3.12-slim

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

# kraken trains PP-OCR through torch.compile, which builds C and C++ code on the pod
RUN apt-get update -q && \
    apt-get install -y --no-install-recommends g++ && \
    rm -rf /var/lib/apt/lists/*

COPY --from=server /pins /pins
# PyTorch for this CUDA from PyTorch's own index, then the rest from PyPI,
# every version the server's
RUN pip install --no-cache-dir -r /pins/torch.txt \
        --index-url "https://download.pytorch.org/whl/${CUDA}" && \
    pip install --no-cache-dir -c /pins/constraints.txt -r /pins/requirements.txt && \
    pip check

# runner.py where the worker's pods start it (session.RUNNER); bundle.py next
# to it. Neither imports Django.
WORKDIR /usr/src/app/apps/escr_custom/remote
COPY app/apps/escr_custom/remote/runner.py app/apps/escr_custom/remote/bundle.py ./

# a pod is started with: python /usr/src/app/apps/escr_custom/remote/runner.py
CMD ["python", "/usr/src/app/apps/escr_custom/remote/runner.py"]
