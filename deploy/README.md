# Deploying this eScriptorium

This repository is upstream eScriptorium plus our additions, kept apart from
upstream's code:

- `front/custom/` and the rewritten Vue components: the interface;
- `app/apps/escr_custom/`: backend additions (training settings), switched on by
  its settings module, `DJANGO_SETTINGS_MODULE=apps.escr_custom.settings`.

`.github/workflows/image.yml` builds the image with upstream's Dockerfile,
tests our additions inside it and pushes it to `ghcr.io/<owner>/<repo>`.
Each successful build also leaves a `deploy-bundle` artifact with everything
below.

## On the server

1. Get upstream's `docker-compose.yml`, `variables.env_example` and `nginx/`,
   plus `deploy/docker-compose.custom.yml` (or download the `deploy-bundle`).
2. `cp variables.env_example variables.env` and fill it in, as for upstream.
3. Pick the image in `.env`, next to `docker-compose.yml`:

   ```
   ESCR_IMAGE=ghcr.io/<owner>/<repo>:latest
   COMPOSE_FILE=docker-compose.yml:docker-compose.custom.yml
   ```

   (A `sha-xxxxxxx` tag pins one build. The bundle's `.env` already names
   the build it came from. If the package is private, `docker login ghcr.io`
   first.)
4. `docker compose up -d`

Updating is `docker compose pull && docker compose up -d`.

## CPU and memory caps

`docker-compose.custom.yml` caps every service's CPUs and memory, so the
stack can't take the whole server. Each cap has a default and is set in
`.env` as `ESCR_<SERVICE>_CPUS` / `ESCR_<SERVICE>_MEM`:

| Service | Variables | Default |
|---|---|---|
| web | `ESCR_WEB_*` | 2 CPUs, 2g |
| channelserver | `ESCR_CHANNEL_*` | 1, 512m |
| celery-main | `ESCR_MAIN_*` | 4, 6g |
| celery-live | `ESCR_LIVE_*` | 1, 1g |
| celery-low-priority | `ESCR_LOW_*` | 2, 3g |
| celery-gpu (training) | `ESCR_GPU_*` | 4, 8g |
| celery-intensive-inference | `ESCR_INFERENCE_*` | 2, 4g |
| db | `ESCR_DB_*` | 2, 2g |
| redis | `ESCR_REDIS_*` | 0.5, 512m |
| nginx | `ESCR_NGINX_*` | 1, 256m |
| flower | `ESCR_FLOWER_*` | 0.5, 256m |
| mail | `ESCR_MAIL_*` | 0.25, 128m |

Memory caps together (about 28g by default) should stay below the server's
memory, with a few GB left for the system. CPU caps may add up to more than
the server has: each only stops one service from taking every core.

- A service over its memory cap has a process killed: for a worker, the task
  it was running fails. Lower its concurrency with its memory
  (`CELERY_MAIN_CONC`, `CELERY_LIVE_CONC`, `CELERY_LOW_CONC`, 10 each), or
  give it more.
- `celery-gpu` and `celery-intensive-inference` use their CPU cap as their
  thread count too, so give them whole numbers. Training's 4g `/dev/shm`
  counts against its memory.
- `docker stats` shows each service's use against its cap; a new cap takes
  effect with `docker compose up -d`.

## Email

Invitations, password resets, finished exports and quota warnings are sent
by email. The stack's `mail` service delivers them itself, straight to the
recipients' servers on port 25: set `EMAIL_HOST=mail` and
`DJANGO_FROM_EMAIL=noreply@<your domain>` in `variables.env`.

Many networks block outbound port 25 (test it from the server with
`nc -vz -w 10 gmail-smtp-in.l.google.com 25`), and mail from a server
without SPF and reverse DNS is mostly rejected or lands in spam. Then
send through a relay (the institution's, or a provider's) instead, in
`variables.env`:

```
EMAIL_HOST=<the relay's SMTP host>
EMAIL_PORT=587
EMAIL_USE_TLS=true          # or EMAIL_PORT=465 with EMAIL_USE_SSL=true
EMAIL_HOST_USER=<login>
EMAIL_HOST_PASSWORD=<password>
DJANGO_FROM_EMAIL=noreply@<a domain the relay may send for>
```

Then `docker compose up -d`, and send a test:

```
docker compose exec web python manage.py shell -c \
  "from django.core.mail import send_mail; send_mail('Test', 'Test', None, ['<you>'])"
```

The `mail` service is then unused.

## Training on a CPU

Training runs in `celery-gpu`, on the CPU unless `KRAKEN_TRAINING_DEVICE`
says otherwise. Things that help there, all in `variables.env`:

- `KRAKEN_TRAINING_LOAD_THREADS`: data loading workers (e.g. 4–8), so the
  CPU isn't waiting for images;
- `ESCR_GPU_CPUS` in `.env` (see below): training's CPU cap, and its
  thread count with it (`OMP_NUM_THREADS`; upstream limits it to 1 only for
  `celery-main`). Give training most of the cores it can have. The data
  loading workers share that cap: with 4 CPUs, 2 workers leave the rest to
  the model;
- batch size: VGSL recognition trains in batches of 8 here (our best
  results; kraken's default is 1), whatever `KRAKEN_TRAINING_BATCH_SIZE`
  says; `KRAKEN_TRAINING_BATCH_SIZE_VGSL` sizes it otherwise. PP-OCR ignores
  the general setting too and keeps kraken's own batch of 64: its BatchNorm
  layers, warmup and learning rate are made for that, and in batches of one
  it learns far worse. Set `KRAKEN_TRAINING_BATCH_SIZE_PPOCR` only to size it
  otherwise (e.g. 32 if 64 doesn't fit the memory cap).
- learning rate: VGSL recognition lowers it to 0.3 of what it was after 3
  epochs without a tenth fewer errors ("Reduce on plateau"; kraken's default
  keeps it constant). An epoch still near 100% CER doesn't count.

The training page shows these defaults, those of a base model's architecture
included, and sends them with each training: `web`'s environment decides, also
for trainings on RunPod (batch sizes and `REMOTE_TRAINING_PRECISION` set only in
`runpod.env` have no effect on them). The task's page lists what was used.

In the training page, "Faster" (the default on CPU servers) trains for
fewer epochs and stops earlier; fine-tuning a VGSL base model trains only its
last layer at first, which is much cheaper than training from scratch. PP-OCR
only gets the fewer epochs: its schedule is made for a fixed number of them.

## Training on RunPod

The training page can send a training to a rented GPU instead of this
server: one GPU on RunPod (with at least `RUNPOD_MIN_GPU_MEMORY` GB, for at
most `RUNPOD_MAX_GPU_PRICE` an hour, read from RunPod's catalog at each
training), started for that training alone and terminated as soon as it ends. Everything else stays here: the ground truth
is read and the dataset compiled on this server, the model's versions and
progress appear as usual, and the finished model lands in the models list.

The user chooses the GPU: **cheapest** (the lowest price first), **mid-range**
(RTX 3090, A40, RTX A6000...) or **fastest** (RTX 4090, L40...). All three stay
within `RUNPOD_MAX_GPU_PRICE`, and when none of the chosen group is free, the
other GPUs are tried: mid-range goes on to the fast ones, then the slow ones.
The groups are in `remote/gpus.py`; a card RunPod adds counts as slow until it
is listed there. `remote_training_check` prints the order of each choice.

How it works (`app/apps/escr_custom/remote/`):

1. The training is queued for `celery-remote-training`, which runs
   upstream's training task as `celery-gpu` would, except for kraken's
   fit: that is packed (settings, dataset, base model) and handed to a pod.
2. The pod runs the **pod image built with this deployment's**
   (`deploy/pod/Dockerfile`, pushed by CI as `:pod-<tag>` next to each tag
   of the server image): the server's very kraken, dfine-kraken, lightning
   and numpy, and its PyTorch version built for CUDA 12.6, which far more
   RunPod hosts run than the server image's CUDA 13. Blackwell GPUs (RTX
   50xx, RTX PRO), which only a CUDA 13 build can use, get its twin built for
   CUDA 13 instead, `:pod-cu130-<tag>`, on hosts with CUDA 13 or later. It has nothing of the
   server's own (Django, Spark, Java), so it is smaller and starts sooner.
   The worker derives it from `ESCR_IMAGE` (`…:sha-1234567` →
   `…:pod-sha-1234567`); a pod whose packages differ from the server's stops
   at once and says so. Its only process,
   `runner.py`, fetches the work from this server over HTTPS, trains on the
   GPU, and uploads each epoch's checkpoint back.
3. When the training ends (done, failed or canceled), the worker terminates
   the pod and revokes the pod's token.

When RunPod has none of the GPUs free, the worker tries each GPU in each
cloud of `RUNPOD_CLOUD`, then again every minute, for
`REMOTE_TRAINING_START_MINUTES`; only then does the training fail. The admin's
remote training jobs show which GPU each training got.
`python manage.py remote_training_check` (in `remote-training-reaper`) shows
what RunPod has free now.

Some hosts have a GPU that PyTorch cannot use (a broken or too old driver),
whatever `RUNPOD_MIN_CUDA` asked for. Such a pod reports why and is
terminated, and the training gets another GPU, three pods at most. The
reason is in the training's task report.

### Cleanup: three independent safeguards

- **The worker** terminates the pod when its training ends, however it ends
  (canceling in the interface included).
- **The pod ends itself:** it is created with RunPod's restart policy
  `NEVER` + `terminateOnExit`, so the moment `runner.py` exits, RunPod
  terminates the pod. `runner.py` exits when the training ends, when it
  gets no work for 10 minutes, when this server is unreachable for 15
  minutes, or on any error. RunPod also **stops the pod at its deadline**
  (`REMOTE_TRAINING_MAX_HOURS`, default 12) whatever happens here.
- **The reaper** (`remote-training-reaper`, every 2 minutes) terminates any
  pod named `RUNPOD_POD_PREFIX-…` that no running training owns. It also
  ends trainings whose worker died (restart, crash) and retries
  terminations RunPod refused at the time. `manage.py remote_training_reaper`
  runs one pass by hand.

### The API key

The key can start paid machines, so it is kept to two services:

- It lives in **`runpod.env`** (next to `variables.env`), which only
  `celery-remote-training` and `remote-training-reaper` read. **Never put it
  in `variables.env`**: every service reads that file, the web server
  included.
- It is sent only in the `Authorization` header of calls to RunPod's API.
  It is never sent to a pod, stored in the database, logged, or shown in
  the interface or the admin.
- Each pod gets **its own token**, valid only for its own training's
  runner API, and only while that training runs. It cannot reach any other
  API, user or training.

Use a RunPod key restricted to what is needed, if your plan allows it.

### Setting it up

1. In RunPod: create an API key. If the GHCR package is private, also add a
   container registry credential for `ghcr.io` (a GitHub token with
   `read:packages` only) and note its id.
2. `runpod.env`, readable by root only (`chmod 600 runpod.env`):

   ```
   RUNPOD_API_KEY=...
   # if the image is private: the credential id from step 1
   RUNPOD_REGISTRY_ID=...
   ```

3. `variables.env` (not secret, every service):

   ```
   REMOTE_TRAINING=runpod
   # how the pod reaches this server (must be https)
   REMOTE_TRAINING_SERVER_URL=https://escriptorium.example.org
   ```

4. `.env`: the image (`ESCR_IMAGE=ghcr.io/<owner>/<repo>:<tag>`; a
   `sha-xxxxxxx` tag pins a build), from which the pods' `:pod-<tag>` follows;
   if your compose files name the image themselves instead, set
   `RUNPOD_IMAGE=ghcr.io/<owner>/<repo>:pod-<tag>` and
   `RUNPOD_IMAGE_CUDA13=ghcr.io/<owner>/<repo>:pod-cu130-<tag>` in `runpod.env`. To have
   the pods pull the public copy on Docker Hub (see below), also set
   `RUNPOD_IMAGE_REPOSITORY=docker.io/<user>/<repo>` there. Then switch the
   services on:

   ```
   COMPOSE_PROFILES=remote-training
   ```

5. `docker compose up -d`, then check the setup. This calls RunPod
   read-only and doesn't start anything:

   ```
   docker compose exec celery-remote-training python manage.py remote_training_check
   ```

The pod image on Docker Hub: CI also pushes each `:pod-<tag>` to a public
Docker Hub repository when the GitHub repository has the variable
`DOCKERHUB_POD_IMAGE` (`<user>/<repo>`) and the secrets `DOCKERHUB_USERNAME`
and `DOCKERHUB_TOKEN` (an access token with Read & Write). RunPod's hosts pull
from Docker Hub more reliably than from GHCR.

Settings (`variables.env`, except the key and registry in `runpod.env`):

| Setting | Default | |
|---|---|---|
| `REMOTE_TRAINING_MAX_HOURS` | 12 | RunPod stops a pod after this, whatever happens |
| `REMOTE_TRAINING_PER_USER` | 1 | trainings one user may have on RunPod at once; their others wait, then join the queue behind other users' trainings (`remote/turns.py`) |
| `ESCR_REMOTE_PODS` (`.env`) | 2 | pods running at once, for everyone |
| `REMOTE_TRAINING_START_MINUTES` | 30 | time to wait for a free GPU, then again for the pod to start (image pull included) |
| `REMOTE_TRAINING_SILENCE_MINUTES` | 15 | silence from a pod before its training fails |
| `REMOTE_TRAINING_PRECISION` | (server's) | Lightning's precision on the pod, unless the training chooses 32-bit or bf16 in its settings (GPU group). Leave it empty for VGSL recognition: with `bf16-mixed` its LSTM layers ran 6× slower (398 s an epoch against 68 s, RTX 4000 Ada) |
| `REMOTE_TRAINING_LOAD_THREADS` | 4 | data loading workers on the pod |
| `RUNPOD_MAX_GPU_PRICE` | 1 | the most a training's GPU may cost, in USD an hour at RunPod's list price in the cloud tried, whichever GPU the user chooses. Tesla (V100, T4) and AMD GPUs are never rented, and a bf16 training gets no GPU older than Ampere; Blackwell ones (RTX 50xx, RTX PRO) only with `RUNPOD_IMAGE_CUDA13` |
| `RUNPOD_MIN_GPU_MEMORY` | 16 | the least memory of a training's GPU, in GB: with 16 GB large batches may not fit |
| `RUNPOD_CLOUD` | `SECURE` | where pods may run, in order: `SECURE` (RunPod's data centers), `COMMUNITY` (hosts run by others, cheaper, more often free), or `SECURE,COMMUNITY` |
| `RUNPOD_IMAGE` | `ESCR_IMAGE`'s `:pod-<tag>` | the pods' image; must be built with the server's (`deploy/pod`) |
| `RUNPOD_IMAGE_CUDA13` | `ESCR_IMAGE`'s `:pod-cu130-<tag>` | the pods' image on Blackwell GPUs (`deploy/pod` with `CUDA=cu130`), on hosts with CUDA 13 or later; must be built with the server's |
| `RUNPOD_IMAGE_REPOSITORY` | `ESCR_IMAGE`'s repository | where the pods' `:pod-<tag>` is pulled from, e.g. its Docker Hub copy |
| `RUNPOD_MIN_CUDA` | `12.6` | lowest host CUDA: the pod image's PyTorch is built for 12.6; empty accepts any host |
| `RUNPOD_DISK_GB` | 40 | the pod's disk |
| `RUNPOD_POD_PREFIX` | `escr-train` | name of our pods; **unique per deployment** sharing an account, since the reaper terminates unowned pods with this prefix |

Notes:

- A pod needs a few minutes to start (the image is large). The training
  shows as training from the moment it is queued.
- GPU time is counted in the user's GPU minutes, as training here is.
- Restarting `celery-remote-training` fails the trainings it is following;
  the reaper terminates their pods.
- The training's data travels to the pod: the compiled lines for recognition,
  the page images for segmentation. It is sent only to that pod, over
  HTTPS, and deleted from the pod with it.

## When merging upstream

Our backend hooks into a few names in upstream's `core/tasks.py`
(`app/apps/escr_custom/training/hooks.py`). If upstream renames them, the
`Test our additions` step of the build fails and names what changed;
training itself keeps working the upstream way (without the settings) until
the hooks are updated.
