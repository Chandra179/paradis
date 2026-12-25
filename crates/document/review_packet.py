"""Build a private, prediction-free review packet for a proposed M1b sample."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

import pypdfium2 as pdf
from benchmark import BOOKS
from reference import ACCOUNTING, CALCULUS, COUNTS, EDITIONS, PHYSICS, POLICY, require

FINANCE = "principles-finance"
SOURCES = {**EDITIONS, FINANCE: BOOKS[FINANCE][0]}
# One-based PDF pages. These are proposed review assignments, never ground truth.
ASSIGNMENTS = [
    (ACCOUNTING, "prose", [218, 254, 272, 275, 286, 293, 296, 318, 349, 352]),
    (ACCOUNTING, "table", [216, 217, 261, 264, 287, 304, 306, 359, 374, 555]),
    (PHYSICS, "columns", [452, 453, 454, 457, 459]),
    (PHYSICS, "diagram", [404, 406, 410, 412, 425]),
    (PHYSICS, "equation", [408, 415, 423, 428, 443]),
    (CALCULUS, "equation", [403, 404, 405, 407, 448]),
    (FINANCE, "chart", [365, 372, 375, 463, 524]),
    (FINANCE, "footnote", [255, 311, 312, 340, 368]),
]
TEMPLATES = {
    "prose": {"text": ""},
    "table": {"rows": [], "negative": []},
    "columns": {"order": [[None, ""] for _ in range(8)]},
    "equation": {"latex": ""},
    "diagram": {"figure": "", "caption_box": None, "caption_start": ""},
    "footnote": {"text": "", "marker": [None, ""]},
    "chart": {
        "title": "",
        "axes": ["", ""],
        "printed_ticks": [[], []],
        "printed_annotations": [],
        "estimated_points": [],
    },
}


def check_selection(assignments):
    seen = set()
    counts = Counter()
    for book, kind, pages in assignments:
        require(book in SOURCES and kind in TEMPLATES, "unknown book or category")
        excluded = set(BOOKS[book][1]) if book in BOOKS else set()
        excluded.update({ACCOUNTING: [104], PHYSICS: [56]}.get(book, []))
        for n in pages:
            require(
                type(n) is int and n > 0 and n not in excluded,
                "invalid or development page",
            )
            require((book, n) not in seen, "duplicate page")
            seen.add((book, n))
            counts[kind] += 1
    require(counts == COUNTS, "wrong category counts")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build(books, output):
    check_selection(ASSIGNMENTS)
    for book, expected in SOURCES.items():
        require(digest(books / (book + ".pdf")) == expected, f"wrong edition of {book}")
    output.mkdir(exist_ok=False)
    entries = []
    for book in SOURCES:
        with pdf.PdfDocument(books / (book + ".pdf")) as doc:
            for source, kind, pages in ASSIGNMENTS:
                if source != book:
                    continue
                for n in pages:
                    path = output / f"{book}-{n}.png"
                    page = doc[n - 1]
                    try:
                        image = page.render(scale=2).to_pil()
                        image.save(path)
                    finally:
                        page.close()
                    entries.append(
                        {
                            "book": book,
                            "page": n,
                            "kind": kind,
                            "image": path.name,
                            "sha256": digest(path),
                        }
                    )
    manifest = {
        "version": "m1b-candidate-2",
        "status": "unreviewed",
        "sources": SOURCES,
        "dpi": 144,
        "policy": POLICY,
        "pages": entries,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    labels = [
        dict(
            book=r["book"],
            page=r["page"],
            kind=r["kind"],
            review="pending",
            box=None,
            **TEMPLATES[r["kind"]],
        )
        for r in entries
    ]
    (output / "annotations.json").write_text(json.dumps(labels, indent=2) + "\n")
    (output / "README.txt").write_text(
        "Unreviewed development packet. Keep private. Work from the PNGs without predictions.\n"
        "Save a separate copy of annotations.json for each reviewer. Record the reviewer ID and review date separately.\n"
        "Mark a region in normalized [left, top, right, bottom] coordinates from the top left. "
        "Use the same convention for caption, marker and anchor boxes.\n"
        "Transcribe visible text and signs exactly. Include blank table cells and zero-based negative cell indices. "
        "Use four [box, text] anchors per column, left column first. Omit terminal punctuation in LaTeX.\n"
        "Keep estimated chart points separate from printed ticks. Flag unsuitable or ambiguous pages for replacement. "
        "Reconcile reviewer differences before freezing a new reference. Do not score this draft as m1b-1.\n"
    )


def verify(output, expected):
    """Check the private packet against the independently stored public manifest."""
    require(
        json.loads((output / "manifest.json").read_text()) == expected,
        "manifest changed",
    )
    labels = json.loads((output / "annotations.json").read_text())
    require(len(labels) == len(expected["pages"]), "missing assignments")
    for row, entry in zip(labels, expected["pages"], strict=True):
        require(
            all(row[k] == entry[k] for k in ("book", "page", "kind")),
            "wrong assignment",
        )
        require(
            digest(output / entry["image"]) == entry["sha256"],
            f"changed render: {entry['image']}",
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("books", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="check an existing packet and the original editions",
    )
    args = parser.parse_args()
    if args.verify_only:
        for book, expected in SOURCES.items():
            require(
                digest(args.books / (book + ".pdf")) == expected,
                f"wrong edition of {book}",
            )
    else:
        build(args.books, args.output)
    manifest = Path(__file__).resolve().parents[2] / "docs/results/m1b-candidate-2.json"
    verify(args.output, json.loads(manifest.read_text()))
    print("Verified 50 page assignments and image hashes. Labels still require review.")
