"""
A line's text in PAGE XML, read the way kraken reads it.

Upstream's PAGE import (imports.parsers.PagexmlParser) takes a line's text
from its <Word> elements whenever it has any. kraken, and so ketos and the
models trained with it, reads the line's own first TextEquiv. Exports such as
Transkribus's can keep stale words next to the corrected line, which upstream
then imports instead of the line. Here the line's own text wins; the words
only stand in for a line without text of its own.
"""
import logging

logger = logging.getLogger(__name__)


def line_text(lineTag, nsmap):
    """The text of the line's own first TextEquiv, or None without one."""
    equiv = lineTag.find('TextEquiv', nsmap)
    if equiv is None:
        return None
    text = ''.join(u.text or '' for u in equiv.findall('.//Unicode', nsmap))
    return text if text.strip() else None


def install():
    from imports.parsers import PagexmlParser
    original = getattr(PagexmlParser, 'get_transcription_content', None)
    if original is None:
        logger.error('Upstream renamed PagexmlParser.get_transcription_content: '
                     'PAGE lines are imported the upstream way. Update escr_custom/page_import.py.')
        return
    if hasattr(original, '__wrapped__'):
        return

    def get_transcription_content(self, lineTag):
        text = line_text(lineTag, self.root.nsmap)
        return text if text is not None else original(self, lineTag)

    get_transcription_content.__wrapped__ = original
    PagexmlParser.get_transcription_content = get_transcription_content
