"""Validate the private M1b region annotations against the original editions."""

import argparse
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

from benchmark import BOOKS

ACCOUNTING = "principles-financial-accounting"
PHYSICS = "university-physics-volume-1"
CALCULUS = "calculus-volume-1"
EDITIONS = {
    ACCOUNTING: "a98ed7dcb92eec2bd70f32b150aa4f1d3140ad78bb1477e86a31682ec5ac31e5",
    PHYSICS: BOOKS[PHYSICS][0],
    CALCULUS: BOOKS[CALCULUS][0],
}
# Keep textbook excerpts outside git. This digest pins the exact review packet.
RELEASE = "c16e4df21af27ac99f0c0f1a9d9c6d8b67dc08e44339adb61a095449a5e8655b"
COUNTS = {
    "prose": 10,
    "columns": 5,
    "table": 10,
    "equation": 10,
    "chart": 5,
    "diagram": 5,
    "footnote": 5,
}
# Freeze before any predictions. Coverage counts only accepted items.
POLICY = {
    "minimum_coverage_per_category": 0.90,
    "minimum_region_iou": 0.75,
    "maximum_chart_error_fraction_of_axis_span": 0.05,
    "maximum_prose_cer": 0.01,
    "minimum_order_pair_accuracy": 0.98,
    "minimum_table_cell_accuracy": 0.98,
    "minimum_formula_accuracy": 0.95,
    "minimum_caption_link_accuracy": 1.0,
    "minimum_footnote_link_accuracy": 1.0,
    "minimum_printed_chart_label_accuracy": 1.0,
    "minimum_accepted_sign_accuracy": 1.0,
    "minimum_accepted_citation_accuracy": 1.0,
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_box(box):
    require(
        isinstance(box, list)
        and len(box) == 4
        and all(type(x) in (float, int) and math.isfinite(x) for x in box),
        "invalid coordinates",
    )
    left, top, right, bottom = box
    require(
        0 <= left < right <= 1 and 0 <= top < bottom <= 1, "outside or empty region"
    )


def check_target(row):
    check_box(row["box"])
    kind = row["kind"]
    require(kind in COUNTS, "unknown category")
    require(row["review"] == "visual-ai", "unreviewed target")
    if kind == "table":
        rows = row["rows"]
        require(
            rows
            and rows[0]
            and all(
                len(line) == len(rows[0]) and all(isinstance(v, str) for v in line)
                for line in rows
            ),
            "ragged table",
        )
        for i, j in row.get("negative", []):
            require(
                0 <= i < len(rows)
                and 0 <= j < len(rows[i])
                and rows[i][j].startswith(("−", "-", "(")),
                "invalid negative cell",
            )
    elif kind == "columns":
        order = row["order"]
        require(len(order) == 8, "expected eight reading anchors")
        for i, (box, text) in enumerate(order):
            check_box(box)
            require(text.strip() and (box[0] < 0.5) == (i < 4), "wrong column")
            if i % 4:
                require(box[1] > order[i - 1][0][1], "invalid vertical order")
    elif kind == "chart":
        require(len(row["axes"]) == len(row["printed_ticks"]) == 2, "missing axes")
        ticks = row["printed_ticks"]
        for axis in ticks:
            require(len(axis) > 1 and axis == sorted(set(axis)), "invalid ticks")
        require(row["estimated_points"], "missing series")
        for point in row["estimated_points"]:
            require(
                len(point) == 2
                and all(
                    axis[0] <= v <= axis[-1]
                    for v, axis in zip(point, ticks, strict=True)
                ),
                "invalid estimate",
            )
    elif kind == "diagram":
        check_box(row["caption_box"])
        require(row["figure"] and row["caption_start"].strip(), "missing caption")
    elif kind == "footnote":
        box, marker = row["marker"]
        check_box(box)
        require(
            marker.isdigit()
            and row["text"].startswith(marker + " ")
            and box[1] < row["box"][1],
            "bad footnote link",
        )
    else:
        require(
            row["latex" if kind == "equation" else "text"].strip(),
            "empty transcription",
        )


def validate(data):
    require(
        data["version"] == "m1b-1" and data["scope"] == "target-regions",
        "wrong scope or version",
    )
    require(
        {k: v["sha256"] for k, v in data["sources"].items()} == EDITIONS,
        "wrong editions",
    )
    seen = set()
    for row in data["pages"]:
        book, page = row["book"], row["page"]
        require(book in EDITIONS and type(page) is int and page > 0, "unknown page")
        require((book, page) not in seen, "duplicate page")
        require(book not in BOOKS or page not in BOOKS[book][1], "development page")
        seen.add((book, page))
        try:
            check_target(row)
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            raise ValueError(f"{book} p. {page}: {exc}") from exc
    require(
        Counter(r["kind"] for r in data["pages"]) == COUNTS, "wrong category counts"
    )


def load_release(path, books):
    import pypdfium2 as pdf

    raw = path.read_bytes()
    data = json.loads(raw)
    validate(data)
    require(hashlib.sha256(raw).hexdigest() == RELEASE, "reference release changed")
    for name, digest in EDITIONS.items():
        source = books / (name + ".pdf")
        with source.open("rb") as stream:
            require(
                hashlib.file_digest(stream, "sha256").hexdigest() == digest,
                f"wrong PDF: {name}",
            )
        with pdf.PdfDocument(source) as doc:
            require(
                all(r["page"] <= len(doc) for r in data["pages"] if r["book"] == name),
                "page out of range",
            )
    return data


def verify_subset(source, target, pages):
    """Recheck the mapping even when a manifest and subset were copied together."""
    import pypdfium2 as pdf

    def render_hash(doc, index):
        page = doc[index]
        try:
            image = page.render(scale=1.5).to_pil()
            return image.size, hashlib.sha256(image.tobytes()).digest()
        finally:
            page.close()

    with pdf.PdfDocument(source) as original, pdf.PdfDocument(target) as sample:
        require(len(sample) == len(pages), "wrong subset size")
        for index, n in enumerate(pages):
            require(
                render_hash(original, n - 1) == render_hash(sample, index),
                f"render changed: {source.name} p. {n}",
            )


def prepare_inputs(data, books, output):
    """Keep each book separate and retain the mapping to original physical pages."""
    from pypdf import PdfReader, PdfWriter

    output.mkdir(exist_ok=False)
    manifest = {"reference": RELEASE, "policy": POLICY, "inputs": {}}
    for name, digest in EDITIONS.items():
        pages = sorted(r["page"] for r in data["pages"] if r["book"] == name)
        source = books / (name + ".pdf")
        target = output / source.name
        reader = PdfReader(source)
        writer = PdfWriter()
        for n in pages:
            writer.add_page(reader.pages[n - 1])
        writer.write(target)
        verify_subset(source, target, pages)
        with target.open("rb") as stream:
            manifest["inputs"][name] = {
                "original_sha256": digest,
                "subset_sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
                "original_pdf_pages": pages,
            }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("--books", type=Path, default=Path.cwd())
    parser.add_argument(
        "--prepare", type=Path, help="new directory for per-book PDFs and page mapping"
    )
    args = parser.parse_args()
    release = load_release(args.reference, args.books)
    if args.prepare:
        prepare_inputs(release, args.books, args.prepare)
    print(
        json.dumps(
            {
                "sha256": RELEASE,
                "scope": release["scope"],
                "counts": COUNTS,
                "policy": POLICY,
            },
            indent=2,
        )
    )
