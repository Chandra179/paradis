"""Replay the paired M1b routing pilot without loading inference models."""

import argparse
import json
from collections import Counter
from pathlib import Path

import pypdfium2 as pdf
from fresh import render_hash, save
from paddle_matrix import financial_text
from reference import ACCOUNTING, EDITIONS, PHYSICS, POLICY, require
from review_packet import digest
from score import formula_tokens, iou, locate, read_page

PAGES = [(ACCOUNTING, 550), (PHYSICS, 781), (PHYSICS, 784)]
TARGETS = "4352103fdf43074e58ba52b94b2fa20d806383153cb9e0029478bc29ab840818"


def read(path):
    return json.loads(path.read_text())


def compact(value):
    return "".join(value.split())


def assess(blocks, used, pixels, expected):
    box = [v / d for v, d in zip(pixels, (1836, 2376) * 2, strict=True)]
    ids, overlap = locate(blocks, "equation", box, used)
    near = max(
        (b for b in blocks if b["kind"] == "equation"),
        key=lambda b: iou(box, b["bbox"]),
        default=None,
    )
    block = blocks[ids[0]] if ids else near if overlap else None
    actual = block["content"] if block else ""
    currency = expected.startswith("$")
    if currency:
        same = compact(financial_text(actual)) == compact(expected)
    else:
        same = formula_tokens(actual) == formula_tokens(expected)
    native = any(
        b["method"] == "native"
        and b["kind"] == "text"
        and compact(expected) in compact(b["content"])
        and iou(box, b["bbox"]) > 0
        for b in blocks
    )
    return {
        "pixels": pixels,
        "expected": expected,
        "category": "currency" if currency else "math",
        "found": bool(ids),
        "iou": overlap,
        "correct": bool(ids) and same,
        "native_currency": currency and native,
        "provider": block.get("provider") if block else None,
        "prediction": actual,
        "decision": block.get("decision") if block else None,
    }


def evaluate(folder, name, source, targets):
    root = folder / name
    doc = read(root / "document.json")
    config = doc["config"]
    engine = config["engine"]
    require(
        doc["complete"]
        and len(doc["pages"]) == len(PAGES)
        and digest(root / "source.pdf") == config["source_sha256"] == source,
        "wrong input",
    )
    require(
        engine["mode"] == "adaptive"
        and engine["ocr"] == "paddle"
        and engine["device"] == "cpu"
        and engine.get("routing", "standard")
        == ("standard" if name == "baseline" else "content"),
        "unexpected route",
    )
    rows = []
    calls = Counter()
    seconds = Counter()
    timings = []
    for i, (book, n) in enumerate(PAGES):
        page = read_page(root, doc, i)
        used = set()
        timings.append(page["seconds"])
        for d in page["decisions"]:
            if "provider" in d:
                calls[d["task"]] += 1
                seconds[d["task"]] += d["seconds"]
        for index, rect, label in targets:
            if index == i + 1:
                rows.append(
                    dict(book=book, page=n, **assess(page["blocks"], used, rect, label))
                )
    totals = {}
    for kind in ("currency", "math"):
        subset = [r for r in rows if r["category"] == kind]
        found = sum(r["found"] for r in subset)
        correct = sum(r["correct"] for r in subset)
        totals[kind] = {
            "total": len(subset),
            "missed": len(subset) - found,
            "localized": found,
            "localized_mismatches": found - correct,
            "correct": correct,
        }
    benchmark = read(root / "benchmark.json")
    require(
        benchmark["reused_pages"] == 0 and benchmark["pages"] == len(PAGES),
        "expected fresh extraction",
    )
    totals.update(
        native_currency=sum(r["native_currency"] for r in rows),
        calls=dict(calls),
        task_seconds=dict(seconds),
        page_seconds=timings,
        process=read(folder / (name + ".json")),
    )
    return totals, rows, engine


def replay(books, folder, out):
    require(digest(folder / "targets.json") == TARGETS, "changed visual drafts")
    targets = read(folder / "targets.json")
    source = digest(folder / "input.pdf")
    with pdf.PdfDocument(folder / "input.pdf") as sample:
        for i, (book, n) in enumerate(PAGES):
            path = books / (book + ".pdf")
            require(digest(path) == EDITIONS[book], "wrong edition")
            with pdf.PdfDocument(path) as doc:
                require(
                    render_hash(sample, i) == render_hash(doc, n - 1),
                    "wrong source page",
                )
    summary = {
        "pages": PAGES,
        "labels": "AI visual drafts, unverified",
        "minimum_iou": POLICY["minimum_region_iou"],
        "source_sha256": source,
        "targets_sha256": TARGETS,
    }
    raster = read(folder / "raster.json")
    summary["pixel_only_currency_matches"] = sum(
        any(
            kind == "text" and iou(rect, bounds) > 0 and compact(label) in compact(text)
            for kind, bounds, text, _ in raster
        )
        for index, rect, label in targets
        if index == 1
    )
    scores = {}
    engines = {}
    for name in ("baseline", "content"):
        summary[name], scores[name], engines[name] = evaluate(
            folder, name, source, targets
        )
    content = engines["content"]
    content.pop("routing")
    content["models"].pop("PP-FormulaNet_plus-M")
    require(engines["baseline"] == content, "different shared models or environment")
    out.mkdir(exist_ok=True)
    save(out / "scores.json", scores)
    save(out / "summary.json", summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("books", "folder", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    replay(args.books, args.folder, args.output)
