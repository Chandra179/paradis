from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from formula_audit import keyed, summarize


class FormulaAuditTests(TestCase):
    def test_missing_operator_is_a_source_error_despite_matching_crop(self):
        row = {
            "book": "physics",
            "page": 1,
            "reference": r"\theta_1",
            "selected": r"\theta_{1}",
            "reason": None,
        }
        crop = summarize([row], ["selected"], "reason")
        self.assertEqual(crop["selected"], {"strict": 0, "presentation": 1})
        row["reference"] = r"\tan\theta_1"
        source = summarize([row], ["selected"], "reason")
        self.assertEqual(source["unchecked_mismatches"], 1)
        self.assertEqual(source["selected"]["presentation"], 0)

    def test_reject_duplicate_predictions(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "run.jsonl"
            path.write_text('{"key":"a"}\n')
            with self.assertRaisesRegex(ValueError, "duplicate result"):
                keyed([path, path])
