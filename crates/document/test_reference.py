"""Regression tests for reference integrity. No third-party PDFs needed."""

import unittest
from copy import deepcopy

from reference import (
    ACCOUNTING,
    COUNTS,
    EDITIONS,
    PHYSICS,
    check_target,
    validate,
)


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.box = [0.1, 0.1, 0.9, 0.9]
        self.data = {
            "scope": "target-regions",
            "version": "m1b-1",
            "sources": {k: {"sha256": v} for k, v in EDITIONS.items()},
            "pages": [],
        }
        cases = {
            "table": {"rows": [["Amount"], ["(10)"]], "negative": [[1, 0]]},
            "prose": {"text": "A short sentence."},
            "diagram": {"caption_box": self.box, "figure": "1", "caption_start": "Box"},
            "chart": {
                "axes": ["x", "y"],
                "printed_ticks": [[0, 1], [0, 2]],
                "estimated_points": [[0, 0], [1, 2]],
            },
            "equation": {"latex": "x=1"},
            "columns": {
                "order": [
                    [[x, y, x + 0.2, y + 0.1], "line"]
                    for x in (0.1, 0.6)
                    for y in (0.1, 0.3, 0.5, 0.7)
                ]
            },
            "footnote": {"marker": [[0.1, 0.01, 0.2, 0.02], "2"], "text": "2 Note."},
        }
        for kind, n in COUNTS.items():
            for _ in range(n):
                self.data["pages"].append(
                    {
                        "book": ACCOUNTING,
                        "page": len(self.data["pages"]) + 1,
                        "kind": kind,
                        "box": self.box,
                        "review": "visual-ai",
                        **deepcopy(cases[kind]),
                    }
                )

    def test_inventory(self):
        validate(self.data)
        self.data["pages"].pop()
        with self.assertRaisesRegex(ValueError, "counts"):
            validate(self.data)

    def test_development_and_duplicate_pages(self):
        row = self.data["pages"][0]
        row.update(book=PHYSICS, page=64)
        with self.assertRaisesRegex(ValueError, "development"):
            validate(self.data)
        row.update(book=ACCOUNTING, page=2)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            validate(self.data)

    def test_corrupt_targets(self):
        for kind, change in [
            ("table", {"rows": [["10"], ["10", "20"]]}),
            ("table", {"rows": [["Amount"], ["10"]]}),
            ("chart", {"estimated_points": [[1, 3]]}),
            ("equation", {"latex": ""}),
            ("footnote", {"text": "1 Note."}),
            ("diagram", {"caption_box": [0, 0, 1, 1.1]}),
            ("columns", {"order": []}),
            ("prose", {"box": [0, 0, float("nan"), 1]}),
        ]:
            row = next(r for r in self.data["pages"] if r["kind"] == kind)
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                check_target(row | change)


class CandidateTests(unittest.TestCase):
    def test_selection(self):
        from review_packet import ASSIGNMENTS, check_selection

        check_selection(ASSIGNMENTS)
        for n in (104, ASSIGNMENTS[0][2][1], 0):
            changed = deepcopy(ASSIGNMENTS)
            changed[0][2][0] = n
            with self.assertRaises(ValueError):
                check_selection(changed)

    def test_changed_packet(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from review_packet import digest, verify

        with TemporaryDirectory() as folder:
            output = Path(folder)
            image = output / "page.png"
            image.write_bytes(b"original")
            row = {"book": ACCOUNTING, "page": 1, "kind": "table"}
            expected = {"pages": [row | {"image": image.name, "sha256": digest(image)}]}
            (output / "manifest.json").write_text(json.dumps(expected))
            labels = output / "annotations.json"
            labels.write_text(json.dumps([row]))
            verify(output, expected)
            labels.write_text(json.dumps([row | {"page": 2}]))
            with self.assertRaisesRegex(ValueError, "assignment"):
                verify(output, expected)
            labels.write_text(json.dumps([row]))
            image.write_bytes(b"replacement")
            with self.assertRaisesRegex(ValueError, "render"):
                verify(output, expected)

    def test_comparison_modes(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from compare import configurations

        with TemporaryDirectory() as folder:
            root = Path(folder)
            models = root / "models"
            small = models / "PP-FormulaNet_plus-S"
            large = models / "PP-FormulaNet_plus-L"
            small.mkdir(parents=True)
            large.mkdir()
            runs = dict(configurations(models, root / "empty"))
            self.assertEqual(
                set(runs),
                {
                    "native",
                    "tesseract",
                    "mobile",
                    "hybrid",
                    "structure",
                    "paddle",
                    "selective",
                },
            )
            self.assertEqual(runs["mobile"][1], "paddle")
            self.assertEqual(runs["hybrid"][1], "hybrid")
            self.assertEqual(runs["selective"][-1], models)
            self.assertFalse((runs["paddle"][-1] / small.name).exists())
            self.assertTrue((runs["paddle"][-1] / large.name).samefile(large))
