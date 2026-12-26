import importlib.util
import unittest

from real_pages import TARGETS, page_score


class ComparisonTest(unittest.TestCase):
    def test_partial_order(self):
        row = page_score(
            [
                {
                    "kind": "text",
                    "content": "Prenatal care beginning. General fertility rate.",
                }
            ],
            0,
        )
        self.assertEqual(
            (row["text_anchors"], row["ordered_pairs"], row["visible_pairs"]), (2, 0, 1)
        )
        self.assertFalse(row["located"])

    def test_figure_is_not_chart(self):
        block = {"kind": "figure", "bbox": TARGETS[0][1], "content": "13.9 13.9"}
        row = page_score([block], 0)
        self.assertTrue(row["generic_figure"])
        self.assertFalse(row["located"])
        self.assertEqual(row["bar_values_present"], 0)
        block["kind"] = "chart"
        self.assertEqual(page_score([block], 0)["bar_values_present"], 1)
        block["bbox"] = TARGETS[2][1]
        self.assertTrue(page_score([block], 2)["chart_false_alarm"])

    def test_amount_grid(self):
        block = {
            "kind": "table",
            "bbox": TARGETS[3][1],
            "content": "<table><tr><td>Sales</td><td>$3,250</td></tr></table>",
        }
        self.assertEqual(page_score([block], 3)["correct_amount_cells"], 1)

    @unittest.skipUnless(importlib.util.find_spec("math_verify"), "optional scorer")
    def test_symbolic_check(self):
        from equivalence import check

        self.assertTrue(check("x+x", "2x"))
        self.assertFalse(check("x+1", "x-1"))
        self.assertFalse(check("y=x", "x"))
        self.assertIsNone(check("x", r"\frac{"))
