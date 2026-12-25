"""Known positives, omissions and corrupt extraction cases for the M1b scorer."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from score import aggregate, read_page, score_target, summarize

BOX = [0, 0, 1, 1]


def target(kind, **fields):
    return {"kind": kind, "book": "fixture", "page": 1, "box": BOX, **fields}


def block(kind, content, box=BOX, review=False, **fields):
    return {"kind": kind, "content": content, "bbox": box, "review": review, **fields}


class ScoringTests(unittest.TestCase):
    def test_aggregate_lines_and_count_missing_characters(self):
        ref = target("prose", text="one\ntwo")
        lines = [
            block("text", "one", [0, 0, 1, 0.4]),
            block("text", "two", [0, 0.6, 1, 1]),
        ]
        self.assertEqual(score_target(ref, lines)["edits"], 0)
        self.assertEqual(score_target(ref, lines[:1])["edits"], 7)
        lines[1]["content"] = "too"
        self.assertEqual(score_target(ref, lines)["edits"], 1)

    def test_iou_threshold_and_no_answer_selection(self):
        ref = target("equation", latex="x_1")
        good = block("equation", "x_1.", [0, 0, 0.75, 1])
        self.assertEqual(score_target(ref, [good])["correct"], 1)
        self.assertEqual(
            score_target(ref, [good, block("equation", "x1")])["correct"], 0
        )
        good["bbox"][2] = 0.74999
        miss = score_target(ref, [good])
        self.assertEqual(miss["missed"], 1)
        self.assertEqual(miss["below_threshold"]["block"], 0)
        self.assertEqual(miss["accepted"], 0)
        self.assertEqual(miss["correct"], 0)
        self.assertEqual(miss["actual"], "")

    def test_review_never_counts_as_accepted(self):
        r = score_target(
            target("equation", latex="f(x)"), [block("equation", "f (x)", review=True)]
        )
        self.assertEqual((r["correct"], r["review"], r["accepted"]), (1, 1, 0))
        _, tests = summarize([r])
        self.assertEqual(tests["equation_coverage"]["status"], "fail")

    def test_column_inversion_missing_and_reuse(self):
        boxes = [[0, y, 1, y + 0.1] for y in (0, 0.3, 0.6)]
        ref = target("columns", order=[[b, "a"] for b in boxes])
        lines = [block("text", "a", b) for b in boxes]
        r = score_target(ref, [lines[1], lines[0], lines[2]])
        self.assertEqual((r["correct"], r["units"]), (2, 3))
        lines[0]["review"] = True
        self.assertEqual(score_target(ref, lines)["review"], 2)
        ref["order"][0] = ref["order"][1]
        self.assertEqual(score_target(ref, lines)["missed"], 2)

    def test_sign_loss_and_absent_blank(self):
        ref = target("table", rows=[["(10)", ""]])
        r = score_target(ref, [block("table", [["10"]])])
        self.assertEqual((r["correct"], r["missed"]), (0, 1))
        self.assertEqual(summarize([r])[1]["accepted_signs"]["status"], "fail")
        r = score_target(ref, [])
        self.assertEqual(summarize([r])[1]["accepted_signs"]["status"], "unmeasured")

    def test_html_table_and_merged_heading(self):
        ref = target(
            "table",
            rows=[["A & B", ""]],
            merged_header={"text": "Costs", "columns": [0, 1]},
        )
        html = '<table><tr><th colspan="2">Costs</th></tr><tr><td>A &amp; B</td><td></td></tr></table>'
        r = score_target(ref, [block("table", html)])
        self.assertEqual(r["correct"], 2)
        self.assertTrue(r["merged_header_correct"])

    def test_chart_printed_values_separate_from_estimates(self):
        fields = {
            "axes": ["s", "km"],
            "title": "Test",
            "printed_ticks": [[0, 1], [0, 100]],
            "printed_annotations": [],
        }
        ref = target("chart", estimated_points=[[0, 50], [1, 0]], **fields)
        prediction = {**fields, "estimated_points": [[0, 55], [1, 5.1]]}
        r = score_target(ref, [block("chart", json.dumps(prediction))])
        self.assertTrue(r["labels_correct"])
        self.assertEqual(r["correct"], 1)
        self.assertEqual(score_target(ref, [])["missed"], 2)

    def test_links_require_evidence(self):
        for kind, label, fields in [
            ("diagram", "figure", {"caption_start": "Fig", "caption_box": BOX}),
            ("footnote", "text", {"marker": [BOX, "1"], "text": "1 Note"}),
        ]:
            ref = target(kind, **fields)
            b = block(label, "1 Note")
            self.assertEqual(score_target(ref, [b])["correct"], 0)
            b["link"] = {"bbox": BOX, "text": "Fig" if kind == "diagram" else "1"}
            self.assertEqual(score_target(ref, [b])["correct"], 1)
            b["link"]["bbox"] = [0, 0, 0.2, 0.2]
            self.assertEqual(score_target(ref, [b])["correct"], 0)

    def test_aggregate_excludes_page_content(self):
        report = {
            "reference": "digest",
            "scope": "target-regions",
            "configuration": {},
            "categories": {},
            "tests": {},
            "unmeasured": [],
            "milestone": "blocked",
            "books": {
                "book": {
                    "seconds": 1.25,
                    "task_seconds": {"ocr": 1.0},
                    "lazy_load_seconds": 0.1,
                    "worker_peak_rss_kib": 128,
                    "routes": {},
                    "subset_sha256": "hash",
                    "private": "omit",
                }
            },
            "records": [{"actual": "omit", "expected": "omit"}],
            "future_field": "omit",
        }
        summary = aggregate(report)
        self.assertNotIn("omit", json.dumps(summary))
        self.assertEqual(summary["page_seconds"], 1.25)
        self.assertEqual(summary["pages"], 1)
        self.assertIn("records", report)

    def test_page_provenance_and_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "pages/00000.json"
            path.parent.mkdir()
            raw = json.dumps(
                {
                    "index": 0,
                    "source_sha256": "a",
                    "extraction_version": 1,
                    "blocks": [],
                }
            ).encode()
            path.write_bytes(raw)
            doc = {
                "config": {"source_sha256": "a"},
                "extraction_version": 1,
                "pages": [
                    {
                        "path": "pages/00000.json",
                        "sha256": hashlib.sha256(raw).hexdigest(),
                    }
                ],
            }
            self.assertEqual(read_page(root, doc, 0)["index"], 0)
            doc["extraction_version"] = 2
            with self.assertRaisesRegex(ValueError, "provenance"):
                read_page(root, doc, 0)
            path.write_bytes(raw + b" ")
            with self.assertRaisesRegex(ValueError, "modified"):
                read_page(root, doc, 0)

    def test_formula_presentation_audit_does_not_change_credit(self):
        ref = target("equation", latex="f(x_1)")
        for width in (0.6, 1):
            prediction = block("equation", r"f\left(x_{1}\right)", [0, 0, width, 1])
            r = score_target(ref, [prediction])
            self.assertEqual(r["correct"], 0)
            self.assertTrue(r["formula_audit"]["presentation_match"])
            self.assertEqual(r["formula_audit"]["localized"], width == 1)
        r = score_target(ref, [block("equation", "f(x^{-1})")])
        self.assertFalse(r["formula_audit"]["presentation_match"])
