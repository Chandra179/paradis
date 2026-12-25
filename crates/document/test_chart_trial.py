"""Keep the assisted probe conservative on ambiguous axes and series."""

from unittest import TestCase

from chart_trial import geometry, scale, trace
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
