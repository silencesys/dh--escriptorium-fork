from django.conf import settings
from django.db import models, transaction
from django.utils import timezone


class TrainingRun(models.Model):
    """
    One fit of a model, epoch by epoch: what upstream keeps only for the last
    epoch (OcrModel.training_accuracy), for every epoch, with the loss.

    Recorded for every training, on this server's GPU or on RunPod (see
    escr_custom/runs/recorder.py). A task that trains a model in several parts
    (a combined segmentation model) records a run per part.
    """
    RUNNING = 'running'
    DONE = 'done'
    FAILED = 'failed'
    CANCELED = 'canceled'
    STATUSES = [(s, s) for s in (RUNNING, DONE, FAILED, CANCELED)]
    FINAL = (DONE, FAILED, CANCELED)

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                             on_delete=models.CASCADE, related_name='training_runs')
    model = models.ForeignKey('core.OcrModel', null=True, blank=True, on_delete=models.SET_NULL,
                              related_name='training_runs')
    # kept when the model is deleted
    model_name = models.CharField(max_length=256, blank=True)
    task_id = models.CharField(max_length=64, blank=True, db_index=True)
    part = models.PositiveSmallIntegerField(default=1)
    kind = models.CharField(max_length=16, blank=True)  # recognition / segmentation
    architecture = models.CharField(max_length=64, blank=True)
    remote_job = models.ForeignKey('escr_custom.RemoteTrainingJob', null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='runs')
    status = models.CharField(max_length=16, choices=STATUSES, default=RUNNING, db_index=True)
    message = models.TextField(blank=True)

    started_at = models.DateTimeField(default=timezone.now, db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    max_epochs = models.PositiveIntegerField(null=True, blank=True)
    train_samples = models.PositiveIntegerField(null=True, blank=True)
    val_samples = models.PositiveIntegerField(null=True, blank=True)
    # what the training was asked for: the trainer's limits and our options
    settings = models.JSONField(default=dict, blank=True)
    # [{epoch, at, seconds, lr, metrics: {name: number}}], in order
    epochs = models.JSONField(default=list, blank=True)
    best_epoch = models.PositiveIntegerField(null=True, blank=True)
    best_metric = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ('-started_at',)

    def __str__(self):
        return f'{self.model_name or "?"} ({self.started_at:%Y-%m-%d %H:%M})'

    @property
    def is_final(self):
        return self.status in self.FINAL

    @classmethod
    def add_epoch(cls, pk, epoch, metrics):
        """Records an epoch (once: the same epoch again replaces it)."""
        extra = {key[len('escr_'):]: metrics.pop(key) for key in list(metrics) if key.startswith('escr_')}
        with transaction.atomic():
            run = cls.objects.select_for_update().filter(pk=pk).first()
            if run is None:
                return
            entry = {
                'epoch': int(epoch),
                'at': timezone.now().isoformat(),
                'seconds': extra.get('epoch_seconds'),
                'lr': extra.get('lr'),
                'metrics': metrics,
            }
            run.epochs = [e for e in run.epochs if e.get('epoch') != entry['epoch']] + [entry]
            run.epochs.sort(key=lambda e: e['epoch'])
            for field in ('max_epochs', 'train_samples', 'val_samples'):
                value = extra.get(field)
                if value and value > 0 and value < 2 ** 31:
                    setattr(run, field, int(value))
            score = metrics.get('val_metric')
            if score is not None and (run.best_metric is None or score > run.best_metric):
                run.best_metric, run.best_epoch = score, int(epoch)
            run.save()

    def end(self, status, message=''):
        if self.is_final:
            return
        self.status = status
        self.message = message[:2000]
        self.finished_at = timezone.now()
        self.save(update_fields=['status', 'message', 'finished_at', 'updated_at'])
