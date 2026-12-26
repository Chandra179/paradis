"""Regression cases for evidence-preserving chart/table reconciliation."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from reconcile import audit, reconcile


class ReconcileTests(TestCase):
    def setUp(self):
        self.bar = {
            "category": "Women",
            "series": "20–39",
            "unit": "Percent",
            "value": "−12.5",
        }
        self.chart = {
            "caption": "Figure 3. Change by age",
            "type": "grouped",
            "readings": [self.bar],
        }
        self.table = {
            "page": 7,
            "title": "Change by",
            "lines": [
                (text, [10, y, 90, y + 8])
                for y, text in enumerate(
                    [
                        "age",
                        "Age Sample size Percent (95% confidence interval) Standard error",
                        "Women",
                        "20‒39 . . . 1,500 -12.50 (−14–−11) 1.0",
                        "Men",
                        "20‒39 . . . 1,500 12.5 (11–14) 1.0",
                    ],
                    1,
                )
            ],
        }

    def result(self):
        return reconcile([(2, self.chart)], {"3": [self.table]})[0]["rows"][0]

    def test_compares_sign_and_unit_without_using_value_to_select_row(self):
        row = self.result()
        self.assertEqual(row["status"], "agree")
        self.assertEqual(row["table_row"]["group"], "Women")
        self.assertEqual(row["table_row"]["bounds"], [10, 4, 90, 12])
        self.bar["value"] = "12.5"
        self.assertEqual(self.result()["reason"], "value disagreement")
        self.bar["unit"] = "Dollars"
        self.assertEqual(self.result()["reason"], "unit disagreement")
        self.bar["series"] = "40–59"
        self.assertEqual(self.result()["status"], "unresolved")

    def test_duplicate_evidence_and_caption_mismatch(self):
        self.chart["caption"] = "Figure 3. Change by income"
        self.assertEqual(self.result()["reason"], "caption disagreement")
        self.chart["caption"] = "Figure 3. Change by age"
        self.chart["readings"].append(self.bar)
        self.assertEqual(self.result()["reason"], "reused table cell")
        extra = reconcile([(2, self.chart)], {"3": [self.table, self.table]})
        self.assertEqual(extra[0]["rows"][0]["reason"], "ambiguous figure number")

    def test_unlabelled_subgroup_is_ambiguous(self):
        self.chart["type"] = "single"
        self.bar.update(category="20–39", series=self.chart["caption"])
        self.assertEqual(self.result()["reason"], "ambiguous row")

    def test_matrix_uses_column_labels(self):
        self.table["lines"] = [
            (v, []) for v in ("age", "Age 2023 2021", "Percent", "Women 1.0 12.5")
        ]
        self.bar.update(series="2021", value="12.50")
        self.assertEqual(self.result()["status"], "agree")
        self.bar.update(series="2023")
        self.assertEqual(self.result()["status"], "conflict")
        self.table["lines"].pop(2)
        self.assertEqual(self.result()["reason"], "unit unresolved")

    def test_stale_page_rejected(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "source.pdf").write_bytes(b"fixture")
            (root / "pages").mkdir()
            (root / "pages/00000.json").write_text("{}")
            doc = {
                "config": {
                    "engine": {"mode": "adaptive", "count": 1},
                    "source_sha256": hashlib.sha256(b"fixture").hexdigest(),
                },
                "complete": True,
                "pages": [{"sha256": "stale"}],
            }
            (root / "document.json").write_text(json.dumps(doc))
            with self.assertRaisesRegex(ValueError, "changed input"):
                audit(root)
