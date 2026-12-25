"""Rebuild and score the private OpenStax M1b development benchmark."""

import argparse
import hashlib
import json
import os
import subprocess
from collections import Counter
from pathlib import Path

import pypdfium2 as pdf
from reference import EDITIONS, POLICY, check_target, require
from review_packet import ASSIGNMENTS, check_selection, digest
from score import read_page, score_target, summarize

VERSION = "m1b-dev-3"
LABELS = "ae115ceb10594dce0918471d895141fddc36645a49941932aa5b5b85628f75e1"
# Unscored reserve. Confirm category suitability before independent review.
RESERVE = {
    "principles-financial-accounting": [697, 705, 737, 767, 756],
    "university-physics-volume-1": [712, 713, 771, 776, 777],
}


def validate_rows(rows):
    prior = {(b, n) for b, _, ns in ASSIGNMENTS for n in ns}
    reserved = {(b, n) for b, ns in RESERVE.items() for n in ns}
    assignments = []
    for row in rows:
        book, n = row["book"], row["page"]
        require(book in EDITIONS and (book, n) not in prior | reserved, "excluded page")
        check_target(row)
        assignments.append((book, row["kind"], [n]))
    check_selection(assignments)


def save(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def render_hash(doc, index):
    page = doc[index]
    try:
        image = page.render(scale=2).to_pil().convert("RGB")
        return hashlib.sha256(image.tobytes()).hexdigest()
    finally:
        page.close()


def load_rows(labels):
    require(digest(labels) == LABELS, "wrong development labels")
    rows = json.loads(labels.read_text())
    validate_rows(rows)
    return sorted(rows, key=lambda r: (list(EDITIONS).index(r["book"]), r["page"]))


def verify_packet(root):
    pinned = Path(__file__).resolve().parents[2] / "docs/results/m1b-dev-3.json"
    require(
        digest(root / "manifest.json") == digest(pinned), "wrong development manifest"
    )
    pages = json.loads(pinned.read_text())["pages"]
    with pdf.PdfDocument(root / "input.pdf") as sample:
        require(len(sample) == len(pages), "wrong page count")
        for i, entry in enumerate(pages):
            require(
                render_hash(sample, i) == entry["rgb_sha256"],
                f"render changed at index {i}",
            )


def prepare(books, labels, root):
    rows = load_rows(labels)
    root.mkdir()
    target = root / "input.pdf"
    entries = []
    with pdf.PdfDocument.new() as sample:
        for book, sha in EDITIONS.items():
            source = books / (book + ".pdf")
            require(digest(source) == sha, "wrong edition: " + book)
            with pdf.PdfDocument(source) as doc:
                selected = sorted(
                    (r for r in rows if r["book"] == book), key=lambda r: r["page"]
                )
                for row in selected:
                    index = row["page"] - 1
                    entries.append(
                        {
                            "book": book,
                            "page": index + 1,
                            "kind": row["kind"],
                            "rgb_sha256": render_hash(doc, index),
                        }
                    )
                sample.import_pages(doc, pages=[r["page"] - 1 for r in selected])
        sample.save(target)
    manifest = {
        "version": VERSION,
        "scope": "development only, mixed visual AI and PDFium drafts, no independent review",
        "sources": EDITIONS,
        "labels_sha256": LABELS,
        "policy": POLICY,
        "dpi": 144,
        "pages": entries,
        "reserve": RESERVE,
    }
    save(root / "manifest.json", manifest)
    verify_packet(root)
    return rows


def score_run(folder, source, rows):
    doc = json.loads((folder / "document.json").read_text())
    require(
        doc["complete"]
        and len(doc["pages"]) == len(rows)
        and doc["config"]["source_sha256"] == digest(source),
        "incomplete or unrelated run",
    )
    records = []
    calls = Counter()
    for i, row in enumerate(rows):
        page = read_page(folder, doc, i)
        records.append(score_target(row, page["blocks"]))
        calls.update(
            d["task"]
            for d in page["decisions"]
            if "provider" in d and not d.get("cached")
        )
    save(folder / "scores.json", records)
    categories, tests = summarize(records)
    bench = json.loads((folder / "benchmark.json").read_text())
    return {
        "worker": doc["config"]["worker"],
        "categories": categories,
        "tests": tests,
        "calls": dict(calls),
        "benchmark": bench,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--books",
        type=Path,
        help="build and extract into a new directory instead of rescoring",
    )
    parser.add_argument("labels", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = args.output
    empty = root / "empty"
    if args.books:
        rows = prepare(args.books, args.labels, root)
        empty.mkdir()
    else:
        rows = load_rows(args.labels)
        verify_packet(root)
    source = root / "input.pdf"
    results = {
        "version": VERSION,
        "manifest_sha256": digest(root / "manifest.json"),
        "source_sha256": digest(source),
        "runs": {},
    }
    for name, opts in [
        ("native", ["--mode", "native"]),
        ("tesseract", ["--mode", "adaptive", "--ocr", "tesseract", "--models", empty]),
    ]:
        folder = root / name
        if args.books:
            subprocess.run(
                ["target/debug/paradis", "extract", source, "--output", folder, *opts],
                check=True,
                env={**os.environ, "OMP_THREAD_LIMIT": "1"},
            )
        engine = json.loads((folder / "document.json").read_text())["config"]["engine"]
        require(
            engine["mode"] == ("native" if name == "native" else "adaptive")
            and (
                name == "native"
                or (
                    engine["ocr"] == "tesseract"
                    and set(engine["models"]) == {"eng.traineddata", "tesseract"}
                )
            ),
            "unexpected extraction mode",
        )
        results["runs"][name] = score_run(folder, source, rows)
    require(
        results["runs"]["native"]["worker"] == results["runs"]["tesseract"]["worker"],
        "different workers",
    )
    save(root / "results.json", results)


if __name__ == "__main__":
    main()
