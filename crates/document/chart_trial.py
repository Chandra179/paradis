"""Development probe for linear charts with colored lines on white paper."""

import argparse
import json
from pathlib import Path
from time import monotonic

import pypdfium2 as pdf
from charts import geometry, labels, trace
from fresh import VERSION, load_rows, save, verify_packet
from reference import PHYSICS, require
from review_packet import digest
from score import read_page, score_target


def audit(labels_path, root, output):
    rows = load_rows(labels_path)
    verify_packet(root)
    folder = root / "native"
    doc = json.loads((folder / "document.json").read_text())
    require(
        doc["complete"]
        and doc["config"]["engine"]["mode"] == "native"
        and doc["config"]["source_sha256"] == digest(root / "input.pdf")
        and len(doc["pages"]) == len(rows),
        "wrong native run",
    )
    records = []
    public = []
    with pdf.PdfDocument(root / "input.pdf") as sample:
        for i, row in enumerate(rows):
            if row["kind"] != "chart":
                continue
            page = read_page(folder, doc, i)
            figures = [b["bbox"] for b in page["blocks"] if b["kind"] == "figure"]
            require(len(figures) == 1, "expected a single native figure")
            box = figures[0]
            image = sample[i].render(scale=2).to_pil().convert("RGB")
            image = image.crop(
                [round(a * d) for a, d in zip(box, image.size * 2, strict=True)]
            )
            # These are assisted queries. Only x coordinates enter tracing.
            queries = [p[0] for p in row["estimated_points"]]
            stroke = (
                "dashed" if row["book"] == PHYSICS and row["page"] == 774 else "solid"
            )
            start = monotonic()
            geo = geometry(image)
            readings = labels(image, geo)
            points = trace(image, geo, readings, queries, stroke)
            seconds = monotonic() - start
            ticks = [readings[0], readings[1][::-1]]
            prediction = {
                "kind": "chart",
                "bbox": box,
                "review": True,
                "content": {"estimated_points": points, "printed_ticks": ticks},
            }
            scored = score_target(row, [prediction])
            correct = sum(
                a == b
                for axis, expected in zip(ticks, row["printed_ticks"], strict=True)
                for a, b in zip(axis, expected, strict=True)
            )
            counts = {
                "page": row["page"],
                "book": row["book"],
                "stroke": stroke,
                "points": scored["units"],
                "within_tolerance": scored["correct"],
                "max_axis_fraction_error": max(scored["point_errors"], default=None),
                "ticks": sum(map(len, ticks)),
                "numeric_ticks_correct": correct,
                "ticks_missing": sum(v is None for axis in ticks for v in axis),
                "full_labels_correct": scored["labels_correct"],
                "seconds": seconds,
            }
            public.append(counts)
            records.append(
                {
                    "index": i,
                    "geometry": geo,
                    "prediction": prediction,
                    "score": scored,
                    "counts": counts,
                }
            )
    output.mkdir()
    save(output / "predictions.json", records)
    save(
        output / "summary.json",
        {
            "version": VERSION,
            "scope": "Assisted development probe, given chart pages, stroke choices and reference x coordinates. Review only.",
            "source_sha256": digest(root / "input.pdf"),
            "pages": public,
            "totals": {
                key: sum(p[key] for p in public)
                for key in (
                    "points",
                    "within_tolerance",
                    "ticks",
                    "numeric_ticks_correct",
                    "ticks_missing",
                    "full_labels_correct",
                    "seconds",
                )
            },
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("labels_path", "root", "output"):
        parser.add_argument(arg, type=Path)
    audit(**vars(parser.parse_args()))
