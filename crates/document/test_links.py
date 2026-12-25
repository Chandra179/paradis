"""Exercise automatic chart sampling and explicit source associations."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from adaptive import link_sources
from charts import extract_chart
from PIL import Image, ImageDraw


class LinkTests(TestCase):
    def test_caption_requires_one_adjacent_figure(self):
        page = SimpleNamespace(height=800, chars=[])
        figure = {"kind": "figure", "bbox": [0.2, 0.2, 0.8, 0.5]}
        caption = {
            "kind": "text",
            "method": "native",
            "content": "FIGURE 1.2 Two trees",
            "bbox": [0.1, 0.51, 0.9, 0.53],
        }
        link_sources(page, [figure, figure.copy(), caption], None)
        self.assertNotIn("link", figure)
        link_sources(page, [figure, caption], None)
        self.assertEqual(figure["link"]["text"], caption["content"])
        self.assertEqual(figure["link"]["bbox"], caption["bbox"])

    def test_raised_marker_requires_unique_source(self):
        prior = {"text": ".", "size": 10, "top": 85, "x1": 125}
        marker = {"text": "2", "size": 7, "top": 81, "bottom": 88, "x0": 125, "x1": 129}
        page = SimpleNamespace(
            width=600,
            height=800,
            bbox=(0, 0, 600, 800),
            rotation=0,
            chars=[prior, marker] * 2,
        )
        text = SimpleNamespace(
            get_index=lambda *args: 5,
            get_text_range=lambda *args: "2",
            get_charbox=lambda i: (125, 712, 129, 719),
            close=lambda: None,
        )
        pdf = SimpleNamespace(get_textpage=lambda: text, get_size=lambda: (600, 800))
        note = {
            "kind": "text",
            "method": "native",
            "bbox": [0.1, 0.87, 0.8, 0.88],
            "content": "2 Source text",
        }
        link_sources(page, [note], pdf)
        self.assertNotIn("link", note)
        page.chars = [prior, marker]
        link_sources(page, [note], pdf)
        self.assertEqual(note["link"]["text"], "2")
        self.assertTrue(note["review"])

    def test_dense_sampling_needs_no_query_or_stroke(self):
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
        with (
            patch("charts.labels", return_value=[[0, 1, 2, 3, 4], [2, 1, 0, -1, -2]]),
            patch("charts.tesseract", return_value=[]),
        ):
            chart = extract_chart(image)
        self.assertEqual([s["stroke"] for s in chart["series"]], ["solid", "dashed"])
        self.assertEqual(chart["x_samples"][0], 0)
        self.assertEqual(chart["x_samples"][-1], 4)
        self.assertTrue(all(len(s["estimated_points"]) == 61 for s in chart["series"]))
