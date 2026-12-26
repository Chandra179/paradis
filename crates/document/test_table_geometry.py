"""Synthetic evidence and rejection cases, independent of the book labels."""

from types import SimpleNamespace
from unittest import TestCase

from PIL import Image
from table_geometry import geometry_tables


def word(text, x, y, width=0.08):
    return {
        "kind": "text",
        "provider": "tesseract",
        "method": "specialist",
        "content": text,
        "bbox": [x, y, x + width, y + 0.04],
    }


class GeometryTests(TestCase):
    def setUp(self):
        self.page = SimpleNamespace(width=100, height=100, bbox=(10, 20, 110, 120))
        self.events = []
        self.blocks = [{"kind": "figure", "bbox": [0, 0, 1, 1]}]
        self.image = Image.new("L", (100, 100), 255)

    def apply(self, retry=None):
        geometry_tables(
            self.page, self.blocks, self.events, lambda: self.image, retry, []
        )

    def test_headers_and_financial_signs(self):
        self.blocks.extend(
            [
                word("Annual", 0.48, 0.1, 0.32),
                word("Cost (%)", 0.39, 0.2),
                word("Revenue", 0.78, 0.2),
            ]
        )
        for y, label, cost, amount in [
            (0.3, "First", "−2%", "(£90)"),
            (0.4, "Second", "+5%", "€400"),
        ]:
            self.blocks.extend(
                [word(label, 0.1, y), word(cost, 0.39, y), word(amount, 0.78, y)]
            )
        self.apply()
        result = self.blocks[-1]
        self.assertEqual(
            result["content"][1:],
            [["First", "−2%", "(£90)"], ["Second", "+5%", "€400"]],
        )
        self.assertEqual(result["header_paths"][1], ["Annual", "Cost (%)"])
        self.assertEqual(result["merged_header"]["columns"], [1, 2])
        self.assertTrue(result["review"])
        self.assertEqual(result["cell_sources"][1][2], [6])
        self.assertEqual(self.events[result["decision"]]["region"], [10, 20, 110, 120])
        self.apply()
        self.assertEqual(len(self.events), 1)

    def test_no_number_fusion_or_guessed_amounts(self):
        for i, text in enumerate(["12", "15", "17", "?"]):
            y = 0.1 + i * 0.1
            self.blocks.extend([word("Entry", 0.1, y), word(text, 0.7, y)])
        self.blocks.extend(
            [word("Entry", 0.1, 0.5), word("4", 0.7, 0.5), word("5", 0.79, 0.5)]
        )
        self.apply()
        self.assertEqual(
            self.blocks[-1]["content"][-2:], [["Entry", "?"], ["Entry", "4 5"]]
        )

    def test_prose_and_unconfirmed_retry(self):
        for i in range(6):
            self.blocks.append(word("Just text", 0.05, 0.1 + i * 0.1))
        self.apply(lambda _: [("text", (80, 10, 90, 14), "300", 0.8)])
        self.assertEqual(len(self.blocks), 7)
        self.assertEqual(self.events[-1]["outputs"], 0)

    def test_retry_sources_and_native_priority(self):
        for i in range(6):
            self.blocks.append(word("Entry", 0.05, 0.1 + i * 0.1))

        def retry(_):
            for y in range(10, 70, 10):
                yield "text", (70, y, 76, y + 4), "$", 0.9
                yield "text", (78, y, 85, y + 4), "100", 0.8

        self.blocks.append({"kind": "table", "method": "native", "bbox": [0, 0, 1, 1]})
        self.apply(retry)
        self.assertFalse(self.events)
        self.blocks.pop()
        self.apply(retry)
        self.assertEqual(self.blocks[-1]["content"][0], ["Entry", "$100"])
        self.assertEqual(self.blocks[-1]["cell_sources"][0][1], [7, 8])
        self.assertEqual(self.events[0]["outputs"], 12)

    def test_aligned_equations_and_rule_only_row(self):
        for i, row in enumerate(
            [
                ("Assets", "=", "Debt", "+", "Equity"),
                ("−$10", "=", "+$0", "+", "−$10"),
                ("$30", "=", "$10", "+", "$20"),
            ]
        ):
            for col, value in enumerate(row):
                self.blocks.append(word(value, 0.05 + 0.2 * col, 0.1 + 0.13 * i))
        self.apply()
        self.assertEqual(
            self.blocks[-1]["content"][1], ["−$10", "=", "+$0", "+", "−$10"]
        )

    def test_underline_does_not_move_total(self):
        for i, text in enumerate(["10", "15", "25"]):
            y = 0.1 + i * 0.1
            self.blocks.extend([word("Entry", 0.1, y), word(text, 0.7, y)])
        self.blocks.append(word("_", 0.7, 0.25))
        self.apply()
        self.assertEqual(self.blocks[-1]["content"][-1], ["Entry", "25"])
        self.assertEqual(len(self.blocks[-1]["content"]), 3)

    def test_ticks_above_chart_captions_are_not_a_grid(self):
        for i, (left, right) in enumerate(
            [("I I T", "1"), ("0.5 15 0.5 1", "15"), ("Time (s)", ""), ("Velocity", "")]
        ):
            y = 0.1 + i * 0.1
            self.blocks.append(word(left, 0.1, y))
            if right:
                self.blocks.append(word(right, 0.7, y))
        self.apply()
        self.assertFalse(self.events)

    def test_sparse_ledger_keeps_unassigned_cells_empty(self):
        self.blocks.extend([word("Debit", 0.45, 0.1), word("Credit", 0.8, 0.1)])
        for i, amount in enumerate(["100", "70", "40", "30"]):
            y = 0.2 + i * 0.1
            self.blocks.extend(
                [word("Entry", 0.05, y), word(amount, 0.45 if i % 2 else 0.8, y)]
            )
        self.apply()
        table = self.blocks[-1]
        self.assertEqual(table["content"][1], ["Entry", "", "100"])
        self.assertEqual(table["cell_sources"][1][1], [])
        self.assertEqual(table["header_paths"], [[], ["Debit"], ["Credit"]])

    def test_failed_retry_records_warning_and_keeps_page(self):
        def failure(_):
            raise OSError("OCR unavailable")

        for i in range(6):
            self.blocks.append(word("Entry", 0.05, 0.1 + i * 0.1))
        warnings = []
        geometry_tables(
            self.page, self.blocks, self.events, lambda: self.image, failure, warnings
        )
        self.assertEqual(self.events[0]["status"], "failed")
        self.assertEqual(warnings, ["right column retry failed"])
        self.assertEqual(len(self.blocks), 7)

    def test_ticks_with_only_one_axis_label(self):
        for i, (left, right) in enumerate(
            [("I I T", "1"), ("0.5 15 0.5 1", "15"), ("Time (s)", "")]
        ):
            y = 0.1 + i * 0.1
            self.blocks.append(word(left, 0.1, y))
            if right:
                self.blocks.append(word(right, 0.7, y))
        self.blocks.append(word("I", 0.2, 0.1))
        self.apply()
        self.assertFalse(self.events)

    def test_chart_has_priority(self):
        self.blocks.append({"kind": "chart", "bbox": [0, 0, 1, 1]})
        for i in range(3):
            self.blocks.extend(
                [word("Label", 0.1, 0.1 + i * 0.1), word("10", 0.7, 0.1 + i * 0.1)]
            )
        self.apply()
        self.assertFalse(self.events)

    def incomplete(self):
        self.blocks.extend([word("Price", 0.45, 0.1), word("Cost", 0.8, 0.1)])
        for i in range(4):
            y = 0.2 + i * 0.1
            self.blocks.extend([word("Entry", 0.05, y), word("100", 0.45, y)])
            if i != 1:
                self.blocks.append(word("(50)", 0.8, y))

    @staticmethod
    def retry_words(amount):
        for i in range(5):
            y = 10 + i * 10
            if i:
                yield "text", (5, y, 13, y + 4), "1| Entry", 0.8
            yield "text", (45, y, 53, y + 4), "100" if i else "Price", 0.8
            yield "text", (80, y, 88, y + 4), amount if i else "Cost", 0.8

    def test_selective_retry_and_paddle_conflict(self):
        self.incomplete()
        count = len(self.blocks)
        checker = SimpleNamespace(
            adapters={"table_check": ("mobile", None)},
            run=lambda *_: self.retry_words("50"),
        )
        geometry_tables(
            self.page,
            self.blocks,
            self.events,
            lambda: self.image,
            lambda _: self.retry_words("(50)"),
            [],
            lambda: self.image,
            checker,
        )
        grid = self.blocks[-1]
        self.assertEqual(grid["content"][2], ["Entry", "100", "(50)"])
        self.assertEqual(grid["cell_sources"][2][2], [count])
        self.assertEqual(self.events[0]["outputs"], 1)
        self.assertTrue(self.events[1]["conflict"])
        self.assertEqual(self.events[1]["outputs"], 0)
        self.assertEqual(len(self.blocks), count + 2)
        self.assertTrue(grid["review"])

    def test_no_replacement_when_sign_changes(self):
        self.incomplete()
        self.apply(lambda _: self.retry_words("50"))
        self.assertTrue(self.events[0]["conflict"])
        self.assertEqual(self.blocks[-1]["content"][2][2], "")
        self.assertIn("incomplete column", self.blocks[-1]["validation"])

    def test_clean_grid_does_not_render_retry(self):
        self.incomplete()
        self.blocks.append(word("(50)", 0.8, 0.3))
        geometry_tables(
            self.page,
            self.blocks,
            self.events,
            lambda: self.image,
            self.fail,
            [],
            self.fail,
        )
        self.assertEqual(len(self.events), 1)
