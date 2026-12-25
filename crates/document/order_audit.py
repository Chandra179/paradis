"""Post-hoc section-order diagnostic for the five m1b-dev-3 column pages."""

import argparse
import json
from pathlib import Path

from fresh import VERSION, load_rows, save, verify_packet
from reference import PHYSICS, require
from review_packet import digest
from score import read_page, score_target

# Approximate heading tops from visual review of the 792-point source pages.
# These annotations never enter extraction or the original benchmark score.
HEADINGS = {658: 162, 659: 238, 662: 156}


def section_order(anchors, heading):
    """Finish both columns above a section heading before starting below it."""
    return sorted(
        anchors, key=lambda pair: (pair[0][1] >= heading, pair[0][0] >= 0.5, pair[0][1])
    )


def audit(root, labels):
    rows = load_rows(labels)
    verify_packet(root)
    source = digest(root / "input.pdf")
    runs = {}
    for mode in ("native", "tesseract"):
        folder = root / mode
        doc = json.loads((folder / "document.json").read_text())
        require(
            doc["complete"]
            and doc["config"]["source_sha256"] == source
            and len(doc["pages"]) == len(rows),
            "unrelated run",
        )
        pages = []
        for i, row in enumerate(rows):
            if row["kind"] != "columns":
                continue
            require(row["book"] == PHYSICS, "unexpected book")
            blocks = read_page(folder, doc, i)["blocks"]
            original = score_target(row, blocks)
            heading = HEADINGS.get(row["page"])
            order = section_order(row["order"], heading / 792 if heading else 1)
            revised = score_target(row | {"order": order}, blocks)
            require(
                original["matches"]
                == [revised["matches"][order.index(a)] for a in row["order"]],
                "anchor assignments changed",
            )
            pages.append(
                {
                    "page": row["page"],
                    "heading_top_pt": heading,
                    "anchors": sum(bool(m["blocks"]) for m in original["matches"]),
                    "pairs_found": original["found"],
                    "original_correct": original["correct"],
                    "section_correct": revised["correct"],
                }
            )
        runs[mode] = {
            "pages": pages,
            "totals": {
                k: sum(p[k] for p in pages)
                for k in (
                    "anchors",
                    "pairs_found",
                    "original_correct",
                    "section_correct",
                )
            },
        }
    return {
        "version": VERSION,
        "scope": "Post-hoc AI section audit, pending independent review. Original scores unchanged.",
        "input_sha256": source,
        "runs": runs,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    save(args.output / "order-audit.json", audit(args.output, args.labels))
