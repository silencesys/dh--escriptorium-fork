"""
Which images a training holds out for validation.

Upstream holds out a random tenth of the lines for recognition, taken from
every image, so the validation lines come from pages the model trains on, and
its score is better than on a new page. We hold out whole images instead,
for both recognition and segmentation (see hooks.py), picked by a rule:
how many (a tenth by default) and where in the images' order (document, then
page order): blocks at the start, middle and end, spread evenly, or random.
"""
import random

from django.db.models import F
from django.utils.translation import gettext as _

SPREADS = ['start_mid_end', 'even', 'random']
DEFAULT_RULE = {'pages': None, 'spread': 'start_mid_end'}
SEED = 42


def pick(pages, count, spread):
    """The pages to hold out, of `pages` in order: `count` of them (None: a
    tenth), at least one page always left to train on."""
    n = len(pages)
    if n < 2:
        return []
    count = max(1, round(n / 10)) if count is None else count
    count = min(count, n - 1)
    if spread == 'random':
        index = random.Random(SEED).sample(range(n), count)
    elif spread == 'even':
        index = [n // 2] if count == 1 else [round(i * (n - 1) / (count - 1)) for i in range(count)]
    else:
        base, rest = divmod(count, 3)
        at_start, in_middle, at_end = base + (rest >= 1), base, base + (rest >= 2)
        middle = (n - in_middle) // 2
        index = [*range(at_start), *range(middle, middle + in_middle), *range(n - at_end, n)]
    return [pages[i] for i in sorted(set(index))]


def describe(held, total, spread):
    """For the run's settings."""
    spread = {'start_mid_end': _('start, middle and end'), 'even': _('spread evenly'),
              'random': _('random')}[spread]
    return _('%(held)s of %(total)s images, %(spread)s') % {'held': held, 'total': total, 'spread': spread}


def recognition_split(qs, rule):
    """(training lines, validation lines, description) of a recognition
    training's LineTranscription queryset, as upstream's ground truth, or None
    when there are too few images to hold one out."""
    lines = list(qs.values('content',
                           baseline=F('line__baseline'),
                           mask=F('line__mask'),
                           image=F('line__document_part__image'),
                           part=F('line__document_part'),
                           document=F('line__document_part__document'),
                           order=F('line__document_part__order')))
    pages = sorted({(line['document'], line['order'], line['part']) for line in lines})
    held = {page[2] for page in pick(pages, rule['pages'], rule['spread'])}
    if not held:
        return None
    return ([line for line in lines if line['part'] not in held],
            [line for line in lines if line['part'] in held],
            describe(len(held), len(pages), rule['spread']))


def segmentation_split(qs, rule):
    """(training images, validation images, description) of a segmentation
    training's DocumentPart queryset, or None when there are too few images
    with lines to hold one out."""
    pages = sorted(qs.prefetch_related(None).filter(lines__isnull=False).distinct()
                     .values_list('document', 'order', 'pk'))
    held = {page[2] for page in pick(pages, rule['pages'], rule['spread'])}
    if not held:
        return None
    return (qs.exclude(pk__in=held), qs.filter(pk__in=held),
            describe(len(held), len(pages), rule['spread']))
