"""Build a small real-PDF comparison set from verified originals."""

import argparse
import json
import re
from html import unescape
from itertools import combinations
from pathlib import Path

from score import TableParser, file_hash, iou
from unimer import ENGINES, normalize, unwrap

CDC = "db507"
ACC = "principles-financial-accounting"
PHY = "university-physics-volume-1"
CAL = "calculus-volume-1"
PAGES = [(CDC, 2), (PHY, 114), (PHY, 39), (ACC, 105), (CAL, 40)]


def prepare(root, out):
    import pypdfium2 as pdf

    sources = json.loads(Path(__file__).with_name("real_sources.json").read_text())
    out.mkdir(parents=True, exist_ok=True)
    output = pdf.PdfDocument.new()
    for book, page in PAGES:
        path = root / (book + ".pdf")
        if file_hash(path) != sources[book]["sha256"]:
            raise ValueError(path)
        with pdf.PdfDocument(path) as doc:
            output.import_pages(doc, [page - 1])
    output.save(out / "real.pdf")
    output.close()
    (out / "sources.json").write_text(json.dumps(sources, indent=2))


# One annotated region per full page. The three anchors are in reading order.
TARGETS = [
    (
        "chart",
        [0.146, 0.36, 0.854, 0.73],
        ["general fertility rate", "birth rates declined", "prenatal care beginning"],
    ),
    (
        "chart",
        [0.35, 0.07, 0.69, 0.315],
        ["graph depicts", "total displacement", "a cyclist rides"],
    ),
    (
        "illustration",
        [0.23, 0.37, 0.77, 0.57],
        [
            "precision of measurements",
            "spread of the measured values",
            "restaurant in a city",
        ],
    ),
    (
        "table",
        [0.16, 0.415, 0.465, 0.548],
        ["forest company", "hudson roofing company", "prepare an income statement"],
    ),
    (
        "equation",
        [0.41, 0.567, 0.55, 0.584],
        ["slope of this line", "standard form of a line", "finding the slope"],
    ),
]


def page_score(blocks, index):
    kind, target, anchors = TARGETS[index]

    # The two bullseye illustrations can also be returned as independent panels.
    regions = [target]
    if kind == "illustration":
        regions.extend([[0.23, 0.37, 0.46, 0.57], [0.54, 0.37, 0.77, 0.57]])

    def best(label, boxes=regions):
        return max(
            (
                (max(iou(b["bbox"], box) for box in boxes), i)
                for i, b in enumerate(blocks)
                if b["kind"] == label
            ),
            default=(0, None),
        )

    text = " ".join(b["content"] for b in blocks if b["kind"] == "text")
    text = " ".join(unescape(re.sub("<[^>]*>", " ", text)).casefold().split())
    pos = [text.find(a) for a in anchors]
    score, match = best("chart" if kind == "illustration" else kind)
    row = {
        "target": kind,
        "text_anchors": sum(p >= 0 for p in pos),
        "ordered_pairs": sum(0 <= a < b for a, b in combinations(pos, 2)),
        "visible_pairs": sum(a >= 0 and b >= 0 for a, b in combinations(pos, 2)),
        "best_iou": round(score, 4),
    }
    if kind == "illustration":
        row["chart_false_alarm"] = score >= 0.5
        row["figure_found"] = best("figure")[0] >= 0.5
        return row
    row["located"] = score >= 0.5
    content = blocks[match]["content"] if row["located"] else ""
    if kind == "table":
        parser = TableParser()
        parser.feed(content)
        expected = ["3250", "1760", "3000", "175", "260", "2500", "2390", "4250"]
        row["correct_amount_cells"] = sum(
            len(cells) > 1 and re.sub(r"[$,\s]", "", cells[1] or "") == amount
            for cells, amount in zip(parser.rows, expected, strict=False)
        )
    if kind == "equation":
        # Keep strict localization and separately flag boxes spanning the number (1.4).
        row["located_with_number"] = (
            best("equation", [[0.41, 0.567, 0.875, 0.584]])[0] >= 0.5
        )
        row["exact_latex"] = normalize(unwrap(content)) == "y-y_1=m(x-x_1)"
    if kind == "chart":
        row["generic_figure"] = best("figure")[0] >= 0.5
        row["has_payload"] = bool(content.strip())
        if index == 0:
            from collections import Counter

            expected = Counter("13.9 13.6 13.1 5.6 5.6 5.5 26.6 25.8 24.6".split())
            row["bar_values_present"] = sum(
                (expected & Counter(re.findall(r"\b\d+\.\d+\b", content))).values()
            )
    return row


def report(out, *, partial=False):
    digest = file_hash(out / "real.pdf")
    results = {}
    pending = []
    for engine in ENGINES:
        stream = out / (engine + ".jsonl")
        lines = stream.read_text().splitlines() if stream.exists() else []
        if len(lines) < len(PAGES) + 2:
            if not partial:
                raise ValueError(f"Incomplete or missing stream: {engine}")
            pending.append(engine)
            continue
        header, load, *pages = map(json.loads, lines)
        if (header["mode"], header["source_sha256"], header["count"]) != (
            engine,
            digest,
            len(PAGES),
        ) or [p["index"] for p in pages] != list(range(len(PAGES))):
            raise ValueError(engine)
        rows = [page_score(p["blocks"], p["index"]) for p in pages]
        results[engine] = {
            "pages": rows,
            "text_anchors": sum(r["text_anchors"] for r in rows),
            "ordered_pairs": sum(r["ordered_pairs"] for r in rows),
            "visible_pairs": sum(r["visible_pairs"] for r in rows),
            "load_seconds": round(load["load_seconds"], 3),
            "page_seconds": [round(p["seconds"], 3) for p in pages],
            "worker_peak_rss_kib": max(p["peak_rss_kib"] for p in pages),
        }
    if not results:
        raise ValueError("No complete streams")
    return {"pages": PAGES, "sha256": digest, "pending": pending, "engines": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--prepare", type=Path)
    action.add_argument(
        "--partial",
        action="store_true",
        help="skip missing or short streams, listing them as pending",
    )
    args = parser.parse_args()
    if args.prepare:
        prepare(args.prepare, args.out)
    else:
        print(json.dumps(report(args.out, partial=args.partial), indent=2))
