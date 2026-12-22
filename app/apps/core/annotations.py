"""
Keeps the positions of text annotations when the text of a line changes or a line is deleted.

The offsets come from the browser, which counts UTF-16 code units.
"""
from difflib import SequenceMatcher

from django.apps import apps
from django.db.models import F, Q


def utf16_length(text):
    return len(text.encode('utf-16-le', 'surrogatepass')) // 2


def _utf16_units(text):
    data = text.encode('utf-16-le', 'surrogatepass')
    return [data[i:i + 2] for i in range(0, len(data), 2)]


class _OffsetMap:
    """Maps offsets in the old text of a line to the new one."""

    def __init__(self, old, new):
        old, new = _utf16_units(old), _utf16_units(new)
        self.new_length = len(new)
        self.opcodes = SequenceMatcher(None, old, new, autojunk=False).get_opcodes()

    def start(self, offset):
        """Position of the character after the offset."""
        for tag, i1, i2, j1, j2 in self.opcodes:
            if i1 <= offset < i2:
                return min(j1 + offset - i1, j2)
        return self.new_length

    def end(self, offset):
        """Position after the character before the offset."""
        for tag, i1, i2, j1, j2 in self.opcodes:
            if i1 < offset <= i2:
                return j2 if offset == i2 else min(j1 + offset - i1, j2)
        return self.new_length if offset else 0


def move_text_annotations(line_transcriptions, delete_erased=False, keep=()):
    """
    Adapt the text annotations to the new content of saved line transcriptions.
    LineTranscription.save() and LineTranscription.objects.bulk_update() call it.

    An annotation whose text was erased is only deleted with `delete_erased`, and never
    for a line which is empty now: it keeps its position, as the text may come back.
    The annotations with a pk in `keep` are left alone.
    """
    TextAnnotation = apps.get_model('core', 'TextAnnotation')

    changes = {}
    for lt in line_transcriptions:
        old, lt._saved_content = lt._saved_content, lt.content
        if old and lt.content and old != lt.content:
            changes[(lt.transcription_id, lt.line_id)] = (old, lt.content)
    if not changes:
        return

    lines = {line for _, line in changes}
    annotations = TextAnnotation.objects.filter(
        Q(start_line__in=lines) | Q(end_line__in=lines),
        transcription__in={transcription for transcription, _ in changes},
    ).exclude(pk__in=keep)
    maps = {}
    moved, erased = [], []
    for annotation in annotations:
        start, end = annotation.start_offset, annotation.end_offset
        for attr in ('start', 'end'):
            key = (annotation.transcription_id, getattr(annotation, f'{attr}_line_id'))
            if key not in changes:
                continue
            if key not in maps:
                maps[key] = _OffsetMap(*changes[key])
            if attr == 'start':
                start = maps[key].start(start)
            else:
                end = maps[key].end(end)

        if annotation.start_line_id == annotation.end_line_id and start >= end:
            erased.append(annotation.pk)
        elif (start, end) != (annotation.start_offset, annotation.end_offset):
            annotation.start_offset, annotation.end_offset = start, end
            moved.append(annotation)

    TextAnnotation.objects.bulk_update(moved, ['start_offset', 'end_offset'], batch_size=1000)
    if delete_erased:
        TextAnnotation.objects.filter(pk__in=erased).delete()


def join_text_annotations(line, transcriptions):
    """
    Move the text annotations of joined lines to their place in the new line.

    `transcriptions` come from merge_transcriptions(): for each transcription, the
    offset of the text of each joined line in the text of the new line.
    """
    TextAnnotation = apps.get_model('core', 'TextAnnotation')

    offsets = {(transcription['transcription'], joined): offset
               for transcription in transcriptions
               for joined, offset in transcription['offsets'].items()}
    lines = {joined for _, joined in offsets}
    annotations = list(TextAnnotation.objects.filter(
        Q(start_line__in=lines) | Q(end_line__in=lines)))
    for annotation in annotations:
        for attr in ('start', 'end'):
            key = (annotation.transcription_id, getattr(annotation, f'{attr}_line_id'))
            if key in offsets:
                setattr(annotation, f'{attr}_line_id', line)
                setattr(annotation, f'{attr}_offset',
                        getattr(annotation, f'{attr}_offset') + offsets[key])
        # the text of the joined lines can be in another order than the lines were
        if (annotation.start_line_id == annotation.end_line_id
                and annotation.start_offset > annotation.end_offset):
            annotation.start_offset, annotation.end_offset = (
                annotation.end_offset, annotation.start_offset)

    TextAnnotation.objects.bulk_update(
        annotations, ['start_line', 'start_offset', 'end_line', 'end_offset'], batch_size=1000)


def shorten_text_annotations(deleted_lines):
    """
    Limit the text annotations which start or end in one of the lines to the other lines.
    Line.delete() and the delete() of a queryset of lines call it, because the deletion
    of a line also deletes all annotations which start or end there.
    """
    TextAnnotation = apps.get_model('core', 'TextAnnotation')
    Line = apps.get_model('core', 'Line')
    LineTranscription = apps.get_model('core', 'LineTranscription')

    deleted = set(deleted_lines)
    annotations = list(TextAnnotation.objects.filter(
        Q(start_line__in=deleted) | Q(end_line__in=deleted)
    ).exclude(start_line=F('end_line')))
    if not annotations:
        return

    parts = {annotation.part_id for annotation in annotations}
    lines, position = {}, {}
    for part, line in (Line.objects.filter(document_part__in=parts)
                       .order_by('order', 'pk').values_list('document_part', 'pk')):
        position[line] = len(lines.setdefault(part, []))
        lines[part].append(line)
    contents = {
        (transcription, line): content
        for transcription, line, content in LineTranscription.objects.filter(
            line__document_part__in=parts,
            transcription__in={annotation.transcription_id for annotation in annotations},
        ).exclude(content='').values_list('transcription', 'line', 'content')}

    shortened = []
    for annotation in annotations:
        first, last = sorted((position[annotation.start_line_id], position[annotation.end_line_id]))
        # lines without text can't be the start or the end
        remaining = [line for line in lines[annotation.part_id][first:last + 1]
                     if line not in deleted and (annotation.transcription_id, line) in contents]
        if not remaining:
            continue
        if annotation.start_line_id in deleted:
            annotation.start_line_id, annotation.start_offset = remaining[0], 0
        if annotation.end_line_id in deleted:
            annotation.end_line_id = remaining[-1]
            annotation.end_offset = utf16_length(
                contents[annotation.transcription_id, remaining[-1]])
        shortened.append(annotation)

    TextAnnotation.objects.bulk_update(
        shortened, ['start_line', 'start_offset', 'end_line', 'end_offset'], batch_size=1000)
