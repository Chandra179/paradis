"""Keep the assisted probe conservative on ambiguous axes and series."""

import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from charts import chart_blocks, geometry, scale, trace
from PIL import Image, ImageDraw


class ChartTests(TestCase):
    def test_scale_uses_consensus_without_changing_labels(self):
        values = [0.3, 0.2, 0.1, 0, -0.1, -20, -0.3]
        origin, slope = scale(list(range(0, 210, 30)), values, 90, -1)
        self.assertEqual(origin, 90)
        self.assertAlmostEqual(slope, -0.1 / 30)
        self.assertEqual(values[-2], -20)
        for bad in ([0, 1, None, None], [0, 1, 10, 100], [0, -1, -2, -3]):
            with self.assertRaises(ValueError):
                scale([0, 30, 60, 90], bad, 0, 1)

    def test_strokes_and_missing_estimates(self):
        image = Image.new("RGB", (200, 200), "white")
        draw = ImageDraw.Draw(image)
        for p in range(40, 161, 30):
            draw.line((p, 20, p, 180), fill="lightgray")
            draw.line((20, p, 180, p), fill="lightgray")
        draw.line((40, 20, 40, 180), fill="black")
        draw.line((20, 100, 180, 100), fill="black")
        draw.line((40, 70, 160, 70), fill="red", width=2)
        for x in range(40, 160, 8):
            draw.line((x, 130, x + 4, 130), fill="red", width=2)
        geo = geometry(image)
        readings = [[0, 1, 2, 3, 4], [2, 1, 0, -1, -2]]
        for stroke, value in (("solid", 1), ("dashed", -1)):
            points = trace(image, geo, readings, [1, 5], stroke)
            self.assertAlmostEqual(points[0][1], value, delta=0.03)
            self.assertIsNone(points[1])
        draw.line((40, 140, 160, 140), fill="red")
        self.assertEqual(trace(image, geo, readings, [1], "solid"), [None])

    def test_no_axis(self):
        with self.assertRaises(ValueError):
            geometry(Image.new("RGB", (200, 200), "white"))

    def test_layout_time_series_inside_scan(self):
        image = Image.new("RGB", (400, 400), "white")
        draw = ImageDraw.Draw(image)
        for p in range(140, 261, 30):
            draw.line((p, 120, p, 280), fill="lightgray")
            draw.line((120, p, 280, p), fill="lightgray")
        draw.line((140, 120, 140, 280), fill="black")
        draw.line((120, 200, 280, 200), fill="black")
        draw.line((140, 170, 260, 170), fill="red", width=2)
        page = SimpleNamespace(
            get_size=lambda: (200, 200),
            render=lambda scale: SimpleNamespace(to_pil=lambda: image),
        )
        crop = SimpleNamespace(bbox=(10, 20, 210, 220))
        blocks = [{"kind": "figure", "method": "native", "bbox": [0, 0, 1, 1]}]
        events = [
            {"task": "layout", "status": "candidate"},
            {
                "task": "chart",
                "reason": "layout detection",
                "region": [60, 70, 160, 170],
            },
        ]
        with (
            patch(
                "charts.labels",
                return_value=[[2018, 2019, None, 2021, 2022], [2, 1, 0, -1, -2]],
            ),
            patch("charts.tesseract", return_value=[]),
        ):
            chart_blocks(page, crop, blocks, events, [])
        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks[-1]["bbox"], [0.25, 0.25, 0.75, 0.75])
        self.assertEqual(events[blocks[-1]["decision"]]["layout_decision"], 1)
        chart = json.loads(blocks[-1]["content"])
        self.assertEqual(chart["x_samples"][::60], [2018, 2022])
        self.assertIsNone(chart["printed_ticks"][0][2])
        self.assertAlmostEqual(
            chart["series"][0]["estimated_points"][30][1], 1, delta=0.03
        )

    def test_ignore_illustration_after_layout(self):
        blocks = [{"kind": "figure", "method": "native", "bbox": [0, 0, 1, 1]}]
        events = [{"task": "layout", "status": "no new result"}]
        chart_blocks(None, SimpleNamespace(bbox=(0, 0, 100, 100)), blocks, events, [])
        self.assertEqual(len(blocks), 1)

    def test_irregular_years_rejected(self):
        with self.assertRaises(ValueError):
            scale([40, 70, 100, 130], [2010, 2011, 2013, 2014], 40, 1)
