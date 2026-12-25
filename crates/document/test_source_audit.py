"""Exercise ambiguity, retained distinctions and independent localization."""

from unittest import TestCase
from unittest.mock import patch

from adaptive import refine_inline
from charts import identify_series, leader_stroke, swatch_stroke
from PIL import Image, ImageDraw
from source_audit import formula, inline_metrics, named_chart


class SourceTests(TestCase):
    def test_leaders_abstain_at_crossings_and_competing_arrows(self):
        box = (10, 20, 60, 34)
        arrow = [(61, 25), (90, 60)]
        paths = {"solid": [(89, 58)], "dashed": [(50, 60)]}
        self.assertEqual(leader_stroke(box, [arrow], paths), "solid")
        self.assertIsNone(leader_stroke(box, [arrow, arrow], paths))
        paths["dashed"].append((91, 61))
        self.assertIsNone(leader_stroke(box, [arrow], paths))

    def test_swatch_association(self):
        image = Image.new("RGB", (240, 200), "white")
        draw = ImageDraw.Draw(image)
        draw.line((65, 50, 90, 50), fill="red", width=2)
        for x in range(65, 90, 8):
            draw.line((x, 70, x + 4, 70), fill="red", width=2)
        boxes = [[100, 43, 155, 57], [100, 63, 155, 77]]
        self.assertEqual([swatch_stroke(image, b) for b in boxes], ["solid", "dashed"])
        series = [{"stroke": s, "estimated_points": []} for s in ("solid", "dashed")]
        geo = (40, 100, [40, 70, 100, 130], [40, 70, 100, 130], True)
        with (
            patch("charts.legend_lines", return_value=(boxes, [])),
            patch(
                "charts.tesseract",
                side_effect=[[(None, None, w, None)] for w in ("First", "Second")],
            ),
        ):
            identify_series(image, geo, [[0, 1, 2, 3], [2, 1, 0, -1]], series)
        self.assertEqual([s["label"] for s in series], ["First", "Second"])

    def test_no_credit_for_unidentified_series(self):
        row = {
            "page": 768,
            "printed_annotations": ["one", "two"],
            "axes": ["x", "y"],
            "printed_ticks": [[0, 1], [0, 1]],
            "estimated_points": [[0, 0]],
        }
        chart = dict(
            row,
            x_samples=[0],
            series=[{"stroke": "solid", "estimated_points": [[0, 0]]}],
        )
        self.assertEqual(named_chart(row, chart)["sampled"], 0)
        chart["series"][0]["label"] = "two"
        self.assertEqual(named_chart(row, chart)["within_tolerance"], 1)

    def test_ink_keeps_case_clipping_and_duplicates(self):
        mask = Image.new("L", (100, 100))
        ImageDraw.Draw(mask).rectangle((35, 35, 64, 64), fill=255)
        row = {
            "book": "test",
            "page": 1,
            "kind": "equation",
            "box": [0.2, 0.2, 0.8, 0.8],
            "latex": "x_0",
        }
        block = {
            "kind": "equation",
            "bbox": [0.3, 0.3, 0.7, 0.7],
            "content": "x_{0}",
            "review": True,
        }
        result = formula(row, [block], mask)
        self.assertEqual((result["localized"], result["ink_and_notation"]), (0, 1))
        for blocks in [
            [dict(block, content="X_0")],
            [dict(block, bbox=[0.3, 0.3, 0.5, 0.7])],
            [block, block],
        ]:
            self.assertFalse(formula(row, blocks, mask)["ink_and_notation"])

    def test_case_and_log_require_outline_evidence(self):
        def glyph(x, w, h, b):
            return {
                "x0": x,
                "x1": x + w,
                "width": w,
                "height": h,
                "top": b - h,
                "bottom": b,
                "pts": [0] * 25,
            }

        x = glyph(8, 4.2, 4, 9)
        cap = glyph(0, 7, 7, 7)
        comma = glyph(13, 1, 2, 10)
        self.assertEqual(refine_inline("M_{X}", [cap, x]), "M_{x}")
        self.assertEqual(refine_inline("X,", [x, comma]), "x,")
        self.assertEqual(refine_inline("X,", [cap, comma]), "X,")
        self.assertEqual(refine_inline("M_{X}", [cap, cap]), "M_{X}")
        marks = [glyph(0, 2, 6, 9), glyph(2.4, 3, 4, 9), x]
        self.assertEqual(refine_inline("l n x", marks), r"\ln x")
        marks[1] = glyph(4, 3, 4, 9)
        self.assertEqual(refine_inline("l n x", marks), "l n x")

    def test_outline_changes_keep_raw_score(self):
        mask = Image.new("L", (100, 100), 255)
        ref = {"index": 0, "box": [0.2, 0.2, 0.6, 0.6], "latex": "x,"}
        page = {
            "decisions": [{"before_outline_check": ["X,"]}],
            "blocks": [
                {
                    "kind": "equation",
                    "review": True,
                    "bbox": ref["box"],
                    "decision": 0,
                    "content": "x,",
                }
            ],
        }
        self.assertEqual(inline_metrics([ref], page, mask), [(1, 0, 1, 1, 1, 1)])
        page["blocks"] = []
        self.assertEqual(inline_metrics([ref], page, mask), [(0, 0, 0, 0, 0, 0)])

    def test_disputed_pairs_require_two_sources(self):
        from order_audit import source_order

        anchors = [
            ([x, y, x + 0.1, y + 0.1], name)
            for x, y, name in [(0, 0.1, "first"), (0, 0.7, "second"), (0.6, 0.1, "end")]
        ]
        self.assertEqual(source_order(anchors, "first e nd second", 0.5), [0, 2, 1])
        for stream in ("first second end", "first first end second", "first second"):
            with self.assertRaises(ValueError):
                source_order(anchors, stream, 0.5)

    def test_gap_must_bound_the_detection(self):
        from adaptive import matching_inline

        gap = (10, 20, 50, 40)
        self.assertTrue(matching_inline(gap, (12, 22, 48, 38)))
        for region in (
            (0, 0, 80, 70),
            (49, 20, 70, 40),
            (11, 22, 15, 26),
            (10, 41, 50, 60),
        ):
            self.assertFalse(matching_inline(gap, region))

    def test_fraction_requires_aligned_operands(self):
        from charts import expression_label

        boxes = [
            (1, 15, 10, 27),
            (17, 16, 26, 17),
            (32, 17, 44, 19),
            (35, 4, 40, 13),
            (35, 23, 40, 31),
        ]
        with patch("charts.plot_word", side_effect=["z=", "2", "u"]):
            self.assertEqual(expression_label(None, boxes), "z = 2/u")
        with patch("charts.plot_word", return_value="z=2"):
            self.assertIsNone(expression_label(None, boxes[:-1]))
        with patch("charts.plot_word", return_value="g(t)=Int"):
            self.assertEqual(expression_label(None, boxes[:-1]), "g(t) = ln t")
        with patch("charts.plot_word", return_value="g(t)=Inx"):
            self.assertIsNone(expression_label(None, boxes[:-1]))
