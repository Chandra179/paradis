"""V2 must resist adjacent decoys and preserve V1 inputs and uncertainty."""

from copy import deepcopy
from unittest import TestCase

from benchmark_v2 import label_v2, measure, number, rational_chain, summarize
from reference import PHYSICS
from score import score_target

BOX = [0.1, 0.1, 0.9, 0.11]


def target(kind, **fields):
    return {"book": PHYSICS, "page": 1, "kind": kind, "box": BOX, **fields}


def block(kind, content, box=BOX, review=False, **fields):
    return {"kind": kind, "content": content, "bbox": box, "review": review, **fields}


class V2Tests(TestCase):
    def test_section_order_and_provenance(self):
        order = [([0, i / 10, 1, i / 10 + 0.05], str(i)) for i in range(8)]
        ref = target("columns", page=99, order=order)
        original = deepcopy(ref)
        lines = [
            block("text", order[i][1], order[i][0]) for i in [0, 1, 4, 5, 2, 3, 6, 7]
        ]
        self.assertEqual(score_target(ref, lines)["correct"], 24)
        self.assertEqual(measure(label_v2(ref), lines)["metrics"]["correct"], 28)
        self.assertEqual(ref, original)
        self.assertEqual(label_v2(dict(ref, book="another"))["order"], order)

    def test_rejects_neighbor_ambiguity_and_wrong_text(self):
        second = [0.1, 0.13, 0.9, 0.14]
        ref = target("columns", order=[(BOX, "same"), (second, "end")])
        tight = block("text", "same", [0.1, 0.1015, 0.9, 0.1085])
        end = block("text", "end", second)
        self.assertEqual(measure(ref, [tight, end])["metrics"]["correct"], 1)
        for decoys in (
            [tight, tight],
            [dict(tight, content="other")],
            [dict(tight, bbox=[0.1, 0.111, 0.9, 0.118])],
        ):
            self.assertEqual(measure(ref, [*decoys, end])["metrics"]["missed"], 1)

    def test_caption_identity_and_word_boundary(self):
        caption = [0.1, 0.2, 0.9, 0.22]
        ref = target(
            "diagram", figure="2.1", caption_box=caption, caption_start="Flow rate"
        )
        for text, ok in [
            ("FIGURE 2.1 Flow rate over time", 1),
            ("FIGURE 2.11 Flow rate", 0),
            ("FIGURE 2.1 Flow rates", 0),
        ]:
            pred = block(
                "figure", "image", review=True, link={"text": text, "bbox": caption}
            )
            result = measure(ref, [pred])
            self.assertEqual(result["metrics"]["correct"], ok)
            self.assertEqual(summarize([result])["diagram"]["coverage"], 0)
        pred["link"] = {"text": "FIGURE 2.1 Flow rate", "bbox": BOX}
        self.assertEqual(measure(ref, [pred])["metrics"]["correct"], 0)

    def test_footnote_requires_location_and_identity(self):
        ref = target("footnote", marker=([0.4, 0.03, 0.42, 0.05], "3"), text="3 Source")
        for marker, bounds, ok in [
            ("3", [0.405, 0.035, 0.415, 0.045], 1),
            ("4", [0.405, 0.035, 0.415, 0.045], 0),
            ("3", [0.425, 0.035, 0.435, 0.045], 0),
            ("3", [0.405, 0.035, 0.406, 0.036], 0),
        ]:
            pred = block("text", "3 Source", link={"text": marker, "bbox": bounds})
            self.assertEqual(measure(ref, [pred])["metrics"]["correct"], ok)
        wrong = block(
            "text", "3 Different", link={"text": "3", "bbox": ref["marker"][0]}
        )
        self.assertEqual(measure(ref, [wrong])["metrics"]["correct"], 0)

    def test_grid_and_word_scores_are_independent(self):
        ref = target("table", rows=[["Dec. 1", "($10)", ""], ["Total", "10", "10"]])
        words = block("text", "10 10 10 10 −$10")
        result = measure(ref, [words])
        m = summarize([result])["table"]
        self.assertEqual(
            (m["number_matches"], m["numeric_cells"], m["number_tokens"]), (3, 3, 5)
        )
        self.assertEqual((m["missed"], m["correct"]), (6, 0))
        self.assertIsNone(m["accepted_sign_accuracy"])
        grid = block("table", [["Dec. 1", "10", ""], ["Total", "-10", "10"]])
        m = summarize([measure(ref, [grid])])["table"]
        self.assertEqual((m["numeric_position_correct"], m["wrong_accepted"]), (1, 2))
        self.assertEqual(m["accepted_sign_accuracy"], 1 / 3)
        self.assertEqual(m["blank_correct"], 1)
        for invalid in ("1,2", "March 3", "10)", "($3", "12%"):
            self.assertIsNone(number(invalid))

    def test_rational_equivalence_is_separate(self):
        ref = target("equation", latex=r"m=\frac{9-0}{78-0}=\frac{3}{26}")
        pred = block("equation", r"m={\frac{3}{26}}.")
        m = measure(ref, [pred])["metrics"]
        self.assertEqual((m["correct"], m["rational_matches"]), (0, 1))
        for bad in (r"m=\frac{3}{0}", r"m=\frac{3}{26}=\frac{2}{3}", r"x^2"):
            self.assertIsNone(rational_chain(bad))
        for changed in (r"m=\frac{-3}{26}", r"x=\frac{3}{26}"):
            self.assertEqual(
                measure(ref, [block("equation", changed)])["metrics"][
                    "rational_matches"
                ],
                0,
            )

    def test_chart_inclusive_boundary_and_missing_points(self):
        ref = target(
            "chart",
            page=123,
            printed_ticks=[[0, 1], [-6, -4, -2, 0, 2, 4]],
            title="V",
            axes=["s", "m/s"],
            printed_annotations=[],
            estimated_points=[[0, 3], [1, -6]],
        )
        updated = label_v2(ref)
        for x, y, ok in [
            (0.05, 3.6, 1),
            (0.05, 3.601, 0),
            (0.051, 3.5, 0),
            (True, 3, 0),
        ]:
            pred = block("chart", dict(updated, estimated_points=[[x, y]]))
            m = measure(updated, [pred])["metrics"]
            self.assertEqual(m["correct"], ok)
            self.assertGreaterEqual(m["missed"], 1)
        self.assertEqual(ref["printed_ticks"][1][-1], 4)
