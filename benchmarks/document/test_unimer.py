"""Tests with generated records. The UniMER archive stays external."""

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import unimer


class UniMERTest(unittest.TestCase):
    def test_layout_and_latex_are_independent(self):
        transcription = {"labels": ["image", "formula_number"], "raw": r"\[ x_{2} \]"}
        missed = unimer.measure(transcription, "x _ { 2 }")
        self.assertEqual(missed, (False, True, 0))
        wrong = unimer.measure({"labels": ["Equation"], "raw": ""}, "x")
        self.assertEqual(wrong, (True, False, 1))
        self.assertEqual(
            unimer.summarize([missed, wrong])["latex_mean_normalized_edit_distance"],
            0.5,
        )

    def test_formatting(self):
        self.assertEqual(unimer.unwrap('<p><math display="block">x</math></p>'), "x")
        self.assertEqual(unimer.normalize(r"\mathrm { a b } + x"), r"\mathrm{ab}+x")
        self.assertNotEqual(unimer.normalize("x y"), "xy")
        self.assertNotEqual(unimer.normalize("x^2"), unimer.normalize("x^{2}"))
        self.assertEqual(
            unimer.measure({"labels": ["inline_formula"], "raw": "x+1"}, "x-1"),
            (True, False, 1 / 3),
        )

    def test_sparse_filenames_and_complete_pairing(self):
        with (
            zipfile.ZipFile(io.BytesIO(), "w") as archive,
            tempfile.TemporaryDirectory() as tmp,
        ):
            folder = Path(tmp)
            for split in unimer.SPLITS:
                archive.writestr(f"UniMER-Test/{split}.txt", "wrong\n\nx\n")
                archive.writestr(f"UniMER-Test/{split}/0000002.png", b"")
            paths = unimer.sample(archive, 1)
            self.assertEqual(paths, unimer.sample(archive, 0))
            self.assertEqual(len(paths), 4)
            for engine in unimer.ENGINES:
                (folder / engine).mkdir()
                for name, batch in unimer.sheets(paths):
                    unimer.save(
                        folder / engine / name,
                        {
                            "dataset": unimer.SHA,
                            "engine": engine,
                            "paths": batch,
                            "targets": [[0, 0, 10, 10]] * 4,
                            "boxes": [],
                        },
                    )
                for path in paths:
                    row = {
                        "engine": engine,
                        "path": path,
                        "labels": [],
                        "raw": "x",
                        "dataset": unimer.SHA,
                    }
                    target = folder / engine / (path.replace("/", "-") + ".json")
                    target.write_text(json.dumps(row))
            result = unimer.score(archive, paths, folder)
            self.assertEqual(result["engines"]["surya"]["all"]["latex_exact"], 4)
            target.write_text(json.dumps({**row, "path": "wrong"}))
            with self.assertRaises(ValueError):
                unimer.score(archive, paths, folder)
            target.unlink()
            with self.assertRaises(FileNotFoundError):
                unimer.score(archive, paths, folder)

    def test_match_boxes_once_at_threshold(self):
        rows = [
            {
                "targets": [[0, 0, 10, 10], [20, 0, 30, 10]],
                "boxes": [
                    ("formula", [0, 0, 5, 10]),
                    ("inline_formula", [0, 0, 5, 10]),
                    ("text", [20, 0, 30, 10]),
                    ("equation", [20, 0, 24, 10]),
                ],
            }
        ]
        result = unimer.layout_score(rows)
        self.assertEqual(
            (result["matched"], result["missed"], result["false_positives"]), (1, 1, 2)
        )
        self.assertEqual(result["recall"], 0.5)
        rows[0]["boxes"] = []
        self.assertIsNone(unimer.layout_score(rows)["precision"])
