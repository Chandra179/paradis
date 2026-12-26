"""Cross-check the two exit-1 runs from raw blocks without importing score.py.

This is a diagnostic for these specific inputs. The manually inspected page
orders and printed ticks below are proposals, never replacement gold labels.
"""

import argparse
import hashlib
import json
import re
from collections import Counter
from itertools import combinations
from math import comb
from pathlib import Path

import pypdfium2 as pdfium
from reference import load_release, require

RESULTS = Path(__file__).resolve().parents[2] / "docs/results"
# Zero-based indices into the frozen anchor list, read section by section.
SECTIONS = {99: [0, 1, 4, 5, 2, 3, 6, 7], 149: [0, 1, 4, 5, 2, 3, 6, 7]}


def clean(s):
    return " ".join(s.split())


def area(box):
    left, t, r, b = box
    return max(0, r - left) * max(0, b - t)


def overlap(a, b):
    shared = area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))
    return shared / (area(a) + area(b) - shared)


def enclosing(items):
    coords = list(zip(*(b["bbox"] for b in items), strict=True))
    return [min(coords[0]), min(coords[1]), max(coords[2]), max(coords[3])]


def order_audit(ref, blocks):
    lines = [(i, v) for i, v in enumerate(blocks) if v["kind"] == "text"]
    positions = []
    alternative = []
    details = []
    for box, text in ref["order"]:
        fit, index, block = max((overlap(box, b["bbox"]), i, b) for i, b in lines)
        require(fit < 0.75 or not block["review"], "unexpected review anchor")
        positions.append(index if fit >= 0.75 else None)
        exact = [i for i, v in lines if clean(v["content"]) == clean(text)]
        # Inspect the two rejected, nested lines on p.150 only. No global
        # relaxation and no credit for mere text occurrence elsewhere.
        recovered = (
            ref["page"] == 150
            and exact == [index]
            and fit < 0.75
            and all(abs(a - b) < 0.003 for a, b in zip(box, block["bbox"], strict=True))
        )
        alternative.append(index if recovered else positions[-1])
        details.append(
            {
                "iou": round(fit, 5),
                "index": index,
                "exact": index in exact,
                "recovered": recovered,
            }
        )
    require(
        len({i for i in alternative if i is not None})
        == sum(i is not None for i in alternative),
        "duplicate anchor",
    )
    order = SECTIONS.get(ref["page"], list(range(8)))

    def count(sequence):
        return sum(
            a is not None and b is not None and a < b
            for a, b in combinations(sequence, 2)
        )

    present = sum(i is not None for i in positions)
    return {
        "anchors": details,
        "pairs": comb(len(positions), 2),
        "located_pairs": comb(present, 2),
        "frozen": count(positions),
        "section_order": count([positions[i] for i in order]),
        "with_two_line_checks": count([alternative[i] for i in order]),
    }


def examine(t, blocks, source_text):
    k = t["kind"]
    if k == "columns":
        return order_audit(t, blocks)
    if k == "prose":
        text = clean(t["text"])
        require(
            "".join(text.split()) in "".join(source_text.split()), "excerpt not in PDF"
        )
        # Verify each three-line excerpt literally. Equality proves zero edits.
        lines = [b for b in blocks if b["kind"] == "text"]
        matches = [
            lines[i : i + 3]
            for i in range(len(lines) - 2)
            if clean(" ".join(b["content"] for b in lines[i : i + 3])) == text
        ]
        require(
            len(matches) == 1 and overlap(enclosing(matches[0]), t["box"]) >= 0.75,
            "prose mismatch",
        )
        return {
            "characters": len(text),
            "edits": 0,
            "accepted": not any(v["review"] for v in matches[0]),
        }
    if k in ("chart", "equation"):
        require(
            not any(
                b["kind"] == k and overlap(b["bbox"], t["box"]) >= 0.75 for b in blocks
            ),
            "new structured prediction",
        )
        result = {"structured_matches": 0}
        if k == "chart":
            result["points"] = len(t["estimated_points"])
            if t["page"] == 123:
                result["printed_y_ticks"] = [-6, -4, -2, 0, 2, 4, 6]
                result["reference_y_ticks"] = t["printed_ticks"][1]
        return result
    if k == "table":
        rows = t["rows"]
        expected = [v for row in rows for v in row]
        hits = [
            b
            for b in blocks
            if b["kind"] == "table" and overlap(t["box"], b["bbox"]) >= 0.75
        ]
        require(len(hits) <= 1, "multiple grids")
        if hits:
            require(hits[0]["content"] == rows and hits[0]["review"], "grid changed")
        return {
            "cells": len(expected),
            "blanks": expected.count(""),
            "negative": len(t.get("negative", [])),
            "correct": len(expected) if hits else 0,
            "matched_nonblank": sum(bool(v) for v in expected) if hits else 0,
            "best_figure_iou": round(
                max(
                    (
                        overlap(t["box"], b["bbox"])
                        for b in blocks
                        if b["kind"] == "figure"
                    ),
                    default=0,
                ),
                4,
            ),
        }
    if k == "diagram":
        hits = [
            b
            for b in blocks
            if b["kind"] == "figure" and overlap(t["box"], b["bbox"]) >= 0.75
        ]
        require(len(hits) == 1, "ambiguous figure")
        link = hits[0].get("link")
        if not link:
            return {"strict": False, "prefix": False}
        require(hits[0]["review"], "unexpected accepted caption")
        fit = overlap(t["caption_box"], link["bbox"])
        text = clean(link["text"])
        prefix = clean(t["caption_start"])
        start = f"FIGURE {t['figure']} {prefix}"
        return {
            "iou": round(fit, 5),
            "strict": fit >= 0.75 and text == prefix,
            "prefix": fit >= 0.75
            and re.match(re.escape(start) + r"(?:\s|$)", text) is not None,
        }
    require(k == "footnote", "unknown category")
    box, marker = t["marker"]
    links = [
        b
        for b in blocks
        if b["kind"] == "text" and b.get("link", {}).get("text") == marker
    ]
    if not links:
        return {"strict": False, "contained": False}
    require(len(links) == 1, "ambiguous marker")
    note = links[0]
    require(note["review"], "unexpected accepted footnote")
    left, u, r, b = note["link"]["bbox"]
    fit = overlap(box, [left, u, r, b])
    contained = box[0] <= left < r <= box[2] and box[1] <= u < b <= box[3]
    starts = (
        clean(t["text"]).startswith(clean(note["content"]))
        and overlap(note["bbox"], t["box"]) > 0
    )
    require(fit < 0.75, "recheck strict footnote result")
    return {
        "strict": False,
        "contained": contained and starts,
        "marker_iou": round(fit, 5),
        "first_line_iou": round(overlap(note["bbox"], t["box"]), 5),
    }


def run(root, mode, release):
    summary = json.loads((RESULTS / f"m1b-exit-1-{mode}.json").read_text())
    pages = []
    totals = Counter()
    counts = Counter()
    for book in release["sources"]:
        folder = root / "exit-1" / mode / book
        doc = json.loads((folder / "document.json").read_text())
        subset = summary["books"][book]["subset_sha256"]
        require(
            doc["complete"]
            and doc["config"]["source_sha256"] == subset
            and hashlib.sha256((folder / "source.pdf").read_bytes()).hexdigest()
            == subset,
            "wrong run",
        )
        targets = sorted(
            (t for t in release["pages"] if t["book"] == book), key=lambda t: t["page"]
        )
        with pdfium.PdfDocument(root / (book + ".pdf")) as pdf:
            for i, (t, entry) in enumerate(zip(targets, doc["pages"], strict=True)):
                raw = (folder / f"pages/{i:05}.json").read_bytes()
                require(
                    hashlib.sha256(raw).hexdigest() == entry["sha256"], "page checksum"
                )
                page = pdf[t["page"] - 1]
                record = examine(
                    t, json.loads(raw)["blocks"], page.get_textpage().get_text_bounded()
                )
                page.close()
                pages.append(
                    {"book": book, "page": t["page"], "kind": t["kind"], **record}
                )
                counts[t["kind"]] += 1
                totals.update(
                    {
                        t["kind"] + "_" + k: int(v)
                        for k, v in record.items()
                        if isinstance(v, int) and not k.endswith("_iou")
                    }
                )
    observed = {
        "prose_coverage": (totals["prose_accepted"], counts["prose"]),
        "prose_cer": (totals["prose_edits"], totals["prose_characters"]),
        "table_cell": (totals["table_correct"], totals["table_cells"]),
        "order_pair": (totals["columns_frozen"], totals["columns_pairs"]),
        "columns_coverage": (totals["columns_located_pairs"], totals["columns_pairs"]),
        "chart_coverage": (0, totals["chart_points"]),
        "equation_coverage": (0, counts["equation"]),
        "accepted_signs": (0, 0),
        "table_coverage": (0, totals["table_cells"]),
        "formula": (totals["equation_structured_matches"], counts["equation"]),
        "chart_labels": (totals["chart_structured_matches"], counts["chart"]),
        "diagram_coverage": (0, counts["diagram"]),
        "footnote_coverage": (0, counts["footnote"]),
        "caption_link": (totals["diagram_strict"], counts["diagram"]),
        "footnote_link": (totals["footnote_strict"], counts["footnote"]),
    }
    require(set(observed) == set(summary["tests"]), "missing checks")
    for key, (num, den) in observed.items():
        test = summary["tests"][key]
        require(
            (num, den) == (test["numerator"], test["denominator"]),
            f"recount differs {key}",
        )
    for key, test in summary["tests"].items():
        n, d = test["numerator"], test["denominator"]
        rate = n / d if d else None
        ok = d and (
            rate <= test["threshold"]
            if key == "prose_cer"
            else rate >= test["threshold"]
        )
        require(
            rate == test["rate"]
            and test["status"] == ("unmeasured" if not d else "pass" if ok else "fail"),
            f"calculation differs {key}",
        )
    return {"totals": dict(totals), "pages": pages}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    folder = parser.parse_args().root
    data = load_release(folder / "reports/M1b-reference.json", folder)
    print(
        json.dumps(
            {mode: run(folder, mode, data) for mode in ("native", "adaptive")}, indent=2
        )
    )
