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

# The main chart per kind, at most two series: a recognition model's learning
# curve as Transkribus draws it, its CER on the validation and on the training
# lines (lower is better: from kraken's character accuracy, and ours on a
# sample of training lines, remote/bundle.py); a segmentation model's scores
# (higher is better).
# (series, scale): scale is 'error' (from 0, lower is better) or 'score'.
MAIN = {
    'recognition': ((('cer', _('Validation')), ('train_cer', _('Training'))), 'error'),
    'segmentation': ((('val_mean_iu', _('Mean IoU')), ('val_bl_f1', _('Baseline F1'))), 'score'),
}
FALLBACK_MAIN = ((('val_metric', _('Validation score')),), 'score')
MAIN_TITLE = {
    'recognition': _('Learning curve (CER)'),
    'segmentation': _('Validation scores'),
}
LONG_LABEL = {
    'cer': _('Character error rate (CER)'),
    'wer': _('Word error rate (WER)'),
}
SHORT_LABEL = {'cer': _('CER'), 'train_cer': _('Training CER'), 'wer': _('WER')}
# the table's columns besides the main chart's and the losses
MORE_COLUMNS = {'recognition': (('wer', _('WER')),)}
# validation first, as in the main chart: each keeps its line in both
LOSS = (('val_loss', _('Validation loss')), ('train_loss', _('Training loss')))
# error rates: the kraken accuracy they are the complement of
ERRORS = {'cer': ('val_accuracy', 'val_metric'), 'wer': ('val_word_accuracy',),
          'train_cer': ('train_accuracy',)}
# figures closer than this (0.5 points) are no change
SAME = 0.005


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
    elif key in ERRORS:
        accuracy = next((metrics[k] for k in ERRORS[key] if isinstance(metrics.get(k), (int, float))), None)
        value = 1 - accuracy if accuracy is not None else None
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


def axis(values, percent, scale='score'):
    """(low, high, ticks) for the plot."""
    if percent and scale == 'error':
        # from 0, up to a round ceiling over the worst epoch
        low = 0
        high = next(top for top in (0.02, 0.05, 0.1, 0.2, 0.25, 0.5, 1) if top >= max(values))
        step = high / 2
    elif percent:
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
        return f'{value * 100:.3g}%'
    if value >= 100:
        return f'{value:.0f}'
    return f'{value:.3g}'


def chart(run, entries, series, percent, best_epoch=None, scale='score'):
    """A chart: {series: [{key, index, label, path, last}], ticks, columns} or
    None. A series' index (its line's style) is its place in `series`, kept when
    another has no figures."""
    found = [(index, key, label, [metric(entry, key) for entry in entries])
             for index, (key, label) in enumerate(series, 1)]
    found = [line for line in found if any(v is not None for v in line[3])]
    if not found:
        return None
    every = [v for *_line, values in found for v in values if v is not None]
    low, high, ticks = axis(every, percent, scale)
    span = (high - low) or 1
    count = len(entries)

    def x(n):
        # the middle of the epoch's column
        return (n + 0.5) * 100 / count

    def y(value):
        return max(0, min(100, (value - low) * 100 / span))

    lines = []
    for index, key, label, values in found:
        path, pen_up = [], True
        for n, value in enumerate(values):
            if value is None:
                pen_up = True
                continue
            path.append(f'{"M" if pen_up else "L"}{x(n):.2f} {100 - y(value):.2f}')
            pen_up = False
        last = next((v for v in reversed(values) if v is not None), None)
        lines.append({'key': key, 'index': index, 'label': label, 'path': ' '.join(path),
                      'single': count == 1, 'last': format_value(last, percent)})
    columns = []
    for n, entry in enumerate(entries):
        points = []
        for index, _key, label, values in found:
            if values[n] is not None:
                points.append({'index': index, 'label': label, 'y': round(y(values[n]), 2),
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
    main_series, scale = MAIN.get(run.kind, FALLBACK_MAIN)
    if entries and all(metric(e, main_series[0][0]) is None for e in entries):
        # a training that reported only kraken's generic score
        main_series, scale = FALLBACK_MAIN
    last = entries[-1] if entries else None
    main_key = main_series[0][0]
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
        'main_label': LONG_LABEL.get(main_key, main_series[0][1]),
        'main_short': SHORT_LABEL.get(main_key, main_series[0][1]),
        'verdict': verdict(entries, main_key, scale == 'error', status == TrainingRun.RUNNING),
        'lower_is_better': scale == 'error',
        'main_title': MAIN_TITLE.get(run.kind, _('Validation')),
        'loss_last': format_value(losses[-1], False) if losses else None,
        'loss_min': format_value(min(losses), False) if losses else None,
        'lr': last.get('lr') if last else None,
        'samples': (run.train_samples, run.val_samples),
        'settings': settings_display(run.settings),
        'cost': job.cost(now) if job else None,
        'spark': spark(entries, main_key, scale),
    }
    if charts:
        display['accuracy_chart'] = chart(run, entries, main_series, True, run.best_epoch, scale)
        display['loss_chart'] = chart(run, entries, LOSS, False)
        columns = [*main_series, *MORE_COLUMNS.get(run.kind, ())]
        display['table'] = [{
            'epoch': e['epoch'] + 1,
            'best': e['epoch'] == run.best_epoch,
            'values': [format_value(metric(e, k), True) for k, _l in columns]
            + [format_value(metric(e, k), False) for k, _l in LOSS],
            'lr': e.get('lr'),
            'seconds': timedelta(seconds=round(e['seconds'])) if isinstance(e.get('seconds'), (int, float)) else None,
        } for e in reversed(entries)]
        display['table_heads'] = [SHORT_LABEL.get(k, label) for k, label in columns] + [label for _k, label in LOSS]
    return display


def points(value):
    return f'{value * 100:.1f}'


def verdict(entries, key, lower_is_better, running):
    """Whether the training still improves, from its main figure (and, for a
    recognition model, its training CER): {level, icon, text} or None."""
    known = [(e, metric(e, key)) for e in entries]
    known = [(e, v) for e, v in known if v is not None]
    if len(known) < 2:
        return None
    sign = 1 if lower_is_better else -1
    best_entry, best = min(known, key=lambda item: sign * item[1])
    last_entry, last = known[-1]
    best_epoch, since = best_entry['epoch'] + 1, last_entry['epoch'] - best_entry['epoch']
    train_best, train_last = metric(best_entry, 'train_cer'), metric(last_entry, 'train_cer')
    if since >= 3 and train_best is not None and train_last is not None \
            and train_last < train_best - SAME and sign * (last - best) > SAME:
        return {'level': 'warning', 'icon': 'triangle-exclamation-point', 'text': _(
            'Signs of overfitting: since epoch %(epoch)s, the training CER fell from %(train_best)s%% to '
            '%(train_last)s%% while the validation CER rose from %(best)s%% to %(last)s%%. The model keeps '
            'epoch %(epoch)s.') % {'epoch': best_epoch, 'train_best': points(train_best),
                                   'train_last': points(train_last), 'best': points(best), 'last': points(last)}}
    if since >= 3:
        text = _('Levelling off: no better epoch for %(count)s epochs, since epoch %(epoch)s. kraken stops '
                 'a training once it stops improving.') if running else _(
            'It stopped improving after epoch %(epoch)s, the one the model keeps.')
        return {'level': 'neutral', 'icon': 'minus', 'text': text % {'count': since, 'epoch': best_epoch}}
    earlier = known[max(0, len(known) - 6)][1]
    gain = sign * (earlier - best)
    if gain <= SAME:
        return None
    span = min(5, len(known) - 1)
    text = _('Improving: epoch %(epoch)s is the best so far, %(gain)s points better than %(span)s epochs '
             'before.') if running else _('It was still improving when it ended: epoch %(epoch)s, its best, '
                                          'was %(gain)s points better than %(span)s epochs before.')
    return {'level': 'good', 'icon': 'trending-down' if lower_is_better else 'trending-up',
            'text': text % {'epoch': best_epoch, 'gain': points(gain), 'span': span}}


def spark(entries, key, scale='score'):
    """The main figure per epoch for a list row (last 40 epochs): an SVG path
    in a 100 x 100 box, on the run page's axis."""
    values = [metric(e, key) for e in entries][-40:]
    known = [v for v in values if v is not None]
    if len(known) < 2:
        return None
    low, high, _ticks = axis(known, True, scale)
    span = (high - low) or 1
    points, pen_up = [], True
    for n, value in enumerate(values):
        if value is None:
            pen_up = True
            continue
        y = 100 - max(0, min(100, (value - low) * 100 / span))
        points.append(f'{"M" if pen_up else "L"}{n * 100 / (len(values) - 1):.1f} {y:.1f}')
        pen_up = False
    return ' '.join(points)


LABELS = {
    'max_epochs': _('Epochs at most'), 'min_epochs': _('Epochs at least'),
    'epochs': _('Epochs at most'), 'precision': _('Precision'),
    'freeze_backbone': _('Frozen backbone steps'), 'batch_size': _('Batch size'),
    'lrate': _('Learning rate'), 'lr': _('Learning rate'), 'optimizer': _('Optimizer'),
    'schedule': _('LR schedule'), 'weight_decay': _('Weight decay'), 'momentum': _('Momentum'),
    'augment': _('Augmentation'), 'quit': _('Stops'), 'lag': _('Patience (epochs)'),
    'warmup': _('Warmup steps'),
    'normalization': _('Unicode normalization'), 'normalize_whitespace': _('Normalize whitespace'),
    'line_height': _('Line height'), 'pad': _('Padding'), 'validation': _('Validated on'),
    'gradient_clip_val': _('Gradient clipping'), 'accumulate_grad_batches': _('Batches per update'),
    'rop_patience': _('LR reduced after (epochs)'), 'rop_factor': _('LR reduced by'),
    'step_size': _('LR step every (epochs)'), 'gamma': _('LR decay factor'),
    'cos_t_max': _('Lowest LR at (epoch)'), 'cos_min_lr': _('Lowest LR'), 'variant': _('Model size'),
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
    if 'max_epochs' in merged or merged.get('epochs') == -1:  # -1: no limit of the config's own
        merged.pop('epochs', None)
    # older runs recorded it, kraken never used it
    merged.pop('min_delta', None)
    if merged.get('quit') == 'fixed':
        merged.pop('lag', None)
    if 'quit' in merged:
        merged['quit'] = _('after its last epoch') if merged['quit'] == 'fixed' else _('when it stops improving')
    if 'validation' in merged:
        # said in words by "Validated on" (a collection by its name, not its number)
        for key in ('validation_collection', 'validation_pages', 'validation_spread'):
            merged.pop(key, None)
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
