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
