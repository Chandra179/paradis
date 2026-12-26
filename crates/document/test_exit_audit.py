"""Regression tests for the separate, retrospective exit-1 diagnostics."""

from unittest import TestCase

from exit_audit import examine, order_audit, overlap


class AuditTests(TestCase):
    def test_figure_number_and_prefix_must_both_match(self):
        box = [0, 0, 1, 0.5]
        label = [0, 0.5, 1, 0.6]
        ref = {
            "kind": "diagram",
            "box": box,
            "figure": "1.2",
            "caption_box": label,
            "caption_start": "Flow rate",
        }
        link = {"bbox": label, "text": "FIGURE 1.2 Flow rate over time"}
        blocks = [{"kind": "figure", "bbox": box, "link": link, "review": True}]
        result = examine(ref, blocks, "")
        self.assertFalse(result["strict"])
        self.assertTrue(result["prefix"])
        for bad in ("FIGURE 1.3 Flow rate", "FIGURE 1.2 Flow rates"):
            link["text"] = bad
            self.assertFalse(examine(ref, blocks, "")["prefix"])

    def test_small_marker_must_be_in_the_reference_region(self):
        note = [0, 0.9, 1, 1]
        ref = {
            "kind": "footnote",
            "box": note,
            "marker": [[0.5, 0.1, 0.52, 0.12], "4"],
            "text": "4 A note",
        }
        link = {"bbox": [0.505, 0.105, 0.515, 0.115], "text": "4"}
        blocks = [
            {
                "kind": "text",
                "content": "4 A note",
                "review": True,
                "bbox": note,
                "link": link,
            }
        ]
        self.assertAlmostEqual(overlap(link["bbox"], ref["marker"][0]), 0.25)
        self.assertTrue(examine(ref, blocks, "")["contained"])
        link["bbox"] = [0.2, 0.1, 0.21, 0.11]
        self.assertFalse(examine(ref, blocks, "")["contained"])

    def test_line_check_requires_exact_unique_text(self):
        order = [([0, i / 10, 1, i / 10 + 0.01], str(i)) for i in range(8)]
        ref = {"page": 150, "order": order}
        blocks = [
            {"kind": "text", "bbox": box, "content": s, "review": False}
            for box, s in order
        ]
        blocks[0]["bbox"] = [0, 0.002, 1, 0.008]
        result = order_audit(ref, blocks)
        self.assertEqual(result["frozen"], 21)
        self.assertEqual(result["with_two_line_checks"], 28)
        blocks[0]["content"] = "1"
        self.assertEqual(order_audit(ref, blocks)["with_two_line_checks"], 21)

    def test_missing_top_tick_changes_label_and_point_decision(self):
        from score import score_target

        # Physics p. 123. Perturb one point by 0.55 m/s to isolate the effect.
        box = [0, 0, 1, 1]
        xs = [0, 0.5, 1, 1.5]
        ys = [-6, -4, -2, 0, 2, 4, 6]
        ref = {
            "book": "physics",
            "page": 123,
            "kind": "chart",
            "title": "(a) Velocity",
            "box": box,
            "axes": ["Time (s)", "v(t) (m/s)"],
            "printed_annotations": [],
            "estimated_points": [[0, 3], [0.5, 0], [1.5, -6]],
            "printed_ticks": [xs, ys],
        }
        candidate = {**ref, "estimated_points": [[0, 3.55], [0.5, 0], [1.5, -6]]}
        blocks = [{"kind": "chart", "review": True, "bbox": box, "content": candidate}]
        recorded = score_target({**ref, "printed_ticks": [xs, ys[:-1]]}, blocks)
        corrected = score_target(ref, blocks)
        self.assertEqual((recorded["labels_correct"], recorded["correct"]), (False, 2))
        self.assertEqual((corrected["labels_correct"], corrected["correct"]), (True, 3))
