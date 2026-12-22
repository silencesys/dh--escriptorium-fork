from unittest.mock import patch

from core.models import Line
from core.tests.factory import CoreFactoryTestCase


class MakeMasksTestCase(CoreFactoryTestCase):
    """Lines can be edited while their masks are calculated."""

    def setUp(self):
        super().setUp()
        self.part = self.factory.make_part()
        self.line = Line.objects.create(document_part=self.part, baseline=[[0, 5], [20, 5]])

    def make_masks(self, edit):
        def calculate(*args, **kwargs):
            edit()
            return [[[0, 0], [20, 0], [20, 9]]]

        with patch('core.models.calculate_polygonal_environment', side_effect=calculate):
            return self.part.make_masks()

    def test_deleted_line_is_not_created_again(self):
        updated = self.make_masks(lambda: Line.objects.filter(pk=self.line.pk).delete())
        self.assertEqual(updated, [])
        self.assertFalse(self.part.lines.exists())

    def test_newer_baseline_is_kept(self):
        baseline = [[0, 7], [20, 7]]
        self.make_masks(lambda: Line.objects.filter(pk=self.line.pk).update(baseline=baseline))
        self.line.refresh_from_db()
        self.assertEqual(self.line.baseline, baseline)
        self.assertEqual(self.line.mask, [[0, 0], [20, 0], [20, 9]])
