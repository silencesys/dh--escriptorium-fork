"""
Lines whose text came from their <Word> elements on a PAGE import made before
escr_custom/page_import.py, though the line has a text of its own, and that
still hold it: trainings learn from those words, not from the corrected line.
It only reads: re-import the PAGE files, or correct the lines, to fix them.

Upstream deletes a zip once imported, so the server keeps only the PAGE files
imported one by one; give the exports you kept (XML or zip) with --document.
"""
import os
import zipfile
from collections import defaultdict

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from escr_custom.page_import import line_text
from lxml import etree

from core.models import Document, DocumentPart, Line, LineTranscription
from imports.models import DocumentImport
from imports.parsers import safe_xml_parser


def words_text(line, nsmap):
    """A line's text as upstream imported it before: its words, when it has any."""
    if not line.findall('Word', nsmap):
        return None
    return ' '.join(e.text or '' for e in line.findall('Word/TextEquiv/Unicode', nsmap))


def xml_files(path):
    """(name, bytes) of each XML file in an XML file or a zip."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            return [(info.filename, archive.read(info)) for info in archive.infolist()
                    if info.filename.lower().endswith('.xml') and '__MACOSX' not in info.filename]
    with open(path, 'rb') as f:
        return [(os.path.basename(path), f.read())]


def differing_lines(content):
    """{imageFilename: {line id: (words text, line text)}} of a PAGE file's
    lines whose words differ from their own text; {} for another file."""
    try:
        root = etree.fromstring(content, safe_xml_parser())
    except etree.XMLSyntaxError:
        return {}
    if etree.QName(root).localname != 'PcGts':
        return {}
    nsmap = root.nsmap
    found = defaultdict(dict)
    for page in root.findall('Page', nsmap):
        for line in page.iterfind('.//TextLine', nsmap):
            own, words = line_text(line, nsmap), words_text(line, nsmap)
            if line.get('id') and own is not None and words is not None and own != words:
                found[page.get('imageFilename')][line.get('id')] = (words, own)
    return found


class Command(BaseCommand):
    help = ('Finds lines still holding the text of their PAGE words instead of their own '
            '(imports made before escr_custom/page_import.py). Read-only.')

    def add_arguments(self, parser):
        parser.add_argument('paths', nargs='*', help='PAGE exports (XML or zip) of --document')
        parser.add_argument('--document', type=int, help='the document the exports were imported into')
        parser.add_argument('--lines', action='store_true', help='list each line found')

    def handle(self, *args, paths=(), document=None, lines=False, **options):
        if paths and not document:
            raise CommandError('Give the document of the exports with --document.')
        sources = []  # (document, file name, bytes)
        if paths:
            doc = Document.objects.filter(pk=document).first()
            if doc is None:
                raise CommandError(f'No document {document}.')
            for path in paths:
                sources += [(doc, name, content) for name, content in xml_files(path)]
        else:
            imports = DocumentImport.objects.select_related('document').exclude(import_file='')
            if document:
                imports = imports.filter(document_id=document)
            for item in imports:
                path = os.path.join(settings.MEDIA_ROOT, item.import_file.name)
                if os.path.isfile(path):
                    sources += [(item.document, name, content) for name, content in xml_files(path)]
            self.stdout.write(f'{len(sources)} XML file(s) still on the server.')

        totals = defaultdict(lambda: [0, 0])  # document: [lines that differ, still the words]
        for doc, name, content in sources:
            for filename, differing in differing_lines(content).items():
                part = DocumentPart.objects.filter(document=doc, original_filename=filename).first()
                if part is None:
                    continue
                ids = dict(Line.objects.filter(document_part=part, external_id__in=list(differing))
                           .values_list('pk', 'external_id'))
                stored = LineTranscription.objects.filter(line_id__in=list(ids)) \
                    .values_list('line_id', 'transcription__name', 'content')
                totals[doc][0] += len(ids)
                stale = set()
                for line_pk, layer, text in stored:
                    words, own = differing[ids[line_pk]]
                    if text == words:
                        stale.add(line_pk)
                        if lines:
                            self.stdout.write(f'  {doc.pk} {filename} {ids[line_pk]} [{layer}]\n'
                                              f'    holds: {words}\n    line:  {own}')
                totals[doc][1] += len(stale)

        for doc, (checked, stale) in totals.items():
            line = (f'Document {doc.pk} "{doc.name}": {stale} of {checked} lines whose words differ '
                    'from the line still hold the words.')
            self.stdout.write(self.style.WARNING(line) if stale else line)
        if not totals:
            self.stdout.write('No imported line has words that differ from its own text.')
