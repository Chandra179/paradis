"""Decoys for the financial report placement diagnostic."""

from unittest import TestCase

from retry_trial import score_report


class ReportTests(TestCase):
    def scores(self, *grids):
        label = {"year": 2025, "rows": {"Coin": ["12", "10"]}}
        page = {
            "blocks": [
                {"kind": "text", "content": "Coin 12 10"},
                *({"kind": "table", "content": grid} for grid in grids),
            ]
        }
        results = score_report(page, label)
        self.assertTrue(all(item["token"] for item in results))
        return [item["placed"] for item in results]

    def test_year_order_and_name(self):
        self.assertEqual(
            self.scores([["", "2024", "2025"], ["Coin", "10", "12"]]), [True, True]
        )
        self.assertEqual(
            self.scores([["", "2024", "2025"], ["Coin", "12", "10"]]), [False, False]
        )
        self.assertEqual(
            self.scores([["", "2025", "2024"], ["Other", "12", "10"]]), [False, False]
        )

    def test_collapsed_or_ambiguous_grid(self):
        self.assertEqual(
            self.scores([["", "2025", "2024"], ["Coin 12 10\nCash 3 4", None, None]]),
            [False, False],
        )
        grid = [["", "2025", "2024"], ["Coin", "12", "10"]]
        self.assertEqual(self.scores(grid, grid), [False, False])
