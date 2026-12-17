from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from escr_custom.remote.runpod import GPU_NAME, RunPod, RunPodError
from escr_custom.remote.session import missing_settings


class Command(BaseCommand):
    help = ('Checks the remote training setup of this service: settings, the RunPod key '
            '(without showing it), the GPU type and the pods it would reap.')

    def handle(self, *args, **options):
        missing = missing_settings()
        for name in ('REMOTE_TRAINING_SERVER_URL', 'RUNPOD_IMAGE', 'RUNPOD_REGISTRY_ID',
                     'RUNPOD_CLOUD', 'RUNPOD_MIN_CUDA', 'RUNPOD_DISK_GB', 'RUNPOD_POD_PREFIX',
                     'REMOTE_TRAINING_MAX_HOURS', 'REMOTE_TRAINING_PER_USER'):
            self.stdout.write(f'{name} = {getattr(settings, name, "") or "(not set)"}')
        self.stdout.write(f'RUNPOD_API_KEY = {"(set)" if settings.RUNPOD_API_KEY else "(not set)"}')
        self.stdout.write(f'REMOTE_TRAINING offered in the training page: {settings.REMOTE_TRAINING}')
        if settings.REMOTE_TRAINING_SERVER_URL and \
                not settings.REMOTE_TRAINING_SERVER_URL.startswith('https://'):
            self.stdout.write(self.style.WARNING(
                'REMOTE_TRAINING_SERVER_URL is not https: the pod token would travel in clear.'))
        if missing:
            raise CommandError(f'Missing: {", ".join(missing)}')
        try:
            client = RunPod()
            gpus = [g for g in client.gpu_types() if GPU_NAME in f"{g.get('id')} {g.get('name')}"]
            pods = client.list_pods()
        except RunPodError as e:
            raise CommandError(f'RunPod: {e}')
        if not gpus:
            raise CommandError(f'RunPod lists no {GPU_NAME}.')
        for gpu in gpus:
            self.stdout.write(f'GPU: {gpu.get("id")} ({gpu.get("memory")} GB, '
                              f'secure cloud: {gpu.get("secure")})')
        ours = [p for p in pods if (p.get('name') or '').startswith(f'{settings.RUNPOD_POD_PREFIX}-')]
        self.stdout.write(f'Pods in the account: {len(pods)}, named like ours: {len(ours)}')
        for pod in ours:
            self.stdout.write(f'  {pod.get("id")} {pod.get("name")} {pod.get("status")}')
        self.stdout.write(self.style.SUCCESS('Remote training is set up.'))
