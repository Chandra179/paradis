"""Financial geometry regression and abstention checks."""

from types import SimpleNamespace
from unittest import TestCase

from native_rows import _amount, _native_candidate, _year_band, recover_native_rows


class NativeRowsTests(TestCase):
    def setUp(self):
        self.values = [
            ["Assets (in millions)", None, None],
            ["", "2024", "2023"],
            ["A\nB\nC\nD", None, None],
        ]
        self.table = SimpleNamespace(
            bbox=(10, 10, 200, 100),
            rows=[
                None,
                SimpleNamespace(
                    cells=[(10, 20, 100, 30), (100, 20, 150, 30), (150, 20, 200, 30)]
                ),
                SimpleNamespace(cells=[(10, 30, 200, 100), None, None]),
            ],
        )
        self.words = []
        for i, label in enumerate(["A", "B", "C", "D"]):
            for x, text in [(20, label), (120, "(50)"), (170, "22")]:
                self.words.append(self.word(x, 40 + i * 10, text))
        self.band = _year_band(self.table, self.values)

    @staticmethod
    def word(x, y, text):
        return {"text": text, "x0": x, "x1": x + 10, "top": y, "bottom": y + 8}

    def test_clipped_header_and_duplicate_year_rejected(self):
        self.values[1][1] = "2023"
        self.assertIsNone(_year_band(self.table, self.values))
        self.values[1][1] = "2024"
        self.table.rows[-1].cells[0] = (10, 30, 100, 100)
        self.assertIsNone(_year_band(self.table, self.values))

    def test_normal_table_is_untouched(self):
        self.values[-1] = ["A\nB\nC\nD", "5", "6"]
        self.assertIsNone(_year_band(self.table, self.values))

    def test_detached_currency_and_preservation(self):
        self.words.append(self.word(105, 40, "$"))
        page = SimpleNamespace(
            bbox=(0, 0, 200, 100),
            width=200,
            height=100,
            crop=lambda *a, **kw: SimpleNamespace(
                extract_words=lambda: self.words[::-1]
            ),
        )
        block = {
            "kind": "table",
            "bbox": [0.05, 0.1, 1, 1],
            "content": self.values,
            "method": "native",
        }
        events = []
        recover_native_rows(page, [(self.table, self.values)], [block], events)
        self.assertEqual(events[0]["prior_grid"], self.values)
        self.assertTrue(block["review"])
        self.assertEqual(block["content"][1], ["A", "$(50)", "22"])
        self.assertEqual(
            block["financial_columns"][0],
            {"year": "2024", "currency_symbol": "$", "scale": "millions"},
        )
        self.assertIsNone(block["financial_columns"][1]["currency_symbol"])
        self.assertEqual(block["word_sources"][1][1][0]["box"], [105, 40, 115, 48])

    def test_ambiguous_or_invalid_amount(self):
        for word in (
            self.word(135, 40, "7"),
            self.word(146, 40, "9"),
            self.word(112, 85, "33"),
        ):
            self.assertIsNone(_native_candidate([*self.words, word], self.band, ""))
        for text in ["1,23", "500)", "(-8)", "(9", "-", "$10$"]:
            self.assertFalse(_amount(text))
        for text in ["$(500)", "(£1,234.00)", "−8", "0", "4.5%"]:
            self.assertTrue(_amount(text))

    def test_empty_cell_is_not_zero(self):
        candidate = _native_candidate(
            self.words[:-1], self.band, "in billions and in millions"
        )
        self.assertEqual(candidate["content"][-1], ["D", "(50)", ""])
        self.assertIsNone(candidate["financial_columns"][0]["scale"])

    def test_currency_dash_is_preserved_as_missing(self):
        self.words[-1]["text"] = "—"
        self.words.append(self.word(155, 70, "$"))
        result = _native_candidate(self.words, self.band, "")
        self.assertEqual(result["content"][-1][2], "$—")
        self.assertEqual(result["validation"][-1]["issue"], "printed dash")

    def test_source_check_detects_swapped_year_boxes(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from reportlab.pdfgen.canvas import Canvas
        from rows_trial import verify_boxes

        with TemporaryDirectory() as folder:
            source = Path(folder) / "years.pdf"
            pdf = Canvas(str(source), pagesize=(250, 100))
            pdf.drawString(100, 75, "2024")
            pdf.drawString(180, 75, "2023")
            pdf.save()
            header = [
                [],
                [{"text": "2024", "box": [95, 10, 155, 30]}],
                [{"text": "2023", "box": [175, 10, 225, 30]}],
            ]
            block = {"content": [["", "2024", "2023"]], "word_sources": [header]}
            verify_boxes(source, 0, block, {"rows": {}})
            header[1][0]["box"] = header[2][0]["box"]
            with self.assertRaisesRegex(ValueError, "PDF word mismatch"):
                verify_boxes(source, 0, block, {"rows": {}})
