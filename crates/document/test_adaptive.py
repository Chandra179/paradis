"""Deterministic tests for region selection and specialist provenance."""

from io import BytesIO
from types import SimpleNamespace
from unittest import TestCase

import pdfplumber
from adaptive import Specialists, column_lines, route_regions
from PIL import Image
from reportlab.pdfgen.canvas import Canvas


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

    def test_superscript_is_not_a_section_break(self):
        def line(x, y, text):
            return {
                "x0": x,
                "x1": x + 30,
                "top": y,
                "bottom": y + 10,
                "text": text,
                "chars": [{"top": y, "bottom": y + 10} for _ in text],
            }

        lines = [
            line(x, 30 + 15 * i, f"{name}{i}")
            for i in range(4)
            for x, name in ((20, "L"), (75, "R"))
        ]
        elevated = line(20, 90, "km2")
        elevated["top"] -= 3
        elevated["chars"][-1] = {"top": 87, "bottom": 93}
        lines.append(elevated)
        lines.extend(
            line(x, 105 + 15 * i, f"{name}{i + 4}")
            for i in range(4)
            for x, name in ((20, "L"), (75, "R"))
        )
        ordered = column_lines(self.page, lines, [])
        self.assertEqual([item["text"] for item in ordered][4:6], ["km2", "L4"])

    def test_section_audit_leaves_original_order_intact(self):
        from order_audit import section_order

        anchors = [
            ([x, y, x + 0.1, y + 0.1], name + str(i))
            for x, name in ((0.1, "L"), (0.6, "R"))
            for i, y in enumerate((0.1, 0.6))
        ]
        self.assertEqual(
            [a[1] for a in section_order(anchors, 0.5)], ["L0", "R0", "L1", "R1"]
        )
        self.assertEqual([a[1] for a in anchors], ["L0", "L1", "R0", "R1"])

    def test_digit_batch_is_atomic_and_retains_native_grid(self):
        from adaptive import fill_digits

        original = [["First", "Second"], ["", ""]]
        cells = [{"row": 1, "column": j, "glyph_count": 2} for j in (0, 1)]
        first = ("text", (60, 50, 95, 86), "01", 0.97)
        second = ("text", (480, 50, 515, 86), "24", 0.93)
        self.assertEqual(fill_digits(original, cells, [second, first])[1], ["01", "24"])
        for words in (
            [first],
            [first, first, second],
            [first, (*second[:2], "-2", 0.99)],
            [first, (*second[:2], ".2", 0.99)],
            [first, (*second[:2], "4", 0.99)],
            [first, (*second[:3], 0.4)],
            [first, ("text", (406, 50, 439, 86), "24", 0.95)],
        ):
            self.assertIsNone(fill_digits(original, cells, words))
        self.assertEqual(original[1], ["", ""])

    def test_outlined_grid_recovers_only_reviewable_cells(self):
        from PIL import ImageDraw

        image = Image.new("RGB", (300, 300), "white")
        draw = ImageDraw.Draw(image)
        self.page.to_image = lambda resolution: SimpleNamespace(original=image)
        self.page.images = []
        self.page.lines = []
        self.page.rects = []
        rows = []
        for y in (20, 50, 80):
            rows.append(
                SimpleNamespace(cells=[(x, y, x + 50, y + 30) for x in (10, 60)])
            )
            if y == 20:
                continue
            for x in (10, 60):
                for left in (x + 10, x + 15):
                    self.page.curves.append(
                        {
                            "x0": left,
                            "x1": left + 3,
                            "top": y + 9,
                            "bottom": y + 15,
                            "height": 6,
                            "width": 3,
                        }
                    )
                    draw.rectangle(
                        ((left - 10) * 3, (y - 11) * 3, (left - 7) * 3, (y - 5) * 3),
                        fill="black",
                    )
        table = SimpleNamespace(bbox=(10, 20, 110, 110), rows=rows)
        values = [["First", "Second"], ["", ""], ["", ""]]
        block = {
            "kind": "table",
            "bbox": [0, 0, 1, 0.9],
            "content": values,
            "method": "native",
            "review": True,
        }
        self.blocks.append(block)

        def predict(sheet):
            for y in (50, 230):
                for x in (60, 480):
                    yield "text", (x, y, x + 36, y + 36), "11", 0.94

        engine = Specialists({"digits": ("test", lambda: predict)})
        events = route_regions(
            self.page, self.blocks, [(table, values)], engine, self.warnings
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(
            events[0]["native_grid"], [["First", "Second"], ["", ""], ["", ""]]
        )
        self.assertEqual(block["content"][2], ["11", "11"])
        self.assertEqual(block["method"], "specialist")
        self.assertTrue(block["review"])
        self.assertEqual(events[block["decision"]]["status"], "candidate")
        self.assertEqual(len(events[0]["cells"]), 4)

    def test_column_ink_respects_crop_and_ignores_empty_regions(self):
        from adaptive import fit_column_ink

        image = Image.new("L", (300, 300), 255)
        image.paste(0, (33, 60, 140, 81))
        line = {"column": True, "x0": 20, "x1": 60, "top": 40, "bottom": 50}
        empty = line | {"top": 65, "bottom": 75}
        fit_column_ink(self.page, [line, empty], image)
        self.assertAlmostEqual(line["top"], 39.2)
        self.assertAlmostEqual(line["bottom"], 47.8)
        self.assertEqual(empty["bottom"], 75)

    def test_left_heading_starts_new_column_section(self):
        stream = BytesIO()
        canvas = Canvas(stream, pagesize=(480, 360))
        for section, y in enumerate((310, 150)):
            canvas.setFont("Helvetica", 10)
            for x, side in ((25, "L"), (265, "R")):
                for i in range(4):
                    canvas.drawString(x, y - i * 25, f"{section}{side}{i}")
            if section == 0:
                canvas.setFont("Helvetica", 12)
                canvas.drawString(25, 190, "New section")
        canvas.save()
        with pdfplumber.open(stream) as pdf:
            page = pdf.pages[0]
            lines = column_lines(page, page.extract_text_lines(), [])
        self.assertEqual(
            [line["text"] for line in lines],
            [f"0{s}{i}" for s in "LR" for i in range(4)]
            + ["New section"]
            + [f"1{s}{i}" for s in "LR" for i in range(4)],
        )

    def test_inline_gap_keeps_limits_outside_the_text_line(self):
        from adaptive import inline_boxes

        line = {
            "top": 20,
            "bottom": 30,
            "chars": [
                {"text": "a", "x0": 1, "x1": 5},
                {"text": "b", "x0": 25, "x1": 30},
            ],
        }
        curves = [
            {"x0": 10, "x1": 20, "top": 18, "bottom": 32, "height": 14},
            {"x0": 7, "x1": 9, "top": 21, "bottom": 27, "height": 6},
            {"x0": 13, "x1": 16, "top": 12, "bottom": 16, "height": 4},
            {"x0": 11, "x1": 18, "top": 34, "bottom": 38, "height": 4},
        ]
        self.assertEqual(
            list(inline_boxes([line], curves, (0, 0, 40, 50))), [(5.5, 10, 22, 40)]
        )

    def test_inline_candidates_preserve_native_and_replace_matching_layout(self):
        page = self.page
        table = SimpleNamespace(
            bbox=(10, 20, 110, 110), rows=[SimpleNamespace(cells=[(10, 20, 110, 110)])]
        )
        values = [["The value is positive"]]
        lines = []
        for y in (30, 45, 60, 75):
            lines.append(
                {
                    "top": y,
                    "bottom": y + 10,
                    "chars": [
                        {"text": "A", "x0": 15, "x1": 20},
                        {"text": "B", "x0": 40, "x1": 45},
                    ],
                }
            )
            for x in (23, 32):
                page.curves.append(
                    {
                        "x0": x,
                        "x1": x + 5,
                        "width": 5,
                        "height": 6,
                        "top": y + 2,
                        "bottom": y + 8,
                    }
                )

        def predict(image):
            yield (
                "equation",
                (0, 0, *image.size),
                "x_" if image.width > 30 else "x+y",
                None,
            )

        def layout(image):
            yield "formula", (10, 8, 30, 22), "", 0.99

        page.rects = [{}] * 2
        for model, detect, count in [
            ("PP-FormulaNet_plus-S", False, 3),
            ("PP-FormulaNet_plus-S", True, 3),
            ("PP-FormulaNet_plus-L", False, 0),
        ]:
            adapters = {"formula": (model, lambda: predict)}
            if detect:
                adapters["layout"] = ("layout", lambda: layout)
            blocks = self.blocks.copy()
            events = route_regions(
                page, blocks, [(table, values)], Specialists(adapters), [], lines=lines
            )
            inline = [
                b
                for b in blocks[1:]
                if events[b["decision"]]["reason"] == "inline vector gap"
            ]
            self.assertEqual(len(inline), count)
            self.assertEqual(len(blocks), 1 + count)
            if detect:
                self.assertEqual(
                    events[inline[0]["decision"]]["layout_region"], (20, 28, 40, 42)
                )
            for b in inline:
                self.assertTrue(b["review"])
                event = events[b["decision"]]
                self.assertEqual(event["scaled_predictions"], ["x_"])
                self.assertEqual(b["content"], "x+y")
                self.assertEqual(event["input_scale"], 2)
                self.assertEqual(event["cell_bbox"], table.bbox)
                self.assertEqual((event["row"], event["column"]), (0, 0))
            self.assertEqual(values, [["The value is positive"]])

    def test_layout_fallback_after_empty_inline_and_broad_detection(self):
        from unittest.mock import patch

        page = self.page
        page.rects = [{}, {}]
        table = SimpleNamespace(bbox=(10, 20, 110, 110))

        def predict(im):
            if im.width <= 40:
                yield "equation", (0, 0, *im.size), "z", None

        for rect, expected in [
            ((10, 8, 30, 22), ["inline vector gap", "layout detection"]),
            ((2, 1, 42, 30), ["layout detection"]),
        ]:

            def layout(im, box=rect):
                yield "formula", box, "", 0.99

            adapters = {
                "formula": ("PP-FormulaNet_plus-S", lambda: predict),
                "layout": ("layout", lambda: layout),
            }
            blocks = self.blocks.copy()
            with (
                patch(
                    "adaptive.cell_jobs",
                    return_value=[("inline_math", table.bbox, "partial", {})],
                ),
                patch("adaptive.inline_boxes", return_value=[(20, 28, 40, 42)]),
            ):
                events = route_regions(
                    page, blocks, [(table, [["a"]])], Specialists(adapters), []
                )
            self.assertEqual(
                [e["reason"] for e in events if e["task"] == "formula"], expected
            )
            self.assertEqual(blocks[-1]["content"], "z")
            self.assertEqual(
                events[blocks[-1]["decision"]]["reason"], "layout detection"
            )

    def test_invisible_native_text_prevents_skipping(self):
        from adaptive import visible_grid_text

        for mode in (0, 3):
            data = BytesIO()
            canvas = Canvas(data, pagesize=(150, 100))
            canvas.grid([10, 70, 130], [10, 50, 90])
            canvas.drawString(20, 65, "Asset")
            canvas.drawString(80, 65, "Term")
            canvas.drawString(20, 25, "Patent")
            text = canvas.beginText(80, 25)
            text.setTextRenderMode(mode)
            text.textOut("Years")
            canvas.drawText(text)
            canvas.save()
            with pdfplumber.open(data) as doc:
                page = doc.pages[0]
                table = page.find_tables()[0]
                self.assertEqual(table.extract()[1][1], "Years")
                image = page.to_image(resolution=216).original
                self.assertEqual(visible_grid_text(page, table, image), mode == 0)

    def test_skip_only_complete_native_word_grids(self):
        page = self.page
        page.images = []
        page.rects = []
        page.lines = []
        table = SimpleNamespace(
            bbox=(20, 30, 100, 110),
            rows=[
                SimpleNamespace(cells=[(20, y, 60, y + 40), (60, y, 100, y + 40)])
                for y in (30, 70)
            ],
        )
        values = [["Asset", "Term"], ["Patent", "Years"]]
        image = Image.new("RGB", (100, 100), "white")
        page.to_image = lambda resolution: SimpleNamespace(original=image)
        for x in (25, 65):
            for y in (35, 75):
                page.chars.append(
                    {"text": "A", "x0": x, "x1": x + 8, "top": y, "bottom": y + 10}
                )
                image.paste(0, (x - 10, y - 20, x - 6, y - 14))

        def layout(image):
            yield "table", (10, 10, 90, 90), "", 0.95

        def run():
            blocks = [
                *self.blocks,
                {
                    "kind": "table",
                    "bbox": [0.1, 0.1, 0.9, 0.9],
                    "content": values,
                    "method": "native",
                    "review": True,
                },
            ]
            engine = Specialists(
                {
                    "layout": ("layout", lambda: layout),
                    "table": ("structure", lambda: lambda image: []),
                }
            )
            page.lines = [{"x0": 20, "x1": 100, "top": 30, "bottom": 30}] * 4
            events = route_regions(page, blocks, [(table, values)], engine, [])
            self.assertTrue(blocks[1]["review"])
            decision = next(e for e in events if e["task"] == "table")
            self.assertEqual("table" in engine.loaded, decision["status"] != "skipped")
            return decision["status"]

        self.assertEqual(run(), "skipped")
        values[1][1] = "paid-in capital"
        self.assertEqual(run(), "skipped")
        for value in (
            "",
            None,
            "A-B",
            "-term",
            "(90)",
            "−10",
            "0.25",
            "+10",
            "�",
            "10%",
            "A − B",
        ):
            values[1][1] = value
            self.assertEqual(run(), "no new result")
        values[1][1] = "Years"
        page.images = [{"x0": 24, "x1": 55, "top": 42, "bottom": 52}]
        self.assertEqual(run(), "no new result")
        page.images = []
        page.curves = [
            {"x0": 24, "x1": 32, "top": 42, "bottom": 43, "width": 8, "height": 1}
        ]
        self.assertEqual(run(), "no new result")
        page.curves = []
        table.bbox = (20, 30, 90, 110)
        self.assertEqual(run(), "no new result")
        table.bbox = (20, 30, 100, 110)
        table.rows[0].cells = [(20, 30, 100, 70), None]
        self.assertEqual(run(), "no new result")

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

    def test_layout_formula_classes_preserve_native(self):
        from adaptive import layout_task

        self.assertIsNone(layout_task("formula_number"))
        self.page.chars = [{"text": "∑"}]

        def detect(_image):
            for i, label in enumerate(("formula", "display_formula", "inline_formula")):
                yield label, (10, i * 20, 70, i * 20 + 15), "", 0.9

        def read(image):
            yield "equation", (0, 0, *image.size), "x=1", None

        engine = Specialists(
            {"layout": ("layout", lambda: detect), "formula": ("reader", lambda: read)}
        )
        events = route_regions(self.page, self.blocks, [], engine, self.warnings)
        self.assertEqual([e["task"] for e in events], ["layout"] + ["formula"] * 3)
        self.assertEqual(self.blocks[0]["content"], "Original")
        self.assertTrue(all(b["review"] for b in self.blocks[1:]))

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

    def test_embedded_image_routes_table_and_chart_despite_partial_grid(self):
        self.blocks.append({"kind": "figure", "bbox": [0.1, 0.2, 0.9, 0.9]})
        grid = SimpleNamespace(bbox=(25, 45, 40, 55), rows=[])

        def layout(image):
            yield "table", (10, 20, 90, 60), "", 0.95
            yield "chart", (10, 60, 90, 90), "", 0.9

        def parse(image):
            self.assertEqual(image.size, (80, 40))
            yield "table", (0, 0, 80, 40), "<table/>", None

        engine = Specialists(
            {"layout": ("layout", lambda: layout), "table": ("parser", lambda: parse)}
        )
        events = route_regions(
            self.page, self.blocks, [(grid, [])], engine, self.warnings
        )
        self.assertEqual(
            [e["task"] for e in events], ["ocr", "layout", "table", "chart"]
        )
        self.assertEqual(events[-1]["status"], "unavailable")
        self.assertEqual(self.blocks[-1]["decision"], 2)
        self.assertEqual(self.blocks[-1]["bbox"], [0.1, 0.2, 0.9, 0.6])

    def test_small_formula_only_escalates_uncertain_crop(self):
        self.page.chars = [{"text": "∑"}]

        def layout(image):
            yield "formula", (0, 20, 50, 40), "", 0.99
            yield "formula", (0, 50, 40, 70), "", 0.99

        def small(image):
            yield (
                "equation",
                (0, 0, *image.size),
                "x" if image.width == 50 else "x_{",
                None,
            )

        def large(image):
            self.assertEqual(image.width, 40)
            yield "equation", (0, 0, *image.size), "x_1", None

        engine = Specialists(
            {
                "layout": ("layout", lambda: layout),
                "formula": ("S", lambda: small),
                "verify_formula": ("L", lambda: large),
            }
        )
        events = route_regions(self.page, self.blocks, [], engine, self.warnings)
        self.assertEqual([e["provider"] for e in events], ["layout", "S", "S", "L"])
        self.assertEqual(events[2]["verification_reason"], "suspect syntax")
        self.assertEqual(events[-1]["small_prediction"], "x_{")
        self.assertFalse(events[-1]["agrees"])
        self.assertEqual([b["content"] for b in self.blocks[1:]], ["x", "x_1"])
        self.assertEqual(self.blocks[-1]["decision"], 3)

    def test_reading_order_between_spanning_headings(self):
        stream = BytesIO()
        canvas = Canvas(stream, pagesize=(480, 360))
        canvas.drawCentredString(240, 330, "Chapter One")
        for column, x in [("First", 25), ("Second", 265)]:
            for i in range(4):
                canvas.drawString(x, 285 - i * 30, f"{column} column line {i}")
        canvas.drawCentredString(240, 150, "Another heading")
        canvas.drawString(25, 110, "One")
        canvas.drawString(265, 110, "Two")
        canvas.save()
        with pdfplumber.open(stream) as pdf:
            page = pdf.pages[0]
            lines = column_lines(page, page.extract_text_lines(), [])
        expected = [
            f"{column} column line {i}"
            for column in ("First", "Second")
            for i in range(4)
        ]
        self.assertEqual(
            [line["text"] for line in lines],
            ["Chapter One", *expected, "Another heading", "One Two"],
        )

    def test_offset_columns_ignore_sidebar_and_preserve_word_spaces(self):
        stream = BytesIO()
        canvas = Canvas(stream, pagesize=(480, 360))
        canvas.setFont("Helvetica", 9)
        for i in range(4):
            canvas.drawRightString(245, 310 - i * 15, f"Left hand {i}")
            canvas.drawString(265, 310 - i * 15, f"Right hand {i}")
        canvas.save()
        with pdfplumber.open(stream) as pdf:
            page = pdf.pages[0]
            raw = page.extract_text_lines()
            # Simulate a glyph mapped to two characters. pdfplumber has
            # one entry per character, both referencing the same object.
            glyph = raw[0]["chars"][0]
            glyph["text"] = "Le"
            glyph["x1"] = raw[0]["chars"][1]["x1"]
            raw[0]["chars"][1] = glyph
            sidebar = SimpleNamespace(bbox=(0, 0, 20, 360))
            lines = column_lines(page, raw, [sidebar])
            grid = SimpleNamespace(bbox=(160, 0, 320, 360))
            self.assertEqual(column_lines(page, raw, [grid]), raw)
        self.assertEqual(
            [line["text"] for line in lines],
            [f"{side} hand {i}" for side in ("Left", "Right") for i in range(4)],
        )

    def test_vector_chart_only_routes_printed_labels(self):
        self.page.rects = [{}, {}]

        def layout(image):
            yield "chart", (20, 20, 80, 80), "", 0.95

        def ocr(image):
            self.assertEqual(image.size, (60, 60))
            yield "text", (0, 0, 40, 10), "Units", 0.9

        engine = Specialists(
            {"layout": ("layout", lambda: layout), "ocr": ("ocr", lambda: ocr)}
        )
        events = route_regions(self.page, self.blocks, [], engine, self.warnings)
        self.assertEqual(events[-1]["status"], "unavailable")
        self.assertEqual(events[1]["reason"], "chart labels")
        self.assertEqual(self.blocks[-1]["content"], "Units")
        self.assertTrue(self.blocks[-1]["review"])
        self.assertFalse(any(b["kind"] == "chart" for b in self.blocks))

    def test_raster_grid_preserves_blank_cell_and_word_order(self):
        from unittest.mock import patch

        from adaptive import ruled_image_table
        from PIL import ImageDraw

        image = Image.new("L", (101, 101), 255)
        draw = ImageDraw.Draw(image)
        for pos in (1, 50, 99):
            draw.line((1, pos, 99, pos), fill=0)
            draw.line((pos, 1, pos, 99), fill=0)
        words = [
            ("text", (14, 15, 35, 35), "Net", 1),
            ("text", (37, 15, 59, 35), "value", 1),
            ("text", (95, 95, 120, 115), "($8)", 1),
        ]
        with patch("adaptive.tesseract", return_value=words) as reader:
            self.assertEqual(
                list(ruled_image_table(image)),
                [("table", (1, 1, 100, 100), [["Net value", ""], ["", "($8)"]], None)],
            )
            self.assertEqual(
                list(ruled_image_table(Image.new("L", (100, 100), 255))), []
            )
            reader.assert_called_once()


class ConsolidationTests(TestCase):
    def test_selective_formula_routing(self):
        from adaptive import needs_verification

        for latex in ("x\\ ", r"z_{\parallel}(u)", r"x_{\ l}", r"x==\frac{1}{2}"):
            self.assertTrue(needs_verification(latex, 0.99), latex)
        for latex in (r"z_{\parallel}", r"x\\", r"x_{1}(u)"):
            self.assertFalse(needs_verification(latex, 0.99), latex)
        for latex in ("W=10", "-A", r"v=\omega/k"):
            self.assertFalse(needs_verification(latex, 0.6), latex)
            self.assertTrue(needs_verification(latex, 0.49), latex)
        for latex in (r"x_{1}", "f(x)", r"x=\unknown", "a=b=c"):
            self.assertTrue(needs_verification(latex, 0.6), latex)

    def test_suspicious_scripts(self):
        from adaptive import needs_verification

        for latex in (r"m_{( )}", r"x^{}", r"x^{()}"):
            self.assertTrue(needs_verification(latex, 0.98))
        for latex in (r"m_{0}", r"f()", r"x^{(2)}"):
            self.assertFalse(needs_verification(latex, 0.98))

    def test_consolidation_keeps_disagreement_for_review(self):
        page = SimpleNamespace(
            bbox=(0, 0, 100, 100),
            width=100,
            height=100,
            curves=[],
            chars=[],
            lines=[1] * 4,
            to_image=lambda resolution: SimpleNamespace(
                original=Image.new("RGB", (100, 100))
            ),
        )
        original = [["Name", "Amount"], ["Cost", "-20"], ["Net", "50"]]
        blocks = [
            {
                "kind": "table",
                "method": "native",
                "content": original,
                "bbox": [0, 0, 1, 1],
            }
        ]
        html = "<table><tr><th>Name</th><th>Amount</th></tr><tr><td>Cost</td><td>20</td></tr><tr><td>Net</td><td>50</td></tr></table>"

        def layout(image):
            yield "table", (0, 0, 100, 100), "", 0.98

        def parse(image):
            yield "table", (0, 0, 100, 100), html, None

        warnings = []
        events = route_regions(
            page,
            blocks,
            [],
            Specialists(
                {
                    "layout": ("detect", lambda: layout),
                    "table": ("parse", lambda: parse),
                }
            ),
            warnings,
        )
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["content"][1][1], "-20")
        self.assertEqual(events[-1]["status"], "native retained")
        alternative = events[-1]["alternatives"][0]
        self.assertEqual(alternative["differences"], [[1, 1]])
        self.assertEqual(alternative["content"], html)
        self.assertIn("disagreement", warnings[-1])

    def test_partial_or_distinct_tables_stay_separate(self):
        from adaptive import matching_table

        bbox = [0, 0, 1, 1]
        cells = [["A", "B"], ["1", "2"]]
        blocks = [{"kind": "table", "method": "native", "bbox": bbox, "content": cells}]
        self.assertIsNotNone(matching_table(blocks, bbox, cells))
        self.assertIsNone(matching_table(blocks, [0, 0, 0.5, 1], cells))
        for value in (
            cells + [["3", "4"]],
            [["A", "B"], ["1", ""]],
            [["A", "B"], ["5", "6"]],
            "<table/>",
            "<table>",
        ):
            self.assertIsNone(matching_table(blocks, bbox, value))


class ContentRoutingTests(TestCase):
    def test_currency_sign_disagreement_is_retained(self):
        stream = BytesIO()
        canvas = Canvas(stream)
        canvas.drawString(42, 700, "Result $1,020.50 × 3% and $100 in sales")
        canvas.save()
        stream.seek(0)
        warnings = []
        blocks = [
            {
                "kind": "text",
                "bbox": [0, 0, 1, 1],
                "content": "Result $1,020.50 × 3% and $100 in sales",
            }
        ]

        def recognize(image):
            yield "equation", (0, 0, *image.size), "1,020.50 × 3%", 0.98

        specialists = Specialists({"financial": ("mobile", lambda: recognize)})
        with pdfplumber.open(stream) as doc:
            events = route_regions(doc.pages[0], blocks, [], specialists, warnings)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["native_expression"], "$1,020.50 × 3%")
        self.assertFalse(events[0]["agrees"])
        self.assertTrue(blocks[-1]["review"])
        self.assertEqual(blocks[-1]["content"], "1,020.50 × 3%")
        self.assertIn("$1,020.50", blocks[0]["content"])
        self.assertIn("currency disagreement", warnings[0])

    def test_structured_equations_only_escalate_in_content_mode(self):
        for content, value, expected in [
            (False, r"\frac{a}{b}", False),
            (True, r"\frac{a}{b}", True),
            (True, "a=b", False),
        ]:
            with self.subTest(content=content, value=value):
                page = SimpleNamespace(
                    bbox=(0, 0, 100, 100),
                    width=100,
                    height=100,
                    chars=[],
                    curves=[],
                    rects=[{}, {}],
                )

                def layout(image):
                    yield "formula", (10, 10, 40, 40), "", 0.99

                def predict(image, answer=value):
                    yield "equation", (0, 0, *image.size), answer, None

                adapters = {
                    "layout": ("layout", lambda: layout),
                    "formula": ("S", lambda: predict),
                    "verify_formula": ("verifier", lambda: predict),
                }
                if content:
                    adapters["financial"] = ("mobile", lambda: predict)
                blocks = [{"kind": "text", "bbox": [0, 0, 1, 0.1], "content": "text"}]
                events = route_regions(
                    page,
                    blocks,
                    [],
                    Specialists(adapters),
                    [],
                    Image.new("RGB", (100, 100)),
                )
                self.assertEqual(
                    blocks[-1].get("provider"), "verifier" if expected else "S"
                )
                if expected:
                    self.assertEqual(events[-1]["small_prediction"], value)
                    self.assertEqual(
                        events[-2]["verification_reason"], "structured math"
                    )
