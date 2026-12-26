"""Guard the reserve pilot against page leakage and changed labels."""

import tempfile
import unittest
from pathlib import Path

from fresh import RESERVE, save
from reserve import verify_packet, verify_selection


class ReserveTests(unittest.TestCase):
    def test_reuse_is_book_specific_and_order_is_fixed(self):
        rows = [
            {"book": book, "page": n} for book, pages in RESERVE.items() for n in pages
        ]
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "reference.json"
            save(ref, {"pages": []})
            verify_selection(rows, ref)
            with self.assertRaisesRegex(ValueError, "page map"):
                verify_selection(rows[::-1], ref)
            save(ref, {"pages": rows[:1]})
            with self.assertRaisesRegex(ValueError, "previously sampled"):
                verify_selection(rows, ref)

    def test_reject_changed_labels_before_reading_pdfs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            save(root / "labels.json", {"pages": []})
            with self.assertRaisesRegex(ValueError, "changed pilot labels"):
                verify_packet(root, root)

    def test_duplicate_table_is_audited_without_picking_best_text(self):
        from unittest.mock import patch

        from reserve import audit_run

        rect = [0.1, 0.2, 0.8, 0.9]
        target = {
            "book": "example",
            "page": 1,
            "kind": "table",
            "box": rect,
            "rows": [["600"]],
        }
        first = {
            "kind": "table",
            "method": "native",
            "bbox": rect,
            "content": [["6000"]],
            "review": True,
        }
        other = dict(
            first, method="specialist", bbox=[0.1, 0.2, 0.78, 0.9], content=[["600"]]
        )
        with patch(
            "reserve.read_page",
            return_value={"blocks": [first, other], "decisions": []},
        ):
            audit = audit_run(None, None, [target])["table_candidates"]
        self.assertEqual(
            [(item["scored"], item["correct"]) for item in audit],
            [(True, 0), (False, 1)],
        )
