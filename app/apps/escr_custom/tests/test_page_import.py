from types import SimpleNamespace

from django.test import SimpleTestCase
from lxml import etree

from imports.parsers import PagexmlParser, TranskribusPageXmlParser

PAGE = '''<PcGts xmlns="http://schema.primaresearch.org/PAGE/gts/pagecontent/2013-07-15">
<Page imageFilename="p.jpg" imageWidth="100" imageHeight="100"><TextRegion id="r">
  <TextLine id="corrected">
    <Word id="w1"><TextEquiv><Unicode>stale</Unicode></TextEquiv></Word>
    <Word id="w2"><TextEquiv><Unicode>wordſ</Unicode></TextEquiv></Word>
    <TextEquiv><Unicode>the corrected line</Unicode></TextEquiv>
  </TextLine>
  <TextLine id="words-only">
    <Word id="w3"><TextEquiv><Unicode>only</Unicode></TextEquiv></Word>
    <Word id="w4"><TextEquiv><Unicode>words</Unicode></TextEquiv></Word>
  </TextLine>
  <TextLine id="empty-line">
    <Word id="w5"><TextEquiv><Unicode>words</Unicode></TextEquiv></Word>
    <TextEquiv><Unicode></Unicode></TextEquiv>
  </TextLine>
</TextRegion></Page></PcGts>'''


class PageImportTestCase(SimpleTestCase):

    def text_of(self, line_id, parser=PagexmlParser):
        root = etree.fromstring(PAGE)
        line = root.xpath('//*[@id=$id]', id=line_id)[0]
        return parser.get_transcription_content(SimpleNamespace(root=root), line)

    def test_the_lines_own_text_wins_over_its_words(self):
        # as kraken reads it; upstream took the stale words
        self.assertEqual(self.text_of('corrected'), 'the corrected line')
        self.assertEqual(self.text_of('corrected', TranskribusPageXmlParser), 'the corrected line')

    def test_words_stand_in_for_a_line_without_text(self):
        self.assertEqual(self.text_of('words-only'), 'only words')
        self.assertEqual(self.text_of('empty-line'), 'words')
