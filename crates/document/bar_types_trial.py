"""Replay the second vector trial with separate strict and axis-aware scores."""

import argparse
from collections import Counter
from itertools import product
from pathlib import Path

from bar_trial import SOURCES, measure, replay

TARGETS = "5286c739c4807f24f84518aab7bede2095b94c55529ef9ba61416ee81f569686"
REPORTS = {
    **SOURCES,
    514: ("9ce7af0e36dde4c712e071a99872bb6d7516929617a1038be6f82a5fdce85b61", 9),
}
AXES = ("Number of births (millions)", "Fertility rate per 1,000 women")


def measure_axes(ref, chart):
    metrics = measure(ref, chart)
    rows = chart["readings"] if chart else []
    # The first trial uses analyst shorthand for plots without a printed legend.
    # Test category and unit separately without credit for caption accuracy.
    if ref["unit"] == "dual axis":
        expected = dict(zip(product(AXES, ref["series"]), ref["values"], strict=True))
        keys = [(r["unit"], r["category"]) for r in rows]
        valid = [
            chart["type"] == "dual-axis" and r["series"] == r["unit"] for r in rows
        ]
    elif len(ref["series"]) == 1:
        expected = dict(
            zip(product([ref["unit"]], ref["groups"]), ref["values"], strict=True)
        )
        keys = [(r["unit"], r["category"]) for r in rows]
        valid = [
            chart["type"] in ("single", "category-colored")
            and bool(chart["caption"])
            and r["series"] == chart["caption"]
            for r in rows
        ]
    else:
        for r in rows:
            r["axis_match"] = r["matched"] and r["unit"] == ref["unit"]
        keys = []
        valid = []
    counts = Counter(keys)
    for i, key in enumerate(keys):
        rows[i]["axis_match"] = (
            valid[i]
            and counts[key] == 1
            and key in expected
            and expected[key] == rows[i]["value"]
        )
    metrics["axis_correct"] = sum(r["axis_match"] for r in rows)
    metrics["axis_complete"] = int(
        metrics["axis_correct"] == metrics["targets"] == len(rows)
    )
    metrics["inferred"] = sum("legend inferred by order" in r["issues"] for r in rows)
    return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    replay(
        args.folder,
        args.out,
        sources=REPORTS,
        targets_hash=TARGETS,
        measure_fn=measure_axes,
    )
