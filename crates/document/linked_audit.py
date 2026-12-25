"""Additional development diagnostics for dense traces and caption prefixes."""

import argparse
import json
from pathlib import Path

from fresh import VERSION, load_rows, save, verify_packet
from reference import PHYSICS, POLICY, require
from review_packet import digest
from score import iou, normalize, read_page


def assess(row, chart):
    # Series identities come from the earlier visual audit at scoring time only.
    stroke = "dashed" if row["book"] == PHYSICS and row["page"] == 774 else "solid"
    points = next(
        (s["estimated_points"] for s in chart["series"] if s["stroke"] == stroke), []
    )
    return measure(row, chart, points)


def measure(row, chart, points):
    samples = chart["x_samples"]
    errors = []
    for x, y in row["estimated_points"]:
        i = min(range(len(samples)), key=lambda i: abs(samples[i] - x))
        if not points or points[i] is None:
            continue
        errors.append(
            max(
                abs(v - target) / (axis[-1] - axis[0])
                for v, target, axis in zip(
                    points[i], (x, y), row["printed_ticks"], strict=True
                )
            )
        )
    return {
        "series": len(chart["series"]),
        "axes": sum(
            normalize(a) == normalize(b)
            for a, b in zip(chart["axes"], row["axes"], strict=True)
        ),
        "ticks": sum(
            a == b
            for observed, expected in zip(
                chart["printed_ticks"], row["printed_ticks"], strict=True
            )
            for a, b in zip(observed, expected, strict=False)
        ),
        "sampled": len(errors),
        "within_tolerance": sum(
            e <= POLICY["maximum_chart_error_fraction_of_axis_span"] for e in errors
        ),
        "max_error": max(errors, default=None),
    }


def audit(labels, root):
    rows = load_rows(labels)
    verify_packet(root)
    folder = root / "tesseract"
    doc = json.loads((folder / "document.json").read_text())
    engine = doc["config"]["engine"]
    require(
        doc["complete"]
        and doc["config"]["source_sha256"] == digest(root / "input.pdf")
        and len(doc["pages"]) == len(rows)
        and engine["mode"] == "adaptive"
        and engine["ocr"] == "tesseract",
        "wrong extraction",
    )
    charts = []
    captions = []
    total = 0
    for i, row in enumerate(rows):
        blocks = read_page(folder, doc, i)["blocks"]
        total += sum(b["kind"] == "chart" for b in blocks)
        if row["kind"] not in ("chart", "diagram"):
            continue
        kind = "chart" if row["kind"] == "chart" else "figure"
        candidates = [
            b
            for b in blocks
            if b["kind"] == kind
            and iou(b["bbox"], row["box"]) >= POLICY["minimum_region_iou"]
        ]
        if len(candidates) != 1:
            continue
        block = candidates[0]
        if kind == "chart":
            require(block["review"], "unreviewed chart")
            charts.append(
                {"page": row["page"], **assess(row, json.loads(block["content"]))}
            )
        elif link := block.get("link"):
            captions.append(
                {
                    "page": row["page"],
                    "caption_iou": iou(link["bbox"], row["caption_box"]),
                    "prefix": normalize(link["text"]).startswith(
                        normalize(row["caption_start"])
                    ),
                }
            )
    return {
        "version": VERSION,
        "scope": "Post-hoc diagnostic. Score nearest automatic samples by the previously reviewed stroke. Compare caption prefixes on localized figures.",
        "worker": doc["config"]["worker"],
        "all_chart_blocks": total,
        "charts": charts,
        "captions": captions,
        "chart_totals": {
            k: sum(c[k] for c in charts)
            for k in ("series", "axes", "ticks", "sampled", "within_tolerance")
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    save(args.root / "linked-audit.json", audit(args.labels, args.root))
