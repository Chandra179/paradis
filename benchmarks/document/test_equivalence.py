"""Checks for the optional symbolic UniMER scorer."""

import importlib.util
import unittest
from unittest.mock import patch


@unittest.skipUnless(importlib.util.find_spec("math_verify"), "optional scorer")
class EquivalenceTest(unittest.TestCase):
    def test_symbol_case_and_membership(self):
        from equivalence import check

        self.assertIs(check("y=X", "y=x"), False)
        self.assertIs(check(r"x \in \{1,2\}", r"x=\{1,2\}"), False)
        self.assertIs(check("x^2", "x^{2}"), True)

    def test_timeout_is_inconclusive(self):
        from equivalence import TimeoutException, check

        with patch("equivalence.latex2sympy", side_effect=TimeoutException):
            self.assertIsNone(check("x", "y"))
