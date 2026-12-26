"""Replay separate chart localization, assisted label and math formatting checks."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

import pdfplumber
from fresh import save
from math_check import compare
from reference import POLICY, require
from review_packet import digest
from score import iou, read_page

REPORTS = {
    507: ("46038b52dad81b9fce3598cf5940e8128f4fa4954eecbceff5d52f53980b0fd3", 8),
    508: ("866050bdd464278d0c0618af3affa56419a629c311f5c9b38b00743cf2a0460c", 10),
}


def labels(page, box, split):
    """Keep decimal strings intact, including prefixes. Retain coordinates for review."""
    words = page.crop(tuple(box)).extract_words(extra_attrs=["size"] if split else [])
    return [
        {"value": w["text"], "box": [w[k] for k in ("x0", "top", "x1", "bottom")]}
        for w in words
        if re.fullmatch(r"[+−-]?\d[\d,]*\.\d+", w["text"])
    ]


def ordered(words, order, series):
    if order == "line":
        return []

    def center(w):
        x, y, r, b = w["box"]
        return (y + b) / 2 if order == "y" else (x + r) / 2

    items = sorted(words, key=center)
    if order == "stack":
        # Known stack depth, left to right and within each bar bottom to top.
        items = [
            v
            for i in range(0, len(items), series)
            for v in sorted(items[i : i + series], key=lambda w: -w["box"][1])
        ]
    return [w["value"] for w in items]


def score_values(expected, actual):
    # Do not shift a missing label into the next category.
    if len(expected) != len(actual):
        return 0
    return sum(a == b for a, b in zip(expected, actual, strict=True))


def vector_estimates(page, box, maximum):
    """Assisted linear 0-based axis, series ordered from top to bottom at first tick."""
    lines = page.crop(tuple(box)).lines
    axis = max(
        (segment for segment in lines if segment["width"] == 0),
        key=lambda segment: segment["height"],
    )
    ticks = sorted(
        segment["x0"]
        for segment in lines
        if segment["width"] == 0
        and segment["height"] < 10
        and abs(segment["bottom"] - axis["bottom"]) < 1
    )
    strokes = {}
    for line in lines:
        color = line["stroking_color"]
        if line["width"] > 20 and isinstance(color, tuple) and len(set(color)) > 1:
            strokes.setdefault(color, []).append(sorted(line["pts"]))
    traces = []
    for segments in strokes.values():
        heights = []
        for x in ticks:
            samples = []
            for (a, y), (b, z) in segments:
                if a - 0.1 <= x <= b + 0.1:
                    samples.append(y + (z - y) * min(1, max(0, (x - a) / (b - a))))
            require(
                samples and max(samples) - min(samples) < 1,
                "ambiguous or missing series",
            )
            heights.append(
                maximum
                * (axis["bottom"] - sum(samples) / len(samples))
                / axis["height"]
            )
        traces.append(heights)
    require(ticks and traces, "missing vector ticks or traces")
    traces.sort(key=lambda trace: -trace[0])
    return ticks, [round(v, 3) for t in traces for v in t]


def charts(folder):
    refs = json.loads((folder / "references.json").read_text())
    require(
        [(r[0], r[1]) for r in refs] == [(n, i) for n in REPORTS for i in range(1, 5)],
        "wrong chart inventory",
    )
    layout = {}
    for line in (folder / "layout.jsonl").read_text().splitlines():
        n, p, boxes = json.loads(line)
        require((n, p) not in layout, "duplicate layout page")
        layout[n, p] = [
            [v / 3 for v in bounds] for kind, bounds, _, _ in boxes if kind == "chart"
        ]
    require(
        set(layout)
        == {(n, i + 1) for n, (_, count) in REPORTS.items() for i in range(count)},
        "incomplete layout run",
    )
    totals = Counter(
        pages=len(layout),
        targets=len(refs),
        proposals=sum(map(len, layout.values())),
        localized=0,
        cli_chart_blocks=0,
        printed=0,
        plain=0,
        split=0,
        unprinted=0,
    )
    rows = []
    for n, (sha, count) in REPORTS.items():
        path = folder / f"db{n}.pdf"
        root = folder / f"run{n}"
        manifest = json.loads((root / "document.json").read_text())
        require(
            digest(path)
            == sha
            == digest(root / "source.pdf")
            == manifest["config"]["source_sha256"]
            and manifest["complete"]
            and len(manifest["pages"]) == count,
            "wrong report",
        )
        for i in range(count):
            blocks = read_page(root, manifest, i)["blocks"]
            totals["cli_chart_blocks"] += sum(b["kind"] == "chart" for b in blocks)
        with pdfplumber.open(path) as doc:
            for book, p, table, kind, box, order, groups, series, values in refs:
                if book != n:
                    continue
                expected = values.split()
                require(
                    len(expected) == len(groups) * len(series), "wrong chart dimensions"
                )
                # Confirm the corresponding appendix contains these values, including duplicates.
                table_words = [w["text"] for w in doc.pages[table - 1].extract_words()]
                if n == 507 and p == 1:
                    table_words.extend(
                        f"{int(w.replace(',', '')) / 1e6:.3f}"
                        for w in table_words.copy()
                        if re.fullmatch(r"\d,\d{3},\d{3}", w)
                    )
                require(
                    not (Counter(expected) - Counter(table_words)),
                    f"missing appendix values {n}/{p}",
                )
                overlap = max((iou(box, b) for b in layout[n, p]), default=0)
                totals["localized"] += int(overlap >= POLICY["minimum_region_iou"])
                row = {
                    "report": n,
                    "page": p,
                    "table": table,
                    "type": kind,
                    "box": box,
                    "iou": overlap,
                    "groups": groups,
                    "series": series,
                    "expected": expected,
                }
                if order == "line":
                    totals["unprinted"] += len(expected)
                    ticks, estimates = vector_estimates(doc.pages[p - 1], box, 50)
                    errors = [
                        round(abs(float(a) - b) / 50, 6)
                        for a, b in zip(expected, estimates, strict=True)
                    ]
                    row.update(ticks=ticks, estimates=estimates, span_errors=errors)
                    totals["estimates_in_tolerance"] = sum(
                        e <= POLICY["maximum_chart_error_fraction_of_axis_span"]
                        for e in errors
                    )
                    totals["max_span_error"] = max(errors)
                else:
                    totals["printed"] += len(expected)
                    # Require a unique detector proposal. No reference box at inference.
                    if len(layout[n, p]) == 1:
                        detected = labels(doc.pages[p - 1], layout[n, p][0], True)
                        row["detected_values"] = ordered(detected, order, len(series))
                        totals["detected_split"] += score_values(
                            expected, row["detected_values"]
                        )
                    for mode in ("plain", "split"):
                        candidates = labels(doc.pages[p - 1], box, mode == "split")
                        actual = ordered(candidates, order, len(series))
                        hits = score_values(expected, actual)
                        row[mode] = {
                            "words": candidates,
                            "ordered": actual,
                            "matched": hits,
                        }
                        totals[mode] += hits
                rows.append(row)
    return dict(totals), rows


def replay(folder, routing, out):
    summary, rows = charts(folder)
    scores = json.loads((routing / "scores.json").read_text())
    math = {}
    for route, items in scores.items():
        for row in items:
            if row["category"] == "math":
                row["comparison"] = (
                    compare(row["expected"], row["prediction"])
                    if row["found"]
                    else "unlocalized"
                )
        math[route] = dict(Counter(r["comparison"] for r in items if "comparison" in r))
    out.mkdir(exist_ok=True)
    save(out / "scores.json", {"charts": rows, "math": scores})
    save(out / "summary.json", {"charts": summary, "math": math})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("folder", "routing", "out"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    replay(args.folder, args.routing, args.out)
