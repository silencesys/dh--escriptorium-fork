from core.models import LineTranscription
from core.search import (
    REGEX_SEARCH_MODE,
    build_highlighted_replacement_psql,
    search_content_psql_regex,
)
from core.tasks import replace_line_transcriptions_text
from core.tests.factory import CoreFactoryTestCase
from reporting.models import TaskReport


class RegexReplacementTestCase(CoreFactoryTestCase):
    def replace(self, content, find, replacement):
        part = self.factory.make_part()
        user = part.document.owner
        trans = LineTranscription.objects.create(
            line=part.lines.create(baseline=[[0, 0], [10, 0]]), content=content,
            transcription=self.factory.make_transcription(document=part.document))

        result = search_content_psql_regex(find, user, 'text-danger', part_id=part.pk).get()
        self.preview = build_highlighted_replacement_psql(
            REGEX_SEARCH_MODE, find, replacement, result.highlighted_content)

        replace_line_transcriptions_text.delay(
            mode=REGEX_SEARCH_MODE, find_terms=find, replace_term=replacement,
            document_pk=part.document.pk, part_pk=part.pk, user_pk=user.pk)
        self.assertEqual(TaskReport.objects.latest('pk').workflow_state, TaskReport.WORKFLOW_STATE_DONE)
        trans.refresh_from_db()
        return trans.content

    def test_match_which_only_postgresql_finds(self):
        # a letter followed by a vowel mark, which is no \\w for Python
        self.assertEqual(self.replace('\u0628\u064e', r'\w', 'x'), 'xx')
        self.assertEqual(self.preview, '<strong class="text-success">x</strong>' * 2)

    def test_anchors(self):
        self.assertEqual(self.replace('foo foo', '^foo', 'bar'), 'bar foo')

    def test_alternatives(self):
        self.assertEqual(self.replace('foo bar', 'foo|bar', 'x'), 'x x')
        self.assertEqual(self.preview, '<strong class="text-success">x</strong> <strong class="text-success">x</strong>')

    def test_groups(self):
        self.assertEqual(self.replace('foo bar', r'(\w+) (\w+)', r'\2 \1'), 'bar foo')
