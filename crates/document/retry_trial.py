"""Replay the selective OCR trial and separate table evidence from word recall."""

import json
import sys
from collections import Counter
from pathlib import Path

from reference import require
from score import read_page


def load(folder, index):
    doc = json.loads((folder / "document.json").read_text())
    return read_page(folder, doc, index)


def score_report(page, label):
    """Require a unique matching row and year in a single structured grid."""
    grids = [
        b["content"]
        for b in page["blocks"]
        if b["kind"] == "table" and isinstance(b["content"], list)
    ]
    tokens = Counter(
        w for b in page["blocks"] if b["kind"] == "text" for w in b["content"].split()
    )
    results = []
    for name, pair in label["rows"].items():
        for k, amount in enumerate(pair):
            year = str(label["year"] - k)
            candidates = []
            for grid in grids:
                for n, row in enumerate(grid):
                    if (row[0] or "").strip() != name:
                        continue
                    for h in grid[:n]:
                        candidates.extend(
                            row[j]
                            for j, v in enumerate(h)
                            if v == year and j < len(row)
                        )
            results.append(
                {
                    "row": name,
                    "year": year,
                    "expected": amount,
                    "candidates": candidates,
                    "token": tokens[amount] > 0,
                    "placed": candidates == [amount],
                }
            )
            tokens[amount] -= 1
    return results


def run(root, trial):
    data = {"reports": {}, "runs": {}}
    fresh = trial / "fresh"
    labels = json.loads((fresh / "labels.json").read_text())
    for version in ("baseline", "current"):
        for kind in ("original", "raster"):
            folder = fresh / version / kind
            rows = [
                dict(page=t["page"], **item)
                for i, t in enumerate(labels)
                for item in score_report(load(folder, i), t)
            ]
            data["reports"][version + "_" + kind] = {
                "cells": len(rows),
                "tokens": sum(r["token"] for r in rows),
                "placed": sum(r["placed"] for r in rows),
                "details": rows,
            }
    for version, folder in [
        ("prior", root / "geometry-1" / "adaptive"),
        ("adaptive", trial / "adaptive"),
        ("paired", trial / "paired"),
    ]:
        metrics = Counter()
        records = []
        for book in [folder] if version == "paired" else sorted(folder.glob("*/")):
            if not (book / "document.json").exists():
                continue
            for i in range(
                len(json.loads((book / "document.json").read_text())["pages"])
            ):
                page = load(book, i)
                metrics["pages"] += 1
                for j, b in enumerate(page["blocks"]):
                    if "cell_sources" not in b:
                        continue
                    metrics["grids"] += 1
                    for row in b["cell_sources"]:
                        for ids in row:
                            for source in ids:
                                require(
                                    0 <= source < j
                                    and page["blocks"][source]["kind"] == "text",
                                    "bad source",
                                )
                                metrics["links"] += 1
                    if book.name == "university-physics-volume-1" and i in (15, 19):
                        metrics["physics_decoys"] += 1
                for event in page["decisions"]:
                    if not event.get("antialias"):
                        continue
                    metrics["attempts"] += 1
                    metrics["selected"] += event["status"] == "candidate"
                    metrics["failures"] += event["status"] == "failed"
                    metrics["conflicts"] += bool(event.get("conflict"))
                    records.append(
                        {
                            "book": book.name,
                            "index": i,
                            **{
                                k: event[k]
                                for k in (
                                    "reason",
                                    "status",
                                    "provider",
                                    "conflict",
                                    "outputs",
                                )
                                if k in event
                            },
                        }
                    )
        require(
            metrics["pages"] == (4 if version == "paired" else 50), "incomplete run"
        )
        metrics["physics_decoys"] += 0
        data["runs"][version] = {"counts": dict(metrics), "attempts": records}
    return data


if __name__ == "__main__":
    print(json.dumps(run(*map(Path, sys.argv[1:])), indent=2, sort_keys=True))
