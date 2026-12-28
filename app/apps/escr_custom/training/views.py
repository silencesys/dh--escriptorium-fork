"""
Training a model on a collection with options: upstream's collection
training endpoints (api/views.py, VirtualCollectionViewSet.train_recognizer
and train_segmenter), plus the options, which travel with upstream's own
task to the worker (see hooks.py), together with the defaults the form showed
for what was left out.

`target: "runpod"` sends the training to a rented GPU instead: the same task,
queued for our remote-training worker, whose fit runs on a pod of its own
(escr_custom/remote). `gpu` chooses which: "cheapest" (the default), "mid" or
"fastest".
"""
from django.conf import settings
from django.shortcuts import get_object_or_404
from escr_custom.remote import turns
from escr_custom.remote.gpus import CHEAPEST, CHOICES
from escr_custom.remote.models import RemoteTrainingJob
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.serializers import CollectionRecognizeSerializer, CollectionSegmentSerializer
from core import tasks
from core.models import OcrModel, VirtualCollection
from core.permissions import user_can_train

from . import hooks
from .options import (
    ARCHITECTURES,
    NORMALIZATIONS,
    OPTIMIZER_IGNORES,
    OPTIMIZER_SCHEDULES,
    OPTIMIZERS,
    PRECISIONS,
    RECOGNITION,
    SCHEDULES,
    SEGMENTATION,
    VARIANTS,
    TrainingOptionsSerializer,
    base_architectures,
    effective_defaults,
    max_batch_size,
    shared_defaults,
    short_name,
    with_defaults,
)
from .validation import SPREADS, check_collection

JOBS = {
    RECOGNITION: (CollectionRecognizeSerializer, 'train_from_collection'),
    SEGMENTATION: (CollectionSegmentSerializer, 'segtrain_from_collection'),
}


def remote_offered():
    """Whether the training page may offer RunPod (the worker has the key)."""
    return bool(settings.REMOTE_TRAINING and settings.REMOTE_TRAINING_SERVER_URL
                and hooks.available())


def remote_precision():
    """What a training on RunPod trains at, unless it chooses."""
    return settings.REMOTE_TRAINING_PRECISION or settings.KRAKEN_TRAINING_PRECISION


def remote_info(user):
    if not remote_offered():
        return {'available': False}
    return {
        'available': True,
        'provider': 'runpod',
        'max_price': settings.RUNPOD_MAX_GPU_PRICE,
        'min_memory': settings.RUNPOD_MIN_GPU_MEMORY,
        'max_hours': settings.REMOTE_TRAINING_MAX_HOURS,
        'precision': remote_precision(),
        'per_user': settings.REMOTE_TRAINING_PER_USER,
        'active': RemoteTrainingJob.objects.filter(user=user)
                                           .exclude(status__in=RemoteTrainingJob.FINAL).count(),
    }


class TrainingInfoView(APIView):
    """What can be set, and the defaults a training without options uses."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({
            'available': hooks.available(),
            'device': getattr(settings, 'KRAKEN_TRAINING_DEVICE', 'cpu'),
            'choices': {
                'schedule': SCHEDULES,
                'optimizer': OPTIMIZERS,
                'optimizer_schedules': OPTIMIZER_SCHEDULES,
                'optimizer_ignores': OPTIMIZER_IGNORES,
                'normalization': NORMALIZATIONS,
                'architecture': list(ARCHITECTURES),
                'validation_spread': SPREADS,
                'precision': PRECISIONS,
            },
            'limits': {'batch_size': max_batch_size()},
            'remote': remote_info(request.user),
            'defaults': {
                RECOGNITION: {
                    'vgsl': effective_defaults(RECOGNITION, ARCHITECTURES['vgsl']),
                    'ppocrv6': {
                        **effective_defaults(RECOGNITION, ARCHITECTURES['ppocrv6']),
                        'variants': {
                            variant: effective_defaults(RECOGNITION, ARCHITECTURES['ppocrv6'], variant=variant)
                            for variant in VARIANTS
                        },
                    },
                },
                SEGMENTATION: {'blla': effective_defaults(SEGMENTATION)},
            },
        })


class BaseModelTrainingView(APIView):
    """The defaults of a training that starts from a model: its architecture's."""
    permission_classes = [IsAuthenticated]

    def get(self, request, pk=None):
        model = get_object_or_404(OcrModel.objects.for_user_read(request.user).with_file(), pk=pk)
        job = RECOGNITION if model.job == OcrModel.MODEL_JOB_RECOGNIZE else SEGMENTATION
        architectures = base_architectures(job, model.file.path)
        return Response({
            'architectures': [short_name(job, architecture) for architecture in architectures],
            'defaults': shared_defaults(job, architectures),
        })


class CollectionTrainingView(APIView):
    permission_classes = [IsAuthenticated]
    job = RECOGNITION

    def post(self, request, pk=None):
        if not user_can_train(request.user):
            raise PermissionDenied('You are not allowed to train models.')
        if not hooks.available():
            return Response({'options': ['Training options are not available on this server.']},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        collection = get_object_or_404(VirtualCollection.objects.filter(owner=request.user), pk=pk)
        data = {k: v for k, v in request.data.items() if k not in ('options', 'target', 'gpu')}

        serializer_class, task_name = JOBS[self.job]
        serializer = serializer_class(data=data, context={'request': request, 'collection': collection})
        serializer.is_valid(raise_exception=True)
        base = serializer.validated_data.get('model')
        architectures = base_architectures(self.job, base.file.path) if base else [None]

        # the options before process(), so nothing is created for a refused request
        options = TrainingOptionsSerializer(
            data=request.data.get('options') or {},
            context={'job': self.job, 'has_base_model': bool(base),
                     'architecture': architectures[0],
                     'on_gpu': request.data.get('target') == 'runpod'},
        )
        if not options.is_valid():
            return Response({'options': options.errors}, status=status.HTTP_400_BAD_REQUEST)
        if 'validation_collection' in options.validated_data:
            error = check_collection(request.user, collection,
                                     options.validated_data['validation_collection'], self.job)
            if error:
                return Response({'options': {'validation_collection': [error]}},
                                status=status.HTTP_400_BAD_REQUEST)

        target = request.data.get('target') or 'server'
        if target not in ('server', 'runpod'):
            return Response({'target': ['Either "server" or "runpod".']},
                            status=status.HTTP_400_BAD_REQUEST)
        if target == 'runpod':
            if not remote_offered():
                return Response({'target': ['Training on RunPod is not set up on this server.']},
                                status=status.HTTP_400_BAD_REQUEST)
            gpu = request.data.get('gpu') or CHEAPEST
            if gpu not in CHOICES:
                return Response({'target': [f'The GPU is one of: {", ".join(CHOICES)}.']},
                                status=status.HTTP_400_BAD_REQUEST)

        if not base:
            architectures = [ARCHITECTURES.get(options.validated_data.get('architecture'))]
        training_options = with_defaults(self.job, architectures, options.validated_data)
        if target == 'runpod':
            training_options.setdefault('precision', remote_precision())

        serializer.process()
        kwargs = {
            'model_pk': serializer.model.pk,
            'collection_pk': collection.pk,
            'task_group_pk': serializer.task_group.pk,
            'user_pk': request.user.pk,
            hooks.OPTIONS_KWARG: training_options,
        }
        if target == 'runpod':
            # it waits its user's turn (remote/turns.py), sent now if it is theirs
            job = RemoteTrainingJob.objects.create(user=request.user, model=serializer.model,
                                                   status=RemoteTrainingJob.WAITING)
            turns.hold(job, task_name, {**kwargs, hooks.REMOTE_KWARG: {'job': job.pk, 'gpu': gpu}})
            waiting = job.pk not in turns.try_send_next(request.user.pk)
            return Response({'status': 'training waiting' if waiting else 'training queued',
                             'waiting': waiting, 'model_id': serializer.model.pk, 'target': target})
        getattr(tasks, task_name).delay(**kwargs)
        return Response({'status': 'training queued', 'model_id': serializer.model.pk,
                         'target': target})
