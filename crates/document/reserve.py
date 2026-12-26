"""Recheck source identity and rescore the ten-page M1b reserve pilot."""

import argparse
import json
from collections import Counter
from pathlib import Path

import pypdfium2 as pdf
from benchmark import BOOKS
from fresh import RESERVE, render_hash, save, score_run
from reference import EDITIONS, POLICY, RELEASE, check_target, require
from review_packet import digest
from score import read_page, score_target

RESULTS = Path(__file__).resolve().parents[2] / "docs/results"
LABELS = "39861b2a86f5c4c79bfc60e7f04023f98e0dce4457ed2398e1ecd8ddb166bfc0"
MODES = {
    "native": ("native", None),
    "tesseract": ("adaptive", "tesseract"),
    "selective": ("adaptive", "paddle"),
}


def verify_selection(rows, reference):
    expected = [(book, n) for book, pages in RESERVE.items() for n in pages]
    require([(r["book"], r["page"]) for r in rows] == expected, "wrong page map")
    prior = {(book, n) for book, (_, pages) in BOOKS.items() for n in pages}
    four = json.loads((RESULTS / "openstax-four.json").read_text())
    prior.update(four["pdf_pages_one_based"].items())
    for path in (
        reference,
        RESULTS / "m1b-candidate-2.json",
        RESULTS / "m1b-dev-3.json",
    ):
        prior.update(
            (r["book"], r["page"]) for r in json.loads(path.read_text())["pages"]
        )
    require(not prior.intersection(expected), "previously sampled reserve page")


def verify_packet(root, books):
    labels = root / "labels.json"
    require(digest(labels) == LABELS, "changed pilot labels")
    rows = json.loads(labels.read_text())["pages"]
    reference = books / "reports/M1b-reference.json"
    require(digest(reference) == RELEASE, "wrong frozen reference")
    verify_selection(rows, reference)
    with pdf.PdfDocument(root / "input.pdf") as sample:
        require(len(sample) == len(rows), "wrong subset length")
        for i, row in enumerate(rows):
            check_target(row)
            require(render_hash(sample, i) == row["rgb_sha256"], "wrong subset render")
    for book in RESERVE:
        source = books / f"{book}.pdf"
        require(digest(source) == EDITIONS[book], "wrong edition")
        with pdf.PdfDocument(source) as doc:
            for row in rows:
                if row["book"] == book:
                    require(
                        render_hash(doc, row["page"] - 1) == row["rgb_sha256"],
                        "wrong original page",
                    )
    return rows


def audit_run(folder, document, rows):
    """Report provider costs and competing grids outside the score."""
    audit = []
    seconds = Counter()
    for i, row in enumerate(rows):
        page = read_page(folder, document, i)
        for decision in page["decisions"]:
            if "provider" in decision and not decision.get("cached"):
                seconds[decision["task"]] += decision["seconds"]
        if row["kind"] != "table":
            continue
        blocks = page["blocks"]
        chosen = score_target(row, blocks)["matches"][0]["blocks"]
        for index, block in enumerate(blocks):
            if block["kind"] != "table":
                continue
            single = score_target(row, [block])
            if single["matches"][0]["blocks"]:
                audit.append(
                    {
                        "page": row["page"],
                        "block": index,
                        "method": block["method"],
                        "scored": index in chosen,
                        "correct": single["correct"],
                        "cells": single["units"],
                        "extra": single["extra_cells"],
                    }
                )
    return {"table_candidates": audit, "provider_seconds": dict(seconds)}


def evaluate(root, books):
    rows = verify_packet(root, books)
    source = root / "input.pdf"
    results = {
        "scope": "Development only. One visual AI target per page before prediction. No human review.",
        "version": "m1b-reserve-1",
        "pilot_base": "ed6251d",
        "labels_sha256": LABELS,
        "input_sha256": digest(source),
        "sources": {b: EDITIONS[b] for b in RESERVE},
        "pages": [{k: row[k] for k in ("book", "page", "kind")} for row in rows],
        "minimum_iou": POLICY["minimum_region_iou"],
        "runs": {},
    }
    for name, expected in MODES.items():
        folder = root / name
        document = json.loads((folder / "document.json").read_text())
        engine = document["config"]["engine"]
        require(
            (engine["mode"], engine["ocr"]) == expected and engine["device"] == "cpu",
            "wrong CPU mode",
        )
        if name == "selective":
            require(
                {"PP-FormulaNet_plus-S", "PP-FormulaNet_plus-L"}
                <= engine["models"].keys(),
                "missing verification model",
            )
        require(
            digest(folder / "source.pdf") == results["input_sha256"],
            "changed run input",
        )
        report = score_run(folder, source, rows)
        report.update(audit_run(folder, document, rows))
        results["runs"][name] = report
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("books", type=Path, help="restored archive root")
    args = parser.parse_args()
    save(args.packet / "summary.json", evaluate(args.packet, args.books))
