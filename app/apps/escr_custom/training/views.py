"""
Training a model on a collection with options: upstream's collection
training endpoints (api/views.py, VirtualCollectionViewSet.train_recognizer
and train_segmenter), plus the options, which travel with upstream's own
task to the worker (see hooks.py).

`target: "runpod"` sends the training to a rented GPU instead: the same task,
queued for our remote-training worker, whose fit runs on a pod of its own
(escr_custom/remote). `gpu` chooses which: "cheapest" (the default), "mid" or
"fastest".
"""
import inspect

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
from core.models import VirtualCollection
from core.permissions import user_can_train

from . import hooks
from .options import (
    ARCHITECTURES,
    NORMALIZATIONS,
    OPTIMIZER_SCHEDULES,
    OPTIMIZERS,
    PRECISIONS,
    RECOGNITION,
    SCHEDULES,
    SEGMENTATION,
    TrainingOptionsSerializer,
    kraken_defaults,
    max_batch_size,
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


def remote_info(user):
    if not remote_offered():
        return {'available': False}
    return {
        'available': True,
        'provider': 'runpod',
        'max_price': settings.RUNPOD_MAX_GPU_PRICE,
        'min_memory': settings.RUNPOD_MIN_GPU_MEMORY,
        'max_hours': settings.REMOTE_TRAINING_MAX_HOURS,
        # what a training on RunPod trains at, unless it chooses
        'precision': settings.REMOTE_TRAINING_PRECISION or settings.KRAKEN_TRAINING_PRECISION,
        'per_user': settings.REMOTE_TRAINING_PER_USER,
        'active': RemoteTrainingJob.objects.filter(user=user)
                                           .exclude(status__in=RemoteTrainingJob.FINAL).count(),
    }


def _trainer_defaults():
    trainer = getattr(tasks.KrakenTrainer, '__wrapped__', tasks.KrakenTrainer)
    params = inspect.signature(trainer.__init__).parameters
    return {name: params[name].default for name in ('min_epochs', 'max_epochs') if name in params}


def _effective_defaults(job, architecture=None):
    """What a training without options uses: kraken's defaults, with what
    upstream's tasks set themselves."""
    train, data = kraken_defaults(job, architecture)
    if job == RECOGNITION:
        # upstream gives the trainer no epoch limits: the trainer's own apply
        trainer = _trainer_defaults()
        epochs = trainer.get('max_epochs')
        min_epochs = trainer.get('min_epochs')
    else:
        # upstream passes the config's limits to the trainer, and stops early
        epochs, min_epochs = train['epochs'], train['min_epochs']
        train = {**train, 'quit': 'early'}
    if job == RECOGNITION:
        # the batch size upstream's task uses: the server's, or the config's
        train = {**train, 'batch_size': tasks.recognition_batch_size(architecture)
                 or train.get('batch_size')}
    return {
        **{k: v for k, v in train.items() if k != 'spec'},
        'epochs': epochs,
        'min_epochs': min_epochs,
        'augment': data.get('augment'),
        'normalization': data.get('normalization'),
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
                'normalization': NORMALIZATIONS,
                'architecture': list(ARCHITECTURES),
                'validation_spread': SPREADS,
                'precision': PRECISIONS,
            },
            'limits': {'batch_size': max_batch_size()},
            'remote': remote_info(request.user),
            'defaults': {
                RECOGNITION: {
                    name: _effective_defaults(RECOGNITION, arch)
                    for name, arch in ARCHITECTURES.items()
                },
                SEGMENTATION: {'blla': _effective_defaults(SEGMENTATION)},
            },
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

        # the options before process(), so nothing is created for a refused request
        options = TrainingOptionsSerializer(
            data=request.data.get('options') or {},
            context={'job': self.job, 'has_base_model': bool(base),
                     'architecture': base and (base.architecture
                                               or tasks.detect_model_architecture(base.file.path)),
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

        serializer.process()
        kwargs = {
            'model_pk': serializer.model.pk,
            'collection_pk': collection.pk,
            'task_group_pk': serializer.task_group.pk,
            'user_pk': request.user.pk,
            hooks.OPTIONS_KWARG: options.validated_data,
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
