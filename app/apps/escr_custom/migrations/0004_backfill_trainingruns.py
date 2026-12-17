"""
Training runs for the trainings sent to RunPod before runs were recorded: the
epochs their pods reported (RemoteTrainingJob.events) are all there. Trainings
on the server's own GPU kept only their last accuracy, so they have none.
"""
from django.db import migrations

STATUS = {'done': 'done', 'failed': 'failed', 'canceled': 'canceled'}


def backfill(apps, schema_editor):
    Job = apps.get_model('escr_custom', 'RemoteTrainingJob')
    Run = apps.get_model('escr_custom', 'TrainingRun')
    done = set(Run.objects.exclude(remote_job=None).values_list('remote_job_id', flat=True))
    for job in Job.objects.exclude(pk__in=done).select_related('model').iterator():
        events = [e for e in (job.events or []) if isinstance(e, dict) and isinstance(e.get('epoch'), int)]
        if not events:
            continue
        epochs, best = [], None
        for event in sorted(events, key=lambda e: e['epoch']):
            metrics = {k: v for k, v in (event.get('metrics') or {}).items()
                       if isinstance(v, (int, float)) and not isinstance(v, bool)}
            extra = {k[len('escr_'):]: metrics.pop(k) for k in list(metrics) if k.startswith('escr_')}
            epochs.append({'epoch': event['epoch'], 'at': None, 'seconds': extra.get('epoch_seconds'),
                           'lr': extra.get('lr'), 'metrics': metrics})
            score = metrics.get('val_metric')
            if score is not None and (best is None or score > best[1]):
                best = (event['epoch'], score)
        bundle = job.bundle or {}
        max_epochs = bundle.get('max_epochs')
        Run.objects.create(
            user_id=job.user_id,
            model_id=job.model_id,
            model_name=job.model.name if job.model else '',
            task_id=job.task_id or '',
            kind=bundle.get('kind') or '',
            remote_job=job,
            status=STATUS.get(job.status, 'running'),
            message=job.message if job.status == 'failed' else '',
            started_at=job.started_at or job.pod_requested_at or job.created_at,
            finished_at=job.finished_at,
            max_epochs=max_epochs if isinstance(max_epochs, int) and max_epochs > 0 else None,
            epochs=epochs,
            best_epoch=best[0] if best else None,
            best_metric=best[1] if best else None,
        )


class Migration(migrations.Migration):

    dependencies = [
        ('escr_custom', '0003_trainingrun'),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
