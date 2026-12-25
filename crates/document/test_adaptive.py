"""Deterministic tests for region selection and specialist provenance."""

from types import SimpleNamespace
from unittest import TestCase

from adaptive import Specialists, route_regions
from PIL import Image


class RoutingTests(TestCase):
    def setUp(self):
        self.page = SimpleNamespace(
            bbox=(10, 20, 110, 120),
            width=100,
            height=100,
            curves=[],
            chars=[],
            to_image=lambda resolution: SimpleNamespace(
                original=Image.new("RGB", (100, 100), "white")
            ),
        )
        self.blocks = [{"kind": "text", "bbox": [0, 0, 1, 0.1], "content": "Original"}]
        self.warnings = []

    def test_lazy_reuse_and_cache_across_locations(self):
        calls = []

        def load():
            calls.append("load")

            def predict(image):
                calls.append(image.size)
                yield "text", (0, 0, *image.size), "word", 0.9

            return predict

        engine = Specialists({"ocr": ("fake", load)})

        def run():
            return route_regions(self.page, self.blocks, [], engine, self.warnings)

        self.assertEqual(run(), [])
        self.assertEqual(calls, [])
        boxes = [[0, 0.25, 0.25, 0.5], [0.5, 0.5, 0.75, 0.75], [0, 0.75, 0.5, 1]]
        self.blocks.extend({"kind": "figure", "bbox": b} for b in boxes)
        events = run()
        self.assertEqual(calls, ["load", (25, 25), (50, 25)])
        self.assertEqual([e["cached"] for e in events], [False, True, False])
        self.assertEqual([b["bbox"] for b in self.blocks[-3:]], boxes)
        self.assertEqual(self.blocks[-2]["decision"], 1)
        self.assertTrue(all(b["review"] for b in self.blocks[-3:]))

    def test_table_candidates_keep_native_cells(self):
        self.page.curves = [
            {"x0": x, "x1": x + 2, "top": 25, "bottom": 29, "width": 2, "height": 4}
            for x in (15, 20)
        ]
        cell = (10, 20, 50, 40)
        table = SimpleNamespace(bbox=cell, rows=[SimpleNamespace(cells=[cell])])
        values = [[""]]

        def predict(image):
            yield "equation", (0, 0, *image.size), "x", None

        engine = Specialists({"formula": ("test", lambda: predict)})
        events = route_regions(
            self.page, self.blocks, [(table, values)], engine, self.warnings
        )
        self.assertEqual(values, [[""]])
        self.assertEqual((events[0]["row"], events[0]["column"]), (0, 0))
        self.assertEqual(self.blocks[-1]["provider"], "test")
        self.assertEqual(self.blocks[-1]["bbox"], [0.02, 0.02, 0.38, 0.18])

    def test_partial_cell_flags_only_the_affected_region(self):
        self.page.curves = [
            {"x0": 15, "x1": 17, "top": 25, "bottom": 29, "width": 2, "height": 4}
        ]
        table = SimpleNamespace(
            bbox=(10, 20, 90, 40),
            rows=[SimpleNamespace(cells=[(10, 20, 50, 40), (50, 20, 90, 40)])],
        )
        values = [["shift up units", "unchanged"]]
        events = route_regions(
            self.page, self.blocks, [(table, values)], Specialists({}), self.warnings
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["status"], "review")
        self.assertEqual(events[0]["column"], 0)
        self.assertEqual(values[0][0], "shift up units")
        self.assertEqual(len(self.blocks), 1)

    def test_layout_dispatch_and_missing_specialist(self):
        self.page.chars = [{"text": "∑"}]

        def detect(_image):
            yield "chart", (20, 20, 80, 80), "", 0.8

        engine = Specialists({"layout": ("test", lambda: detect)})
        events = route_regions(self.page, self.blocks, [], engine, self.warnings)
        self.assertEqual(events[1]["region"], (30, 40, 90, 100))
        self.assertEqual(events[1]["status"], "unavailable")
        self.assertTrue(self.warnings)
        self.assertEqual(len(self.blocks), 1)

    def test_failure_does_not_replace_source_or_poison_cache(self):
        self.blocks.append({"kind": "figure", "bbox": [0, 0.25, 0.25, 0.5]})
        attempts = []

        def predict(image):
            attempts.append(image.size)
            if len(attempts) == 1:
                raise RuntimeError("temporary failure")
            yield "text", (-1, 0, 5, 5), "outside", 0.9
            yield "text", (0, 0, 5, 5), "inside", 0.8

        engine = Specialists({"ocr": ("test", lambda: predict)})
        first = route_regions(self.page, self.blocks, [], engine, self.warnings)
        self.assertEqual(first[0]["status"], "failed")
        self.assertEqual(len(self.blocks), 2)
        second = route_regions(self.page, self.blocks, [], engine, self.warnings)
        self.assertFalse(second[0]["cached"])
        self.assertEqual(second[0]["outputs"], 1)
        self.assertEqual(self.blocks[-1]["content"], "inside")
        self.assertIn("invalid specialist box", self.warnings)

    def test_layout_detected_table_uses_crop_and_preserves_source(self):
        self.page.chars = [{"text": "x", "fontname": "Math"}]

        def detect(_image):
            yield "table", (10, 20, 80, 70), "", 0.9

        def parse(image):
            self.assertEqual(image.size, (70, 50))
            yield "table", (0, 0, 70, 50), "<table></table>", None

        engine = Specialists(
            {"layout": ("detector", lambda: detect), "table": ("parser", lambda: parse)}
        )
        events = route_regions(self.page, self.blocks, [], engine, self.warnings)
        self.assertEqual([e["provider"] for e in events], ["detector", "parser"])
        self.assertEqual(self.blocks[0]["content"], "Original")
        self.assertEqual(self.blocks[-1]["decision"], 1)
        self.assertEqual(self.blocks[-1]["bbox"], [0.1, 0.2, 0.8, 0.7])
