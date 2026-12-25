"""Keep post-hoc notation checks separate from benchmark credit."""

from unittest import TestCase

from formula_trial import alias_tokens, summarize


class FormulaTrialTests(TestCase):
    def test_aliases_preserve_symbols_and_scope(self):
        for a, b in [
            (r"\operatorname{l n}x", r"\ln x"),
            (r"\overline{{z}}", r"\bar{z}"),
            (r"\widehat{\mathbf{u}}", r"\hat{u}"),
            (r"B{\operatorname{s i n}}(y)", r"B\sin(y)"),
            (r"x^{*}", r"x^*"),
        ]:
            self.assertEqual(alias_tokens(a), alias_tokens(b))
        for a, b in [
            (r"\mathbf{u}", "u"),
            (r"\vec{u}", r"\hat{u}"),
            ("x-y", "x+y"),
            ("x^{ab}", "x^ab"),
            (r"\ln x", r"\lnx"),
            ("m_{()}", "m_0"),
            ("cf(x)", "f(cx)"),
        ]:
            self.assertNotEqual(alias_tokens(a), alias_tokens(b))

    def test_missing_region_and_selective_cost(self):
        row = {
            "kind": "equation",
            "box": [0.1, 0.1, 0.3, 0.2],
            "page": 1,
            "book": "test",
            "latex": "x_0",
        }
        record = {
            "index": 0,
            "best": None,
            "regions": 0,
            "seconds": 2,
            "labelS": {"latex": "x_{()}", "seconds": 1},
            "labelL": {"latex": "x_{0}", "seconds": 10},
        }
        result = summarize([row], [record])
        self.assertEqual(result["localized"], 0)
        self.assertEqual(result["modes"]["detectedS"]["calls"], 0)
        self.assertEqual(result["checks"], 1)
        self.assertEqual(
            result["modes"]["selectiveLabel"],
            {"calls": 2, "seconds": 11, "exact": 0, "presentation": 1, "aliases": 1},
        )
        with self.assertRaises(ValueError):
            summarize([row], [])

    def test_below_threshold_is_not_credit(self):
        row = {
            "kind": "equation",
            "box": [0.1, 0.1, 0.3, 0.2],
            "page": 1,
            "book": "test",
            "latex": "y",
        }
        sample = {"latex": "y", "seconds": 1}
        record = {
            "index": 0,
            "best": ([0.1, 0.1, 0.2, 0.2], 0.96),
            "regions": 1,
            "seconds": 2,
            "labelS": sample,
            "labelL": sample,
            "detectedS": sample,
        }
        result = summarize([row], [record])
        self.assertEqual(result["overlapping"], 1)
        self.assertEqual(result["modes"]["detectedS"]["exact"], 1)
        self.assertEqual(result["detected_exact_localized"], 0)
