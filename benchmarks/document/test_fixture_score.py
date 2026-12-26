import unittest

from fixture_score import score


class FixtureScoreTest(unittest.TestCase):
    def test_text_is_not_a_structured_match(self):
        pages = [
            {
                "seconds": 0,
                "blocks": [{"kind": "text", "content": "Year Revenue Income 120 135"}],
            }
            for _ in range(4)
        ]
        result = score("image", pages)
        self.assertEqual(result["correct_table_cells_of_9"], 0)
        self.assertFalse(result["bar_chart_labeled"])
        self.assertFalse(result["equation_labeled"])

    def test_positional_cells_and_chart_false_positives(self):
        pages = [{"seconds": 0, "blocks": []} for _ in range(4)]
        pages[1]["blocks"].append(
            {
                "kind": "table",
                "content": "<table><tr><th>Year</th><th>Income</th></tr></table>",
            }
        )
        for i in (2, 3):
            pages[i]["blocks"].append({"kind": "chart", "content": ""})
        result = score("image", pages)
        self.assertEqual(result["correct_table_cells_of_9"], 1)
        self.assertEqual(result["other_pages_labeled_chart"], 1)
        self.assertTrue(result["bar_chart_labeled"])
