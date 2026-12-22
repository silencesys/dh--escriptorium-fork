from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from django.urls import reverse

from core.annotations import _OffsetMap
from core.models import (
    AnnotationTaxonomy,
    Line,
    LineTranscription,
    Script,
    TextAnnotation,
    Transcription,
)
from core.search import REGEX_SEARCH_MODE
from core.tasks import replace_line_transcriptions_text
from core.tests.factory import CoreFactoryTestCase
from imports.parsers import XMLParser
from reporting.models import TaskReport


class OffsetMapTestCase(SimpleTestCase):
    def test_moves_annotated_text(self):
        # [ and ] mark the annotation
        for old, new in (
            ('The [quick] fox', 'The very [quick] fox'),
            ('La bi[b]lioteca', 'La b[b]lioteca'),
            ('The [quick] fox', 'A [quick] box'),
            ('The [quick] fox', 'The [quack] fox'),
            ('The [quick] fox', 'The [12] fox'),
            ('[one] two', 'x [one] two'),
            ('one [two]', 'one [two] x'),
            ('one [two]', 'one []'),
            ('𐌰 [two]', '𐌰𐌱 [two]'),
        ):
            with self.subTest(old=old, new=new):
                def offsets(text):
                    start = len(text.split('[')[0].encode('utf-16-le')) // 2
                    end = len(text.split(']')[0].replace('[', '').encode('utf-16-le')) // 2
                    return start, end
                start, end = offsets(old)
                offset_map = _OffsetMap(*(t.replace('[', '').replace(']', '') for t in (old, new)))
                self.assertEqual((offset_map.start(start), offset_map.end(end)), offsets(new))


class TextAnnotationPositionsTestCase(CoreFactoryTestCase):
    def setUp(self):
        super().setUp()
        self.part = self.factory.make_part()
        self.document = self.part.document
        self.user = self.document.owner
        self.transcription = self.factory.make_transcription(document=self.document)
        self.factory.make_content(self.part, amount=3, transcription=self.transcription)
        self.lines = list(self.part.lines.order_by('order'))
        self.taxonomy = AnnotationTaxonomy.objects.create(
            document=self.document, name='em',
            marker_type=AnnotationTaxonomy.MARKER_TYPE_BG_COLOR)
        self.lts = [LineTranscription.objects.get(line=line, transcription=self.transcription)
                    for line in self.lines]
        for lt, content in zip(self.lts, ('first line', 'The quick fox', 'last line')):
            lt.content = content
            lt.save()
        self.annotation = self.annotate(1, 4, 9)
        self.client.force_login(self.user)

    def annotate(self, line, start, end, end_line=None, transcription=None):
        return TextAnnotation.objects.create(
            part=self.part, taxonomy=self.taxonomy,
            transcription=transcription or self.transcription,
            start_line=self.lines[line], start_offset=start,
            end_line=self.lines[line if end_line is None else end_line], end_offset=end)

    def make_other_layer(self):
        return Transcription.objects.create(document=self.document, name='other')

    def uri(self, name, **kwargs):
        return reverse(f'api:linetranscription-{name}', kwargs={
            'document_pk': self.document.pk, 'part_pk': self.part.pk, **kwargs})

    def edit(self, content, line=1):
        resp = self.client.patch(self.uri('detail', pk=self.lts[line].pk), {'content': content},
                                 content_type='application/json')
        self.assertEqual(resp.status_code, 200, resp.content)

    def assertPosition(self, start, end, annotation=None):
        annotation = annotation or self.annotation
        annotation.refresh_from_db()
        self.assertEqual((annotation.start_offset, annotation.end_offset), (start, end))

    def test_edit(self):
        other_layer = self.annotate(1, 4, 9, transcription=self.make_other_layer())
        two_lines = self.annotate(0, 6, 3, end_line=1)
        self.edit('So, the very quick fox')
        self.assertPosition(13, 18)
        self.assertPosition(4, 9, other_layer)
        self.assertPosition(6, 7, two_lines)

    def test_erased_text(self):
        self.edit('The fox')
        self.assertFalse(TextAnnotation.objects.filter(pk=self.annotation.pk).exists())

    def test_empty_line_keeps_the_annotation(self):
        self.edit('')
        self.assertPosition(4, 9)
        selector = self.annotation.as_w3c()['target']['selector']
        # not in the next line
        self.assertEqual((selector['start'], selector['end']), (10, 10))
        self.edit('The quick fox')
        self.assertPosition(4, 9)

    def test_any_save(self):
        lt = self.lts[1]
        lt.refresh_from_db()
        lt.content = 'A quick fox'
        lt.save()
        self.assertPosition(2, 7)
        lt.content = 'A very quick fox'
        LineTranscription.objects.bulk_update([lt], ['content'])
        self.assertPosition(7, 12)
        # only the edit of a user deletes annotations
        lt.content = 'A fox'
        lt.save()
        self.assertPosition(7, 12)

    def test_bulk_update(self):
        # the client saves the position of the first annotation itself
        other = self.annotate(1, 4, 9)
        data = {'lines': [{'pk': self.lts[1].pk, 'content': 'x The quick fox'}],
                'keep_annotations': [self.annotation.pk]}
        resp = self.client.put(self.uri('bulk-update'), data, content_type='application/json')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertPosition(4, 9)
        self.assertPosition(6, 11, other)

        data['keep_annotations'] = 'all'
        resp = self.client.put(self.uri('bulk-update'), data, content_type='application/json')
        self.assertEqual(resp.status_code, 400)

    def test_copy_layer(self):
        source = self.make_other_layer()
        LineTranscription.objects.create(
            line=self.lines[1], transcription=source, content='A quick fox')
        resp = self.client.post(self.uri('copy'), {
            'source': source.pk, 'target': self.transcription.pk,
        }, content_type='application/json')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertPosition(2, 7)

    def test_find_and_replace(self):
        with patch.object(TaskReport.objects, 'get') as get:
            get.return_value.uri = ''
            replace_line_transcriptions_text(
                REGEX_SEARCH_MODE, 'The', 'Those', document_pk=self.document.pk,
                transcription_pk=self.transcription.pk, user_pk=self.user.pk)
        self.lts[1].refresh_from_db()
        self.assertEqual(self.lts[1].content, 'Those quick fox')
        self.assertPosition(6, 11)

    def test_recognition(self):
        text = 'A quick fox'
        prediction = SimpleNamespace(
            prediction=text, cuts=[[[0, 0], [1, 0], [1, 1]]] * len(text), confidences=[1] * len(text))
        with patch('core.models.RecognitionTaskModel') as recognizer:
            recognizer.load_model.return_value.predict.return_value = [prediction]
            self.part.transcribe(
                SimpleNamespace(name='model', file=SimpleNamespace(path=''), pk=None), self.transcription)
        self.assertPosition(2, 7)

    def test_import_and_missing_text(self):
        parser = SimpleNamespace(transcription=self.transcription, all_line_confidences=[])
        XMLParser.make_transcription(parser, self.lines[1], None, 'A quick fox')
        self.assertPosition(2, 7)
        # only a user's edit deletes annotations
        XMLParser.make_transcription(parser, self.lines[1], None, 'A fox')
        self.assertPosition(2, 7)

    def test_characters_counted_twice_by_the_browser(self):
        self.lts[0].content = '𐌰𐌱'
        self.lts[0].save()
        selector = self.annotation.as_w3c()['target']['selector']
        self.assertEqual((selector['start'], selector['end']), (8, 13))

    def delete_lines(self, *lines):
        resp = self.client.post(
            reverse('api:line-bulk-delete', kwargs={
                'document_pk': self.document.pk, 'part_pk': self.part.pk}),
            {'lines': [self.lines[line].pk for line in lines]}, content_type='application/json')
        self.assertEqual(resp.status_code, 200, resp.content)

    def assertRange(self, annotation, start_line, start, end_line, end):
        annotation.refresh_from_db()
        self.assertEqual(
            (annotation.start_line, annotation.start_offset, annotation.end_line, annotation.end_offset),
            (self.lines[start_line], start, self.lines[end_line], end))

    def test_delete_first_line(self):
        annotation = self.annotate(0, 6, 4, end_line=2)
        self.delete_lines(0)
        self.assertRange(annotation, 1, 0, 2, 4)

    def test_delete_last_line(self):
        annotation = self.annotate(0, 6, 4, end_line=2)
        self.delete_lines(2)
        self.assertRange(annotation, 0, 6, 1, len('The quick fox'))

    def test_delete_several_lines(self):
        annotation = self.annotate(0, 6, 4, end_line=2)
        inside = self.annotate(0, 0, 5)
        self.delete_lines(0, 2)
        self.assertRange(annotation, 1, 0, 1, len('The quick fox'))
        self.assertPosition(4, 9)
        self.assertFalse(TextAnnotation.objects.filter(pk=inside.pk).exists())

    def test_delete_line_without_remaining_text(self):
        annotation = self.annotate(0, 6, 4, end_line=1)
        self.edit('')
        self.delete_lines(0)
        self.assertFalse(TextAnnotation.objects.filter(pk=annotation.pk).exists())

    def test_delete_single_line(self):
        annotation = self.annotate(0, 6, 4, end_line=1)
        resp = self.client.delete(reverse('api:line-detail', kwargs={
            'document_pk': self.document.pk, 'part_pk': self.part.pk, 'pk': self.lines[0].pk}))
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertRange(annotation, 1, 0, 1, 4)

    def test_delete_with_queryset(self):
        annotation = self.annotate(0, 6, 4, end_line=2)
        self.part.lines.filter(pk=self.lines[2].pk).delete()
        self.assertRange(annotation, 0, 6, 1, len('The quick fox'))

    def merge_lines(self, rtl=False):
        self.document.main_script = Script.objects.create(
            name='test', text_direction='horizontal-rl' if rtl else 'horizontal-lr')
        self.document.save()
        self.part.blocks.all().delete()
        for i, line in enumerate(self.part.lines.order_by('order')):
            line.baseline = [[60 * i, 0], [60 * i + 50, 0]]
            line.save()
        resp = self.client.post(
            reverse('api:line-merge', kwargs={'document_pk': self.document.pk, 'part_pk': self.part.pk}),
            {'lines': [line.pk for line in self.lines[1:]]}, content_type='application/json')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.lines.append(Line.objects.get(pk=resp.json()['lines']['created']['pk']))

    def test_merge_lines(self):
        ends_in_first = self.annotate(0, 6, 3, end_line=1)
        across = self.annotate(1, 10, 4, end_line=2)
        in_last = self.annotate(2, 0, 4)
        other_layer = self.annotate(1, 4, 9, transcription=self.make_other_layer())
        self.merge_lines()
        # the new line is 'The quick fox last line'
        self.assertRange(self.annotation, 3, 4, 3, 9)
        self.assertRange(ends_in_first, 0, 6, 3, 3)
        self.assertRange(across, 3, 10, 3, 18)
        self.assertRange(in_last, 3, 14, 3, 18)
        # no text in this layer
        self.assertFalse(TextAnnotation.objects.filter(pk=other_layer.pk).exists())

    def test_merge_lines_right_to_left(self):
        across = self.annotate(1, 10, 4, end_line=2)
        self.merge_lines(rtl=True)
        # the new line is 'last line The quick fox'
        self.assertRange(self.annotation, 3, 14, 3, 19)
        self.assertRange(across, 3, 4, 3, 20)
