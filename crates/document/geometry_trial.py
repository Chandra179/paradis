"""Compare table reconstruction on identical crops and archived page OCR."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pypdfium2 as pdf
from benchmark_v2 import grid, measure, summarize
from reference import load_release, require
from score import read_page
from table_geometry import geometry_tables, reconstruct


def compare_crop(target, raw, image):
    box = target["box"]
    require(raw["page"] == target["page"] and raw["bbox"] == box, "wrong crop")
    x, y, right, bottom = [
        round(v * d) for v, d in zip(box, image.size * 2, strict=True)
    ]
    require(raw["size"] == [right - x, bottom - y], "wrong dimensions")
    pred = raw["prediction"]
    ocr = pred["overall_ocr_res"]
    words = []
    for rect, text in zip(ocr["rec_boxes"], ocr["rec_texts"], strict=True):
        a, b, c, d = rect
        words.append(
            {
                "kind": "text",
                "method": "specialist",
                "content": text,
                "review": True,
                "bbox": [
                    (x + a) / image.width,
                    (y + b) / image.height,
                    (x + c) / image.width,
                    (y + d) / image.height,
                ],
            }
        )
    tables = pred["table_res_list"]
    require(len(tables) == 1, "expected one supplied crop")
    direct = {
        "kind": "table",
        "review": True,
        "content": tables[0]["pred_html"],
        "bbox": box,
    }
    rebuilt = [
        dict(v, kind="table", review=True)
        for v in reconstruct(words, box, lambda: image, image.height / image.width)
    ]
    return {"paddle_crop": words + [direct], "geometry_crop": words + rebuilt}


def run(root, trial, out):
    targets = load_release(root / "reports/M1b-reference.json", root)["pages"]
    inputs = json.loads((root / "runs/m1b-inputs/manifest.json").read_text())["inputs"]
    results = {}
    for target in targets:
        if target["kind"] != "table":
            continue
        book, n = target["book"], target["page"]
        with pdf.PdfDocument(root / (book + ".pdf")) as document:
            page = document[n - 1]
            image = page.render(scale=3).to_pil().copy()
            width, height = page.get_size()
        variants = compare_crop(
            target, json.loads((trial / f"crop-{n}.json").read_text()), image
        )
        index = inputs[book]["original_pdf_pages"].index(n)
        for name, run_dir in [
            ("adaptive", trial / "adaptive"),
            ("paddle_replay", root / "runs/m1b-paddle"),
        ]:
            folder = run_dir / book
            doc = json.loads((folder / "document.json").read_text())
            blocks = read_page(folder, doc, index)["blocks"]
            if name == "paddle_replay":
                geometry_tables(
                    SimpleNamespace(
                        width=width, height=height, bbox=(0, 0, width, height)
                    ),
                    blocks,
                    [],
                    lambda im=image: im,
                )
            variants[name] = blocks
        for name, blocks in variants.items():
            record = measure(target, blocks)
            match = record["blocks"]
            if match:
                block = blocks[match[0]]
                record["grid"], record["merged"] = grid(block, target)
                for k in ("header_paths", "cell_sources", "column_edges", "spans"):
                    if k in block:
                        record[k] = block[k]
            results.setdefault(name, []).append(record)
    summary = {k: summarize(rows)["table"] for k, rows in results.items()}
    out.mkdir(parents=True, exist_ok=True)
    for name, data in [("comparison", summary), ("tables", results)]:
        (out / f"{name}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
