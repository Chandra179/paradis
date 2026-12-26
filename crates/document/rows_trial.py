"""Compare native grids, native word reconstruction and OCR on the same pages."""

import hashlib
import json
import sys
from pathlib import Path

from reference import require
from retry_trial import load, score_report


def verify_boxes(source, index, block, label):
    """Read sampled labels, years and amounts directly from the PDF using PDFium."""
    import pypdfium2 as pdf

    with pdf.PdfDocument(source) as document:
        page = document[index]
        height = page.get_height()
        text = page.get_textpage()
        for i, (row, trace) in enumerate(
            zip(block["content"], block["word_sources"], strict=True)
        ):
            if i and row[0] not in label["rows"]:
                continue
            for group in trace:
                for word in group:
                    left, top, right, bottom = word["box"]
                    actual = text.get_text_bounded(
                        left, height - bottom, right, height - top
                    )
                    require(
                        actual.strip() == word["text"],
                        f"PDF word mismatch {source.name} {index} {word['text']!r} vs {actual!r}",
                    )


def compare(folder, labels, source):
    doc = json.loads((folder / "document.json").read_text())
    require(doc["complete"] and len(doc["pages"]) == len(labels), "incomplete run")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    require(doc["config"]["source_sha256"] == digest, "input changed")
    records = []
    for index, label in enumerate(labels):
        page = load(folder, index)
        cells = score_report(page, label)
        recovered = []
        for block in page["blocks"]:
            if block.get("provider") != "native-word-rows-v1":
                continue
            event = page["decisions"][block["decision"]]
            require(event["prior_grid"] and block["review"], "missing native evidence")
            for row, trace in zip(block["content"], block["word_sources"], strict=True):
                for j, (value, words) in enumerate(zip(row, trace, strict=True)):
                    require(
                        value == ("" if j else " ").join(w["text"] for w in words),
                        "untraceable cell",
                    )
            expected = [
                {"year": str(year), "currency_symbol": "$", "scale": "millions"}
                for year in (label["year"], label["year"] - 1)
            ]
            require(
                block["financial_columns"] == expected,
                "wrong year, currency symbol or scale",
            )
            verify_boxes(source, index, block, label)
            recovered.append(block["financial_columns"])
        records.append(
            {
                "page": label["page"],
                "year": label["year"],
                "cells": cells,
                "recovered": recovered,
                "page_sha256": doc["pages"][index]["sha256"],
            }
        )
    items = [item for record in records for item in record["cells"]]
    return {
        "input": digest,
        "targets": len(items),
        "placed": sum(v["placed"] for v in items),
        "tokens": sum(v["token"] for v in items),
        "pages": records,
    }


def run(root, trial):
    prior = root / "retry-1/fresh"
    out = {}
    for kind in ["original", "raster", "new", "new-raster"]:
        new = kind.startswith("new")
        labels = json.loads(
            ((trial / "holdout.json") if new else prior / "labels.json").read_text()
        )
        source = (trial if new else prior) / (kind + ".pdf")
        for mode in ("native", "adaptive"):
            out[f"{mode}/{kind}"] = compare(
                trial / "reports" / mode / kind, labels, source
            )
        if not new:
            out["previous/" + kind] = compare(prior / "current" / kind, labels, source)
    return out


if __name__ == "__main__":
    print(json.dumps(run(*map(Path, sys.argv[1:])), indent=2, sort_keys=True))
