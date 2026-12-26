"""Ensure the tuning replay cannot inflate hits or hide missing predictions."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from paddle_matrix import extra_ink, financial_text, ink_metrics, load, match_page
from PIL import Image


class MatrixTests(TestCase):
    def test_split_lines_can_cover_ink_without_matching_box(self):
        mask = Image.new("L", (12, 10), 255)
        targets = {"eq": [0, 0, 10, 10]}
        boxes = [[0, 0, 10, 5], [0, 5, 10, 10]]
        self.assertFalse(match_page(targets, boxes))
        self.assertEqual(ink_metrics(mask, targets, boxes), {"eq": 1})
        self.assertEqual(ink_metrics(mask, targets, boxes[:1]), {"eq": 0.5})
        self.assertEqual(extra_ink(mask, targets["eq"], [0, 0, 12, 10]), 20)

    def test_currency_keeps_internal_separator(self):
        self.assertEqual(financial_text(r"\$12,000\times2\%"), "$12,000×2%")
        self.assertNotEqual(financial_text(r"\$12.000\times2\%"), "$12,000×2%")

    def test_no_double_credit(self):
        box = [0, 0, 10, 10]
        self.assertEqual(len(match_page({"a": box, "b": box}, [box])), 1)

    def test_reject_incomplete_or_duplicate_predictions(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "trial.jsonl"
            row = (
                json.dumps({"model": "M", "dpi": 216, "key": "k", "seconds": 1}) + "\n"
            )
            expected = {(216, "k", False)}
            for data in ("", row * 2):
                path.write_text(data)
                with self.assertRaises(ValueError):
                    load(path, "M", expected, False)
