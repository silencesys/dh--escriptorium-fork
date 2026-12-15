from zipfile import ZipFile

from django.core.files.base import ContentFile
from lxml import etree

from core.models import Line, LineTranscription
from core.tests.factory import CoreFactoryTestCase
from imports.export import PageXMLExporter
from imports.parsers import PagexmlParser
from reporting.models import TaskReport


class PageXMLDummyRegionTestCase(CoreFactoryTestCase):
    """Lines without a region are exported in a dummy region."""

    def setUp(self):
        super().setUp()
        self.part = self.factory.make_part(original_filename='page.png')
        self.document = self.part.document
        self.transcription = self.factory.make_transcription(document=self.document)
        self.line = Line.objects.create(
            document_part=self.part,
            baseline=[[200, 45], [500, 45]],
            mask=[[200, 30], [500, 30], [500, 60], [200, 60]])
        LineTranscription.objects.create(
            line=self.line, transcription=self.transcription, content='orphan')
        self.report = TaskReport.objects.create(
            user=self.document.owner, document=self.document, label='test')

    def export(self):
        exporter = PageXMLExporter(
            [self.part.pk], ['Orphan'], False, False,
            self.document.owner, self.document, self.report, self.transcription)
        exporter.render()
        with ZipFile(exporter.filepath) as archive:
            name = next(name for name in archive.namelist() if name != 'METS.xml')
            return etree.fromstring(archive.read(name))

    def test_region_covers_the_page(self):
        root = self.export()
        region, = root.findall('Page/TextRegion', root.nsmap)
        self.assertEqual(region.get('id'), 'eSc_dummyblock_')
        self.assertEqual([etree.QName(child).localname for child in region], ['Coords', 'TextLine'])
        right, bottom = self.part.image.width - 1, self.part.image.height - 1
        self.assertEqual(region[0].get('points'), f'0,0 {right},0 {right},{bottom} 0,{bottom}')

    def test_import_does_not_create_the_region(self):
        root = self.export()
        self.line.delete()
        parser = PagexmlParser(self.document, ContentFile(b'', name='page.xml'), self.report, xml_root=root)
        list(parser.parse())
        self.assertEqual(self.part.blocks.count(), 0)
        line = self.part.lines.get()
        self.assertIsNone(line.block)
        self.assertEqual(line.transcriptions.get().content, 'orphan')
