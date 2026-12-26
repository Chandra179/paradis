import json
import tempfile
import unittest
from pathlib import Path

from real_pages import ENGINES, PAGES, page_score, report
from score import file_hash


class RealPageTest(unittest.TestCase):
    def test_partial_streams_require_opt_in_and_source_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "real.pdf"
            source.write_bytes(b"stub")
            stream = root / (ENGINES[0] + ".jsonl")
            records = [
                {
                    "source_sha256": file_hash(source),
                    "mode": ENGINES[0],
                    "count": len(PAGES),
                },
                {"load_seconds": 1},
                *[
                    {"index": i, "blocks": [], "seconds": 2, "peak_rss_kib": 4}
                    for i in range(len(PAGES))
                ],
            ]
            stream.write_text("\n".join(map(json.dumps, records)))
            (root / (ENGINES[1] + ".jsonl")).write_text("{}\n")
            with self.assertRaises(ValueError):
                report(root)
            partial = report(root, partial=True)
            self.assertEqual(partial["pending"], list(ENGINES[1:]))
            self.assertEqual(list(partial["engines"]), [ENGINES[0]])
            source.write_bytes(b"other")
            with self.assertRaises(ValueError):
                report(root, partial=True)

    def test_panel_and_tagged_equation(self):
        panel = {"kind": "chart", "bbox": [0.23, 0.37, 0.46, 0.57]}
        self.assertTrue(page_score([panel], 2)["chart_false_alarm"])
        tagged = {
            "kind": "equation",
            "bbox": [0.41, 0.567, 0.875, 0.584],
            "content": "",
        }
        result = page_score([tagged], 4)
        self.assertTrue(result["located_with_number"])
        self.assertFalse(result["located"])
