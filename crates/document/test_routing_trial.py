"""Geometry and transcription must both pass before credit."""

from unittest import TestCase

from routing_trial import assess


class PilotTests(TestCase):
    def test_native_is_not_a_specialist_match(self):
        blocks = [
            {
                "kind": "text",
                "method": "native",
                "bbox": [0, 0, 1, 1],
                "content": "A. $123 × 5%",
            }
        ]
        result = assess(blocks, set(), [0, 0, 1836, 2376], "$123×5%")
        self.assertTrue(result["native_currency"])
        self.assertFalse(result["correct"])

    def test_no_reuse_or_credit_for_partial_detection(self):
        blocks = [
            {
                "kind": "equation",
                "method": "specialist",
                "bbox": [0, 0, 1, 1],
                "content": "a=b",
            }
        ]
        used = set()
        self.assertFalse(assess(blocks, used, [0, 0, 918, 2376], "a=b")["correct"])
        self.assertTrue(assess(blocks, used, [0, 0, 1836, 2376], "a=b")["correct"])
        self.assertFalse(assess(blocks, used, [0, 0, 1836, 2376], "a=b")["found"])
