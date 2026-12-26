"""Keep chart labels aligned and fail closed on ambiguous trace geometry."""

from types import SimpleNamespace
from unittest import TestCase

from coverage_trial import ordered, score_values, vector_estimates


class CoverageTests(TestCase):
    def test_stack_order_and_missing_label(self):
        words = [
            {"value": s, "box": [x, y, x + 1, y + 1]}
            for s, x, y in [("1", 3, 1), ("2", 3, 4), ("4", 9, 5), ("3", 9, 1)]
        ]
        self.assertEqual(ordered(words, "stack", 2), ["2", "1", "4", "3"])
        self.assertEqual(score_values(["1", "2"], ["1"]), 0)
        self.assertEqual(score_values(["4.99"], ["14.99"]), 0)
        self.assertEqual(score_values(["5.6", "5.6"], ["5.6", "5.5"]), 1)

    def test_conflicting_strokes(self):
        lines = [
            {"width": 0, "height": h, "bottom": 100, "x0": x, "stroking_color": None}
            for h, x in [(100, 0), (4, 50)]
        ]
        for y in (10, 40):
            lines.append(
                {"width": 100, "pts": [(0, y), (100, y)], "stroking_color": (1, 0, 0)}
            )
        page = SimpleNamespace(crop=lambda _: SimpleNamespace(lines=lines))
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            vector_estimates(page, [0, 0, 100, 100], 50)
