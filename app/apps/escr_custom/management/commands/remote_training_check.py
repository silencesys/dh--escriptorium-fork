from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from escr_custom.remote.gpus import CHOICES, in_order
from escr_custom.remote.runpod import RunPod, RunPodError
from escr_custom.remote.session import clouds, min_cuda, missing_settings


class Command(BaseCommand):
    help = ('Checks the remote training setup of this service: settings, the RunPod key '
            '(without showing it), the GPU types and which are free now, and the pods '
            'it would reap.')

    def handle(self, *args, **options):
        missing = missing_settings()
        for name in ('REMOTE_TRAINING_SERVER_URL', 'RUNPOD_IMAGE', 'RUNPOD_IMAGE_CUDA13',
                     'RUNPOD_REGISTRY_ID', 'RUNPOD_MAX_GPU_PRICE', 'RUNPOD_MIN_GPU_MEMORY',
                     'RUNPOD_CLOUD', 'RUNPOD_MIN_CUDA', 'RUNPOD_DISK_GB', 'RUNPOD_POD_PREFIX',
                     'REMOTE_TRAINING_MAX_HOURS', 'REMOTE_TRAINING_PER_USER'):
            self.stdout.write(f'{name} = {getattr(settings, name, "") or "(not set)"}')
        self.stdout.write(f'RUNPOD_API_KEY = {"(set)" if settings.RUNPOD_API_KEY else "(not set)"}')
        self.stdout.write(f'Host CUDA asked for: {min_cuda() or "any"}')
        self.stdout.write(f'REMOTE_TRAINING offered in the training page: {settings.REMOTE_TRAINING}')
        if settings.REMOTE_TRAINING_SERVER_URL and \
                not settings.REMOTE_TRAINING_SERVER_URL.startswith('https://'):
            self.stdout.write(self.style.WARNING(
                'REMOTE_TRAINING_SERVER_URL is not https: the pod token would travel in clear.'))
        if settings.RUNPOD_IMAGE and ':pod-' not in settings.RUNPOD_IMAGE:
            self.stdout.write(self.style.WARNING(
                'RUNPOD_IMAGE is not a pod image (…:pod-<tag>, deploy/pod): the server image '
                'needs CUDA 13 hosts, which RUNPOD_MIN_CUDA does not ask for.'))
        if missing:
            raise CommandError(f'Missing: {", ".join(missing)}')
        try:
            client = RunPod()
            gpus = {cloud: client.gpus(cloud, settings.RUNPOD_MAX_GPU_PRICE, settings.RUNPOD_MIN_GPU_MEMORY,
                                       blackwell=bool(settings.RUNPOD_IMAGE_CUDA13))
                    for cloud in ('SECURE', 'COMMUNITY')}
            pods = client.list_pods()
        except RunPodError as e:
            raise CommandError(f'RunPod: {e}')
        if not any(gpus[cloud] for cloud in clouds()):
            raise CommandError('RunPod rents no GPU within RUNPOD_MAX_GPU_PRICE and RUNPOD_MIN_GPU_MEMORY '
                               'in RUNPOD_CLOUD.')
        for cloud in ('SECURE', 'COMMUNITY'):
            used = 'tried' if cloud in clouds() else 'not in RUNPOD_CLOUD'
            self.stdout.write(f'{cloud} cloud ({used}), GPUs from the cheapest: ' + (', '.join(
                f"{gpu['name']} ({gpu['memory']} GB, ${gpu['price']:g}/h"
                f"{', CUDA 13 image' if gpu['blackwell'] else ''})" for gpu in gpus[cloud]) or 'none'))
            try:
                stock = {g.get('id'): g for g in client.availability(cloud, min_cuda())}
            except RunPodError as e:
                self.stdout.write(self.style.WARNING(f'{cloud} cloud ({used}): {e}'))
                continue
            self.stdout.write(f'{cloud} cloud ({used}), free now with host CUDA '
                              f'{min_cuda() or "any"}+:')
            for gpu_id in [gpu['id'] for gpu in gpus[cloud]]:
                gpu = stock.get(gpu_id) or {}
                cuda = [c.get('version') for c in gpu.get('cudaVersions') or [] if c.get('available')]
                self.stdout.write(f'  {gpu_id}: {gpu.get("availability", "NONE")}, '
                                  f'host CUDA {", ".join(cuda) or "-"}')
        for choice in CHOICES:
            order = in_order({cloud: gpus[cloud] for cloud in clouds()}, choice)
            self.stdout.write(f'Order tried for "{choice}": ' + ', '.join(
                f"{gpu['name']} ({cloud.lower()}, ${gpu['price']:g}/h)" for cloud, gpu in order))
        ours = [p for p in pods if (p.get('name') or '').startswith(f'{settings.RUNPOD_POD_PREFIX}-')]
        self.stdout.write(f'Pods in the account: {len(pods)}, named like ours: {len(ours)}')
        for pod in ours:
            self.stdout.write(f'  {pod.get("id")} {pod.get("name")} {pod.get("status")}')
        self.stdout.write(self.style.SUCCESS('Remote training is set up.'))
