"""Check review provenance and conservative label association."""

import json
from io import BytesIO
from unittest import TestCase

import pdfplumber
from bar_trial import measure
from bars import bar_reading, page_inventory, vector_bars
from reportlab.pdfgen.canvas import Canvas


class BarTests(TestCase):
    def test_series_and_coverage(self):
        buf = BytesIO()
        canvas = Canvas(buf, pagesize=(400, 400))
        canvas.setFont("Helvetica", 9)
        for i, color in enumerate([(1, 0, 0), (0, 0, 1)]):
            canvas.setFillColorRGB(*color)
            canvas.rect(110 + 70 * i, 300, 12, 6, stroke=0, fill=1)
            canvas.drawString(125 + 70 * i, 300, ["Sales", "Cost"][i])
            for j in range(2):
                x = 90 + 25 * i + 110 * j
                canvas.rect(x, 100, 24, 100 - i * 20, stroke=0, fill=1)
                canvas.drawCentredString(x + 12, 204 - i * 20, ["50.0", "40.0"][i])
        for j in range(2):
            canvas.drawCentredString(114 + 110 * j, 87, str(j + 2021))
        canvas.save()
        blocks, events = [], []
        with pdfplumber.open(buf) as doc:
            p = doc.pages[0]
            vector_bars(p, blocks, events, [])
            self.assertTrue(page_inventory(p, blocks)["glyphs"]["outside"])
        self.assertTrue(blocks[0]["review"])
        self.assertEqual(
            events[blocks[0]["decision"]]["provider"], blocks[0]["provider"]
        )
        rows = json.loads(blocks[0]["content"])["readings"]
        self.assertEqual(
            [(r["category"], r["series"], r["value"]) for r in rows],
            [
                ("2021", "Sales", "50.0"),
                ("2021", "Cost", "40.0"),
                ("2022", "Sales", "50.0"),
                ("2022", "Cost", "40.0"),
            ],
        )

    def test_marker_and_ambiguity(self):
        b = {"x0": 10, "x1": 40, "width": 30, "top": 50, "bottom": 100}
        m = {"x0": 17, "x1": 20, "top": 40, "bottom": 45, "size": 5, "text": "1"}
        w = {"x0": 20, "x1": 32, "top": 42, "bottom": 50, "size": 8, "text": "4.99"}
        self.assertEqual(bar_reading(b, [m, w], False, False, False), w)
        self.assertIsNone(bar_reading(b, [dict(m, size=8), w], False, False, False))
        self.assertIsNone(bar_reading(b, [dict(w, text="1,2")], False, False, False))

    def test_wrong_series_gets_no_credit(self):
        ref = {
            "groups": ["Total"],
            "series": ["A", "B"],
            "unit": "Percent",
            "values": ["40", "60"],
        }
        rows = [
            {
                "category": "Total",
                "series": k,
                "value": v,
                "raw": v,
                "markers": [],
                "retried": False,
            }
            for k, v in [("A", "60"), ("B", "40")]
        ]
        scores = measure(ref, {"readings": rows, "unit": "Percent"})
        self.assertEqual(scores["value_only"], 2)
        self.assertEqual(scores["named_correct"], 0)

    def test_single_series_with_neutral_total(self):
        buf = BytesIO()
        canvas = Canvas(buf, pagesize=(400, 400))
        canvas.setFont("Helvetica", 9)
        canvas.drawString(60, 320, "Figure 1. Revenue")
        canvas.drawString(60, 309, "by region")
        for i, color in enumerate([(0.2, 0.2, 0.2), (1, 0, 0), (1, 0, 0)]):
            x = 90 + i * 80
            canvas.setFillColorRGB(*color)
            canvas.rect(x, 100, 30, 120 - 20 * i, stroke=0, fill=1)
            canvas.drawCentredString(x + 15, 225 - 20 * i, str(60 - 10 * i))
            canvas.drawCentredString(x + 15, 87, ["Total", "West", "East"][i])
        canvas.save()
        blocks = []
        with pdfplumber.open(buf) as pdf:
            vector_bars(pdf.pages[0], blocks, [], [])
        chart = json.loads(blocks[0]["content"])
        self.assertEqual(chart["type"], "category-colored")
        self.assertEqual(chart["caption"], "Figure 1. Revenue by region")
        self.assertEqual(
            [r["category"] for r in chart["readings"]], ["Total", "West", "East"]
        )

    def test_residual_legend_requires_consistent_order(self):
        from bars import bar_labels

        blue, green, pale = (0, 0, 1), (0, 0.6, 0), (0.6, 0.9, 0.6)
        bars = [{"non_stroking_color": c, "top": 90, "x1": 100} for c in (blue, green)]
        keys = [
            {
                "non_stroking_color": c,
                "x0": x,
                "x1": x + 10,
                "width": 10,
                "height": 6,
                "top": 25,
                "bottom": 31,
            }
            for x, c in [(10, blue), (70, pale)]
        ]
        words = [{"x0": x, "top": 25, "text": t} for x, t in [(23, "A"), (83, "B")]]
        for other, swatches, expected in [
            (bars, keys, {green}),
            (bars[::-1], keys, set()),
            (bars, keys[:1], set()),
            (bars, [keys[0], dict(keys[1], non_stroking_color=blue)], set()),
        ]:
            inferred = set()
            labels = bar_labels(swatches, [bars, other], words, False, False, inferred)
            self.assertEqual(inferred, expected)
            self.assertEqual(labels.get(green), "B" if expected else None)

    def test_wrong_axis_gets_no_credit(self):
        from bar_types_trial import AXES, measure_axes

        ref = {
            "groups": ["Births", "Rate"],
            "series": ["2021"],
            "unit": "dual axis",
            "values": ["3", "56"],
        }
        rows = [
            {
                "category": "2021",
                "series": a,
                "unit": a,
                "value": v,
                "raw": v,
                "issues": [],
                "markers": [],
                "retried": False,
            }
            for a, v in zip(AXES, ["56", "3"], strict=True)
        ]
        chart = {"type": "dual-axis", "unit": None, "readings": rows}
        self.assertEqual(measure_axes(ref, chart)["axis_correct"], 0)
        rows[0]["value"], rows[1]["value"] = "3", "56"
        self.assertEqual(measure_axes(ref, chart)["axis_correct"], 2)

    def test_horizontal_category_stops_at_gutter(self):
        from bars import single_category

        bar = {"x0": 150, "top": 40, "bottom": 60, "height": 20}
        words = [
            {
                "text": t,
                "x0": x,
                "x1": x + 20,
                "top": y,
                "bottom": y + size,
                "size": size,
            }
            for t, x, y, size in [
                ("unrelated", 35, 45, 11),
                ("per", 115, 41, 8),
                ("week", 125, 50, 8),
            ]
        ]
        self.assertEqual(single_category(bar, words, True), "per week")
        self.assertEqual(single_category(bar, words[:1], True), "")
