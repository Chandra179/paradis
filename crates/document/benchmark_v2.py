"""Benchmark V2. Paired, retrospective diagnostics on the pinned m1b-1 inputs."""

import argparse
import json
import re
from collections import Counter
from decimal import Decimal
from fractions import Fraction
from itertools import combinations
from pathlib import Path

from reference import PHYSICS, RELEASE, check_box, load_release, require
from score import (
    POLICY,
    TableParser,
    area,
    edits,
    evaluate,
    formula_tokens,
    intersection,
    iou,
    locate,
    normalize,
    read_page,
)

# Corrections inspected in source-check-1. Anchor IDs are one-based.
PATCH = {
    "base": RELEASE,
    "book": PHYSICS,
    "section_order": {"99": [1, 2, 5, 6, 3, 4, 7, 8], "149": [1, 2, 5, 6, 3, 4, 7, 8]},
    "vertical_ticks": {"123": [-6, -4, -2, 0, 2, 4, 6]},
}
IOU = POLICY["minimum_region_iou"]


def label_v2(target):
    if target["book"] != PATCH["book"]:
        return target
    page = str(target["page"])
    if page in PATCH["section_order"]:
        order = PATCH["section_order"][page]
        require(
            target["kind"] == "columns"
            and sorted(order) == list(range(1, len(target["order"]) + 1)),
            "invalid section patch",
        )
        return dict(target, order=[target["order"][n - 1] for n in order])
    if page in PATCH["vertical_ticks"]:
        ticks = PATCH["vertical_ticks"][page]
        require(
            target["kind"] == "chart" and target["printed_ticks"][1] == ticks[:-1],
            "unexpected chart scale",
        )
        return dict(target, printed_ticks=[target["printed_ticks"][0], ticks])
    return target


def nested(inner, outer, minimum):
    return (
        outer[0] <= inner[0] < inner[2] <= outer[2]
        and outer[1] <= inner[1] < inner[3] <= outer[3]
        and iou(inner, outer) >= minimum
    )


def tight_line(actual, expected):
    """Constrained alternative for font boxes around a single text line."""
    height = expected[3] - expected[1]
    return (
        iou(actual, expected) >= 0.60
        and abs(actual[0] - expected[0]) <= 0.003
        and abs(actual[2] - expected[2]) <= 0.003
        and abs((actual[1] + actual[3]) - (expected[1] + expected[3])) <= 0.40 * height
    )


def column_metrics(t, blocks, metrics, record):
    used = set()
    matches = []
    for box, text in t["order"]:
        indices, fit = locate(blocks, "text", box, used)
        fallback = False
        if not indices:
            nearby = [
                i
                for i, b in enumerate(blocks)
                if b["kind"] == "text" and tight_line(b["bbox"], box)
            ]
            if (
                len(nearby) == 1
                and nearby[0] not in used
                and normalize(blocks[nearby[0]]["content"]) == normalize(text)
            ):
                indices = nearby
                used.update(indices)
                fallback = True
        matches.append(indices)
        record.setdefault("anchors", []).append(
            {"blocks": indices, "iou": fit, "tight_line": fallback}
        )
        metrics["anchors"] += 1
        metrics["located"] += bool(indices)
        metrics["tight_lines"] += fallback
        metrics["exact_text"] += normalize(
            " ".join(blocks[i]["content"] for i in indices)
        ) == normalize(text)
    for a, b in combinations(matches, 2):
        assess(
            metrics, blocks, a + b if a and b else [], bool(a and b and max(a) < min(b))
        )
    return sorted(used)


def link_metrics(t, blocks, indices, metrics, record):
    caption = t["kind"] == "diagram"
    target = t["caption_box"] if caption else t["marker"][0]
    owners = [i for i in indices if blocks[i].get("link")]
    if not caption and not indices:
        # A one-line note can miss the strict text box by a few pixels.
        owners = [
            i
            for i, b in enumerate(blocks)
            if b["kind"] == "text"
            and b.get("link")
            and tight_line(b["bbox"], t["box"])
            and normalize(b["content"]) == normalize(t["text"])
        ]
    if len(owners) == 1 and not caption:
        marker_id = t["marker"][1]
        duplicate = any(
            i != owners[0]
            and b["kind"] == "text"
            and b.get("link", {}).get("text") == marker_id
            and tight_line(b["bbox"], t["box"])
            for i, b in enumerate(blocks)
        )
        if duplicate:
            owners = []
            metrics["ambiguous"] += 1
    if len(owners) == 1 and not indices:
        metrics["tight_lines"] += 1
        metrics["localized"] += 1
    ok = False
    if len(owners) == 1:
        block = blocks[owners[0]]
        link = block["link"]
        box = link["bbox"]
        check_box(box)
        text = normalize(link["text"])
        fit = iou(box, target)
        record["link_iou"] = fit
        if caption:
            prefix = normalize(t["caption_start"])
            start = f"FIGURE {t['figure']} {prefix}"
            identity = re.match(re.escape(start) + r"(?:\s|$)", text) is not None
            ok = fit >= IOU and identity
            metrics["prefix_matches"] += identity
        else:
            marker = t["marker"][1]
            first = normalize(block["content"])
            identity = (
                text == marker
                and (normalize(t["text"]) + " ").startswith(first + " ")
                and normalize(block["content"]).startswith(marker + " ")
            )
            ok = identity and (fit >= IOU or nested(box, target, 0.20))
            metrics["contained_markers"] += ok and fit < IOU
            metrics["note_text_exact"] += normalize(
                " ".join(blocks[i]["content"] for i in indices or owners)
            ) == normalize(t["text"])
        record["link_box"] = box
    metrics["ambiguous"] += len(owners) > 1
    assess(metrics, blocks, (indices or owners) if len(owners) == 1 else [], ok)
    return sorted(set(indices + owners))


def assess(metrics, blocks, indices, correct):
    """Keep review status independent of correctness, including wrong accepts."""
    metrics["units"] += 1
    if not indices:
        metrics["missed"] += 1
        return
    state = "review" if any(blocks[i]["review"] for i in indices) else "accepted"
    metrics[state] += 1
    metrics["correct"] += correct
    metrics[state + "_correct"] += correct


def number(text):
    # Whole cells or whitespace tokens only. Preserve polarity, ignore grouping.
    text = text.strip().replace("−", "-")
    if not re.fullmatch(
        r"(?:[+-]?\$?|\(\$?)(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\)?", text
    ) or text.startswith("(") != text.endswith(")"):
        return None
    return Decimal(text.replace(",", "").replace("$", "").replace("(", "-").rstrip(")"))


def grid(block, t):
    data = block.get("content")
    merged = block.get("merged_header")
    if isinstance(data, str):
        parser = TableParser()
        parser.feed(data)
        parser.close()
        data = parser.rows if parser.supported else []
        if "merged_header" in t and t["merged_header"] in parser.spans and data:
            merged = t["merged_header"]
            if [x for x in data[0] if x] == [merged["text"]]:
                data = data[1:]
    if not isinstance(data, list) or not all(isinstance(row, list) for row in data):
        data = []
    return data, merged


def table_metrics(t, blocks, indices, metrics, record):
    block = blocks[indices[0]] if indices else {}
    data, merged = grid(block, t)
    rows = t["rows"]
    metrics["grid_shape"] += list(map(len, data)) == list(map(len, rows))
    if "merged_header" in t:
        metrics["merged_targets"] += 1
        metrics["merged_correct"] += merged == t["merged_header"]
    expected = Counter()
    for i, row in enumerate(rows):
        for j, label in enumerate(row):
            value = data[i][j] if i < len(data) and j < len(data[i]) else None
            present = isinstance(value, str)
            exact = present and normalize(value) == normalize(label)
            assess(metrics, blocks, indices if present else [], exact)
            key = "nonblank" if label else "blank"
            metrics[key] += 1
            metrics[key + "_correct"] += exact
            amount = number(label)
            if amount is None:
                continue
            expected[amount] += 1
            metrics["numeric_cells"] += 1
            parsed = number(value) if present else None
            metrics["numeric_position_correct"] += parsed == amount
            if present and not block["review"]:
                metrics["accepted_numeric"] += 1
                metrics["sign_correct"] += (
                    parsed is not None and amount.is_signed() == parsed.is_signed()
                )
    metrics["extra_cells"] += sum(
        max(0, len(row) - (len(rows[i]) if i < len(rows) else 0))
        for i, row in enumerate(data)
    )
    # Compare a multiset in the reference crop without borrowing any grid output.
    words = [
        (i, b)
        for i, b in enumerate(blocks)
        if b["kind"] == "text"
        and intersection(b["bbox"], t["box"]) > area(b["bbox"]) / 2
    ]
    found = Counter(
        v
        for _, b in words
        for word in b["content"].split()
        if (v := number(word)) is not None
    )
    record["text_blocks"] = [i for i, _ in words]
    metrics["number_tokens"] += sum(found.values())
    metrics["number_matches"] += sum((found & expected).values())


def rational_chain(text):
    """Only literal rational equalities with a single variable on the left."""
    parts = "".join(text.split()).rstrip(".,").split("=")
    if len(parts) < 2 or not re.fullmatch("[a-zA-Z]", parts[0]):
        return None
    values = []
    for expr in parts[1:]:
        if expr.startswith("{") and expr.endswith("}"):
            expr = expr[1:-1]
        match = re.fullmatch(
            r"\\frac\{(-?\d{1,12})(?:-([0-9]{1,12}))?\}\{(-?\d{1,12})(?:-([0-9]{1,12}))?\}",
            expr,
        )
        if not match:
            return None
        a, b, c, d = [int(x or 0) for x in match.groups()]
        if c == d:
            return None
        values.append(Fraction(a - b, c - d))
    return (parts[0], values[0]) if len(set(values)) == 1 else None


def chart_metrics(t, blocks, indices, metrics):
    payload = blocks[indices[0]]["content"] if indices else {}
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            payload = {}
    if not isinstance(payload, dict):
        payload = {}

    def strings(value):
        return (
            [strings(x) for x in value]
            if isinstance(value, list)
            else normalize(value)
            if isinstance(value, str)
            else value
        )

    ticks = payload.get("printed_ticks")
    labels = (
        ticks == t["printed_ticks"]
        and all(type(v) in (int, float) for axis in ticks for v in axis)
        and all(
            strings(payload.get(k)) == strings(t[k])
            for k in ("title", "axes", "printed_annotations")
        )
    )
    metrics["labels_correct"] += labels
    points = payload.get("estimated_points")
    if not isinstance(points, list):
        points = []
    metrics["extra_points"] += max(0, len(points) - len(t["estimated_points"]))
    for i, expected in enumerate(t["estimated_points"]):
        point = points[i] if i < len(points) else None
        valid = (
            isinstance(point, list)
            and len(point) == 2
            and all(
                type(v) in (float, int) and float("-inf") < v < float("inf")
                for v in point
            )
        )
        ok = valid and all(
            abs(Decimal(str(x)) - Decimal(str(y)))
            <= Decimal("0.05") * (Decimal(str(axis[-1])) - Decimal(str(axis[0])))
            for x, y, axis in zip(point, expected, t["printed_ticks"], strict=True)
        )
        metrics["with_labels"] += ok and labels
        assess(metrics, blocks, indices if valid else [], ok)


def measure(t, blocks):
    k = t["kind"]
    metrics = Counter(targets=1, units=0, correct=0, review=0, accepted=0, missed=0)
    record = {"book": t["book"], "page": t["page"], "kind": k, "region": t["box"]}
    if k == "columns":
        indices = column_metrics(t, blocks, metrics, record)
        metrics["localized"] += metrics["located"] == metrics["anchors"]
        metrics["detected"] += any(
            b["kind"] == "text" and iou(b["bbox"], box) >= 0.5
            for box, _ in t["order"]
            for b in blocks
        )
    else:
        kind = {"prose": "text", "footnote": "text", "diagram": "figure"}.get(k, k)
        indices, fit = locate(blocks, kind, t["box"], set())
        record["iou"] = fit
        metrics["detected"] += fit >= 0.5
        metrics["localized"] += bool(indices)
        if k in ("diagram", "footnote"):
            indices = link_metrics(t, blocks, indices, metrics, record)
        elif k == "table":
            table_metrics(t, blocks, indices, metrics, record)
        elif k == "chart":
            chart_metrics(t, blocks, indices, metrics)
        elif k == "equation":
            actual = blocks[indices[0]]["content"] if indices else ""
            latex = t["latex"]
            exact = "".join(actual.split()).rstrip(".,") == "".join(
                latex.split()
            ).rstrip(".,")
            metrics["notation_matches"] += bool(indices) and formula_tokens(
                actual
            ) == formula_tokens(latex)
            if not indices and fit >= 0.5:
                best = max(
                    (i for i, b in enumerate(blocks) if b["kind"] == "equation"),
                    key=lambda i: iou(blocks[i]["bbox"], t["box"]),
                )
                record["below_threshold_block"] = best
                metrics["near_notation_matches"] += formula_tokens(
                    blocks[best]["content"]
                ) == formula_tokens(latex)
            ref = rational_chain(latex)
            if ref is not None:
                metrics["rational_targets"] += 1
                metrics["rational_matches"] += ref == rational_chain(actual)
            assess(metrics, blocks, indices, exact)
        else:
            actual = normalize(" ".join(blocks[i]["content"] for i in indices))
            text = normalize(t["text"])
            metrics.update(characters=len(text), edits=edits(actual, text))
            assess(metrics, blocks, indices, actual == text)
    record.update(blocks=indices, metrics=dict(metrics))
    return record


def summarize(records):
    totals = {}
    for r in records:
        totals.setdefault(r["kind"], Counter()).update(r["metrics"])
    for kind, m in totals.items():
        for key in (
            "missed",
            "accepted",
            "review",
            "correct",
            "accepted_correct",
            "review_correct",
        ):
            m[key] += 0
        require(
            m["accepted"] + m["review"] + m["missed"] == m["units"], "unit accounting"
        )
        require(
            m["accepted_correct"] + m["review_correct"] == m["correct"],
            "correctness accounting",
        )
        m["wrong_accepted"] = m["accepted"] - m["accepted_correct"]
        m["quality"] = m["correct"] / m["units"] if m["units"] else None
        m["coverage"] = m["accepted"] / m["units"] if m["units"] else None
        m["review_fraction"] = (
            m["review"] / (m["units"] - m["missed"])
            if m["units"] > m["missed"]
            else None
        )
        m["conditional_accuracy"] = (
            m["correct"] / (m["units"] - m["missed"])
            if m["units"] > m["missed"]
            else None
        )
        if kind == "prose":
            m["cer"] = m["edits"] / m["characters"] if m["characters"] else None
        if kind == "table":
            m["number_recall"] = (
                m["number_matches"] / m["numeric_cells"] if m["numeric_cells"] else None
            )
            m["number_precision"] = (
                m["number_matches"] / m["number_tokens"] if m["number_tokens"] else None
            )
            m["accepted_sign_accuracy"] = (
                m["sign_correct"] / m["accepted_numeric"]
                if m["accepted_numeric"]
                else None
            )
    return totals


def benchmark(root, runs, release):
    # V1 verifies the render-to-original mapping, pinned subsets, engine and worker.
    frozen = evaluate(release, root / "runs/m1b-inputs", runs, root)
    targets = {(r["book"], r["page"]): r for r in release["pages"]}
    records = []
    for previous in frozen["records"]:
        book = previous["book"]
        target = label_v2(targets[book, previous["page"]])
        folder = runs / book
        doc = json.loads((folder / "document.json").read_text())
        index = previous["index"]
        require(
            doc["pages"][index]["sha256"] == previous["page_sha256"]
            and doc["extraction_version"] == frozen["books"][book]["version"],
            "changed run",
        )
        page = read_page(folder, doc, index)
        record = measure(target, page["blocks"])
        record.update(
            source_sha256=frozen["books"][book]["original_sha256"],
            page_sha256=previous["page_sha256"],
            subset_sha256=page["source_sha256"],
            index=index,
            version=doc["extraction_version"],
            v1_correct=previous["correct"],
        )
        records.append(record)
    return {
        "configuration": frozen["configuration"],
        "pages": len(records),
        "v1": frozen["categories"],
        "v2": summarize(records),
    }, records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="restored M1b archive")
    parser.add_argument(
        "runs", type=Path, help="directory containing native and adaptive run folders"
    )
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    root = args.root
    release = load_release(root / "reports/M1b-reference.json", root)
    summary = {
        "version": "m1b-v2.0",
        "scope": "Retrospective target regions only",
        "patch": PATCH,
        "policy": POLICY,
        "diagnostics": {
            "detection_iou": 0.5,
            "tight_line_iou": 0.60,
            "max_horizontal_edge_delta": 0.003,
            "max_center_delta_in_line_heights": 0.20,
            "contained_marker_iou": 0.20,
        },
        "milestone": "blocked",
        "unmeasured": [
            "independent citation correctness",
            "full-page omissions and spurious regions",
            "general mathematical equivalence",
            "definition links and general semantic fidelity",
            "independent chart series identity",
        ],
        "runs": {},
    }
    pages = {}
    for name, folder in [
        ("native", args.runs / "native"),
        ("adaptive", args.runs / "adaptive"),
        ("archived_paddle", root / "runs/m1b-paddle"),
    ]:
        result, rows = benchmark(root, folder, release)
        engine = result["configuration"]["engine"]
        expected = {
            "native": ("native", None),
            "adaptive": ("adaptive", "tesseract"),
            "archived_paddle": ("adaptive", "paddle"),
        }
        require(
            (engine["mode"], engine["ocr"]) == expected[name]
            and engine["device"] == "cpu",
            "unexpected CPU configuration",
        )
        summary["runs"][name] = result
        pages[name] = rows
    args.out.mkdir(exist_ok=True, parents=True)
    for name, obj in [("summary", summary), ("pages", pages)]:
        (args.out / f"{name}.json").write_text(
            json.dumps(obj, indent=2, sort_keys=True, allow_nan=False) + "\n"
        )


if __name__ == "__main__":
    main()
