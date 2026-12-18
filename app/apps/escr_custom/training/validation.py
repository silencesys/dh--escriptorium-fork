"""
Which images a training holds out for validation.

Upstream holds out a random tenth of the lines for recognition, taken from
every image, so the validation lines come from pages the model trains on, and
its score is better than on a new page. We hold out whole images instead,
for both recognition and segmentation (see hooks.py), picked by a rule:
how many (a tenth by default) and where in the images' order (document, then
page order): blocks at the start, middle and end, spread evenly, or random.
Or the images of another of the user's collections, with their own
transcription layers, as upstream reads a collection: images in both are left
out of training.
"""
import random

from django.db.models import F, Q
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


def collection_lines(pk):
    """A collection's ground truth, as upstream's train_from_collection reads
    it: each image's lines in its own transcription layer, with text."""
    from core.models import LineTranscription, VirtualCollectionItem
    pairs = Q()
    for part, layer in VirtualCollectionItem.objects.filter(collection_id=pk).values_list(
            'document_part_id', 'transcription_layer_id'):
        pairs |= Q(transcription_id=layer, line__document_part_id=part)
    if not pairs:
        return LineTranscription.objects.none()
    return LineTranscription.objects.filter(pairs).exclude(Q(content='') | Q(content=None))


def collection_parts(pk):
    """A collection's images with lines, as upstream's segtrain_from_collection reads them."""
    from core.models import DocumentPart
    return DocumentPart.objects.filter(virtual_collections=pk, lines__isnull=False).distinct()


def describe_collection(pk, held):
    from core.models import VirtualCollection
    name = VirtualCollection.objects.filter(pk=pk).values_list('name', flat=True).first()
    return _('%(held)s images of the collection “%(name)s”') % {'held': held, 'name': name}


def check_collection(user, training, pk, job):
    """Why the collection `pk` can't validate a training on `training`, or None."""
    from core.models import VirtualCollection, VirtualCollectionItem
    if not VirtualCollection.objects.filter(owner=user, pk=pk).exists():
        return _('No such collection of yours.')
    if pk == training.pk:
        return _('Pick another collection than the one the model trains on.')
    held = VirtualCollectionItem.objects.filter(collection_id=pk).values('document_part_id')
    if not VirtualCollectionItem.objects.filter(collection=training).exclude(document_part_id__in=held).exists():
        return _('Every image the model trains on is in that collection: none would be left to train on.')
    found = collection_lines(pk) if job == 'recognition' else collection_parts(pk)
    if not found.exists():
        return _('That collection has no transcribed lines.') if job == 'recognition' \
            else _('That collection has no images with lines.')
    return None


def _lines(qs):
    return list(qs.values('content',
                          baseline=F('line__baseline'),
                          mask=F('line__mask'),
                          image=F('line__document_part__image'),
                          part=F('line__document_part'),
                          document=F('line__document_part__document'),
                          order=F('line__document_part__order')))


def recognition_split(qs, rule):
    """(training lines, validation lines, description, upstream's count of
    lines) of a recognition training's LineTranscription queryset, as
    upstream's ground truth, or None when there are too few images to hold one
    out (or nothing left to validate or to train on)."""
    lines = _lines(qs)
    if rule.get('collection'):
        validating = _lines(collection_lines(rule['collection']))
        held = {line['part'] for line in validating}
        training = [line for line in lines if line['part'] not in held]
        if not validating or not training:
            return None
        return training, validating, describe_collection(rule['collection'], len(held)), len(lines)
    pages = sorted({(line['document'], line['order'], line['part']) for line in lines})
    held = {page[2] for page in pick(pages, rule['pages'], rule['spread'])}
    if not held:
        return None
    return ([line for line in lines if line['part'] not in held],
            [line for line in lines if line['part'] in held],
            describe(len(held), len(pages), rule['spread']), len(lines))


def segmentation_split(qs, rule):
    """(training images, validation images, description, None) of a
    segmentation training's DocumentPart queryset, or None when there are too
    few images with lines to hold one out (or nothing left to validate or to
    train on)."""
    if rule.get('collection'):
        held = set(collection_parts(rule['collection']).values_list('pk', flat=True))
        training = qs.exclude(pk__in=held)
        if not held or not training.exists():
            return None
        from core.models import DocumentPart
        return (training, DocumentPart.objects.filter(pk__in=held).prefetch_related('lines'),
                describe_collection(rule['collection'], len(held)), None)
    pages = sorted(qs.prefetch_related(None).filter(lines__isnull=False).distinct()
                     .values_list('document', 'order', 'pk'))
    held = {page[2] for page in pick(pages, rule['pages'], rule['spread'])}
    if not held:
        return None
    return (qs.exclude(pk__in=held), qs.filter(pk__in=held),
            describe(len(held), len(pages), rule['spread']), None)
