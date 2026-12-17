"""
A training run as the pages show it: its state, its figures and its curves
(escr_custom/runs/views.py, and a task's page in escr_custom/tasks).

The curves are drawn by the server: a line per series in an SVG stretched over
the plot, and a column per epoch over it for the hover / focus tooltip, as the
My Tasks charts (front/custom/charts.js, training.css).
"""
import math
from datetime import timedelta

from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from reporting.models import TaskReport

from .models import TrainingRun

# no word from a running training for this long: it's probably gone
STALE_AFTER = timedelta(hours=6)

STATES = {
    TrainingRun.RUNNING: ('active', 'loader-circle', _('Training')),
    TrainingRun.DONE: ('finished', 'circle-check', _('Finished')),
    TrainingRun.FAILED: ('failed', 'circle-x', _('Failed')),
    TrainingRun.CANCELED: ('canceled', 'ban', _('Canceled')),
    'lost': ('canceled', 'circle-dashed', _('Stopped responding')),
}
REPORT_STATUS = {
    TaskReport.WORKFLOW_STATE_DONE: TrainingRun.DONE,
    TaskReport.WORKFLOW_STATE_ERROR: TrainingRun.FAILED,
    TaskReport.WORKFLOW_STATE_CANCELED: TrainingRun.CANCELED,
}

# (metric, label, as percent) per chart and kind; at most two series a chart
ACCURACY = {
    'recognition': (('val_accuracy', _('Character accuracy')),
                    ('val_word_accuracy', _('Word accuracy'))),
    'segmentation': (('val_mean_iu', _('Mean IoU')),
                     ('val_bl_f1', _('Baseline F1'))),
}
FALLBACK_ACCURACY = (('val_metric', _('Validation score')),)
LOSS = (('train_loss', _('Training loss')), ('val_loss', _('Validation loss')))


def status_of(run, report=None, now=None):
    """The run's status; a running one whose task ended takes the task's end
    (a canceled task may end without telling us)."""
    if run.status != TrainingRun.RUNNING:
        return run.status
    if report is not None and report.workflow_state in REPORT_STATUS:
        return REPORT_STATUS[report.workflow_state]
    if (now or timezone.now()) - run.updated_at > STALE_AFTER:
        return 'lost'
    return run.status


def metric(entry, key):
    """An epoch's figure; the training loss is the epoch's mean."""
    metrics = entry.get('metrics') or {}
    if key == 'train_loss':
        value = metrics.get('train_loss_epoch', metrics.get('train_loss'))
    else:
        value = metrics.get(key)
    return value if isinstance(value, (int, float)) and math.isfinite(value) else None


def nice(value, up=True):
    """A round number near `value` (1, 2, 2.5 or 5 times a power of ten)."""
    if value <= 0:
        return 0
    power = 10 ** math.floor(math.log10(value))
    for step in ((1, 2, 2.5, 5, 10) if up else (10, 5, 2.5, 2, 1)):
        if (up and step * power >= value) or (not up and step * power <= value):
            return step * power
    return value


def axis(values, percent):
    """(low, high, ticks) for the plot."""
    if percent:
        # zoomed in on high scores, on a floor that keeps the ticks round
        low = next(floor for floor in (0.9, 0.8, 0.6, 0) if floor <= min(values))
        high = 1
        step = (high - low) / 2
    else:
        low, high = 0, nice(max(values) or 1)
        step = high / 2
    ticks = [high - step * n for n in range(3)]
    return low, high, ticks


def tick_label(value, percent):
    if percent:
        return f'{value * 100:.0f}%'
    if value >= 100:
        return f'{value:.0f}'
    return f'{value:.3g}'


def chart(run, entries, series, percent, best_epoch=None):
    """A chart: {series: [{key, label, path, last}], ticks, columns} or None."""
    found = [(key, label, [metric(entry, key) for entry in entries]) for key, label in series]
    found = [(key, label, values) for key, label, values in found if any(v is not None for v in values)]
    if not found:
        return None
    every = [v for _key, _label, values in found for v in values if v is not None]
    low, high, ticks = axis(every, percent)
    span = (high - low) or 1
    count = len(entries)

    def x(n):
        # the middle of the epoch's column
        return (n + 0.5) * 100 / count

    def y(value):
        return max(0, min(100, (value - low) * 100 / span))

    lines = []
    for index, (key, label, values) in enumerate(found):
        path, pen_up = [], True
        for n, value in enumerate(values):
            if value is None:
                pen_up = True
                continue
            path.append(f'{"M" if pen_up else "L"}{x(n):.2f} {100 - y(value):.2f}')
            pen_up = False
        last = next((v for v in reversed(values) if v is not None), None)
        lines.append({'key': key, 'index': index + 1, 'label': label, 'path': ' '.join(path),
                      'single': count == 1, 'last': format_value(last, percent)})
    columns = []
    for n, entry in enumerate(entries):
        points = []
        for index, (key, label, values) in enumerate(found):
            if values[n] is not None:
                points.append({'index': index + 1, 'label': label, 'y': round(y(values[n]), 2),
                               'value': format_value(values[n], percent)})
        top = max((point['y'] for point in points), default=0)
        columns.append({'epoch': entry['epoch'] + 1, 'points': points,
                        'best': best_epoch is not None and entry['epoch'] == best_epoch,
                        # the tooltip goes above the highest point, or below it near the top
                        'top': top, 'high': top > 60})
    return {
        'series': lines,
        'ticks': [tick_label(t, percent) for t in ticks],
        'columns': columns,
        'percent': percent,
        'first_epoch': entries[0]['epoch'] + 1,
        'last_epoch': entries[-1]['epoch'] + 1,
    }


def format_value(value, percent):
    if value is None:
        return None
    if percent:
        return f'{value * 100:.1f}%'
    return f'{value:.4g}'


def run_display(run, report=None, now=None, charts=True):
    now = now or timezone.now()
    status = status_of(run, report, now)
    key, icon, label = STATES[status]
    entries = [e for e in run.epochs if isinstance(e, dict) and isinstance(e.get('epoch'), int)]
    epochs = len(entries)
    end = run.finished_at or (now if status == TrainingRun.RUNNING else run.updated_at)
    duration = max(end - run.started_at, timedelta(0))
    seconds = [e['seconds'] for e in entries if isinstance(e.get('seconds'), (int, float))]
    per_epoch = sum(seconds) / len(seconds) if seconds else (
        duration.total_seconds() / epochs if epochs else None)
    max_epochs = run.max_epochs
    remaining = None
    if status == TrainingRun.RUNNING and max_epochs and per_epoch and epochs < max_epochs:
        remaining = timedelta(seconds=round((max_epochs - epochs) * per_epoch))
    accuracy_series = ACCURACY.get(run.kind, FALLBACK_ACCURACY)
    last = entries[-1] if entries else None
    main_key = accuracy_series[0][0]
    losses = [v for v in (metric(e, 'train_loss') for e in entries) if v is not None]
    best_entry = next((e for e in entries if e['epoch'] == run.best_epoch), None)
    job = run.remote_job
    display = {
        'run': run,
        'name': run.model_name or (run.model.name if run.model else _('Deleted model')),
        'status': status,
        'state': {'key': key, 'icon': icon, 'label': label},
        'active': status == TrainingRun.RUNNING,
        'kind_label': _('Recognition') if run.kind == 'recognition' else (
            _('Segmentation') if run.kind == 'segmentation' else run.kind),
        'where': (f'RunPod · {job.gpu}' if job and job.gpu else 'RunPod') if job else _('This server'),
        'remote': bool(job),
        'epochs': epochs,
        'max_epochs': max_epochs,
        'percent': min(round(epochs * 100 / max_epochs, 1), 100) if max_epochs else None,
        'duration': timedelta(seconds=round(duration.total_seconds())),
        'per_epoch': timedelta(seconds=round(per_epoch)) if per_epoch else None,
        'remaining': remaining,
        'best': format_value(run.best_metric, True) if run.best_metric is not None else None,
        'best_epoch': run.best_epoch + 1 if run.best_epoch is not None else None,
        'best_main': format_value(metric(best_entry, main_key), True) if best_entry else None,
        'last_main': format_value(metric(last, main_key), True) if last else None,
        'main_label': accuracy_series[0][1],
        'loss_last': format_value(losses[-1], False) if losses else None,
        'loss_min': format_value(min(losses), False) if losses else None,
        'lr': last.get('lr') if last else None,
        'samples': (run.train_samples, run.val_samples),
        'settings': settings_display(run.settings),
        'cost': job.cost(now) if job else None,
        'spark': spark(entries, main_key),
    }
    if charts:
        display['accuracy_chart'] = chart(run, entries, accuracy_series, True, run.best_epoch) \
            or chart(run, entries, FALLBACK_ACCURACY, True, run.best_epoch)
        display['loss_chart'] = chart(run, entries, LOSS, False)
        display['table'] = [{
            'epoch': e['epoch'] + 1,
            'best': e['epoch'] == run.best_epoch,
            'values': [format_value(metric(e, k), True) for k, _l in accuracy_series]
            + [format_value(metric(e, k), False) for k, _l in LOSS],
            'lr': e.get('lr'),
            'seconds': timedelta(seconds=round(e['seconds'])) if isinstance(e.get('seconds'), (int, float)) else None,
        } for e in reversed(entries)]
        display['table_heads'] = [label for _k, label in accuracy_series] + [label for _k, label in LOSS]
    return display


def spark(entries, key):
    """The main score per epoch, as bar heights for a list row (last 40)."""
    values = [metric(e, key) for e in entries][-40:]
    return [round(v * 100, 1) if v is not None else 0 for v in values]


LABELS = {
    'max_epochs': _('Epochs at most'), 'min_epochs': _('Epochs at least'),
    'epochs': _('Epochs at most'), 'precision': _('Precision'),
    'freeze_backbone': _('Frozen backbone steps'), 'batch_size': _('Batch size'),
    'lrate': _('Learning rate'), 'lr': _('Learning rate'), 'optimizer': _('Optimizer'),
    'schedule': _('LR schedule'), 'weight_decay': _('Weight decay'), 'momentum': _('Momentum'),
    'augment': _('Augmentation'), 'quit': _('Stops'), 'lag': _('Patience (epochs)'),
    'min_delta': _('Min. improvement'), 'warmup': _('Warmup steps'),
    'normalization': _('Unicode normalization'), 'normalize_whitespace': _('Normalize whitespace'),
    'line_height': _('Line height'), 'pad': _('Padding'),
}


def settings_display(settings):
    """[(label, value)] of what the training was asked for, the model's own
    hyperparameters last (the options and the trainer's limits win)."""
    merged = {}
    for source in ((settings or {}).get('hyperparameters') or {}, (settings or {}).get('options') or {},
                   {k: v for k, v in (settings or {}).items() if k not in ('options', 'hyperparameters')}):
        merged.update({k: v for k, v in source.items() if v not in (None, '')})
    if 'lrate' in merged:
        merged.pop('lr', None)
    if 'max_epochs' in merged:
        merged.pop('epochs', None)
    rows = []
    for key, value in merged.items():
        if isinstance(value, bool):
            value = _('on') if value else _('off')
        elif isinstance(value, float):
            value = f'{value:.4g}'
        elif isinstance(value, (list, dict)):
            continue
        rows.append((LABELS.get(key, key.replace('_', ' ').capitalize()), value))
    return sorted(rows, key=lambda row: str(row[0]))
