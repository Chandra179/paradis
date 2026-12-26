"""Replay the selective OCR trial and separate table evidence from word recall."""

import json
from collections import Counter

from benchmark_v2 import grid
from score import read_page


def load(folder, index):
    doc = json.loads((folder / "document.json").read_text())
    return read_page(folder, doc, index)


def score_report(page, label):
    """Require a unique matching row and year in a single structured grid."""
    grids = [grid(b, {})[0] for b in page["blocks"] if b["kind"] == "table"]
    tokens = Counter(
        w for b in page["blocks"] if b["kind"] == "text" for w in b["content"].split()
    )
    results = []
    for name, pair in label["rows"].items():
        for k, amount in enumerate(pair):
            year = str(label["year"] - k)
            candidates = []
            for rows in grids:
                for n, row in enumerate(rows):
                    if not row or (row[0] or "").strip() != name:
                        continue
                    for h in rows[:n]:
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
