"""Check the restored reserve packet against the published pilot results."""

import hashlib
import io
import json
import sys
import unittest
from pathlib import Path
from zipfile import ZipFile

from reserve import LABELS, RESULTS
from review_packet import TEMPLATES


class PacketTests(unittest.TestCase):
    def test_archive_has_matching_labels_and_blank_review_packet(self):
        archive = PACKET
        report = json.loads((RESULTS / "m1b-reserve-1.json").read_bytes())
        with ZipFile(archive) as packet:
            self.assertEqual(json.loads(packet.read("summary.json")), report)
            self.assertEqual(
                hashlib.sha256(packet.read("labels.json")).hexdigest(), LABELS
            )
            self.assertEqual(
                hashlib.sha256(packet.read("input.pdf")).hexdigest(),
                report["input_sha256"],
            )
            review = packet.read("blind-review.zip")
        with ZipFile(io.BytesIO(review)) as blank:
            assignments = json.loads(blank.read("manifest.json"))["pages"]
            rows = json.loads(blank.read("annotations.json"))
            names = {"annotations.json", "README.txt", "manifest.json"}
            for target, assignment, row in zip(
                report["pages"], assignments, rows, strict=True
            ):
                self.assertEqual(
                    row,
                    dict(
                        **target,
                        review="pending",
                        box=None,
                        **TEMPLATES[target["kind"]],
                    ),
                )
                self.assertEqual(target, {k: assignment[k] for k in target})
                names.add(assignment["image"])
                self.assertEqual(
                    hashlib.sha256(blank.read(assignment["image"])).hexdigest(),
                    assignment["sha256"],
                )
            self.assertCountEqual(blank.namelist(), names)


if __name__ == "__main__":
    PACKET = Path(sys.argv.pop(1))
    unittest.main()
