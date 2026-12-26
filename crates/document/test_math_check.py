from unittest import TestCase

from adaptive import verification_reason
from math_check import compare


class MathChecks(TestCase):
    def test_format(self):
        for a, b in [
            (r"P=\frac{1}{2}v", r"P={\frac{1}{2}}v"),
            (r"E_\lambda", r"E_{\lambda}"),
            (r"v=\sqrt{\frac{B}{p}}", r"v={\sqrt{\frac{B}{p}}}"),
            (r"a/b", r"a\big/b"),
        ]:
            self.assertEqual(compare(a, b), "formatting only")

    def test_keep_changes(self):
        for a, b in [
            (r"a=b", r"a\equiv b"),
            ("v", "w"),
            ("kg/m", "kgm"),
            ("x_1", "x_2"),
            ("x^{12}", "x^12"),
            ("x+y", "x-y"),
            ("10.49", "110.49"),
            (r"\frac{1}{2}", r"\frac{2}{1}"),
            (r"\frac{a}{bc}", r"\frac{a}{b}c"),
            (r"x^{\frac{1}{2}}", r"x^\frac{1}{2}"),
            (r"\frac{\frac{a}{b}}{c}", r"\frac\frac{a}{b}{c}"),
        ]:
            self.assertEqual(compare(a, b), "review difference")

    def test_missing_backslash(self):
        value = r"\rho\equiv\textstyle{frac{m}{V}}"
        self.assertEqual(verification_reason(value, 0.99), "missing fraction command")
        self.assertEqual(compare(r"\rho=\frac{m}{V}", value), "invalid or missing")
        self.assertIsNone(verification_reason(r"\rho=\frac{m}{V}", 0.99))
