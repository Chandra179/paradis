"""Compare local FormulaNet models on the development table in regions.pdf."""

import argparse
import json
import os
import re
import time
from pathlib import Path

import pdfplumber
from adaptive import Specialists, route_regions

REFERENCE = ["f(x)+c", "f(x)-c", "f(x+c)", "f(x-c)", "cf(x)", "f(cx)", "-f(x)", "f(-x)"]


def crops(path):
    images = []

    def capture(image):
        images.append(image)
        return []

    with pdfplumber.open(path) as pdf:
        page = pdf.pages[1]
        crop = page.crop(page.cropbox)
        tables = [(t, t.extract()) for t in crop.find_tables()]
        engine = Specialists({"formula": ("capture", lambda: capture)})
        events = route_regions(crop, [], tables, engine, [])
        cells = [
            (e.get("row"), e.get("column")) for e in events if e["task"] == "formula"
        ]
        if cells != [(i, 0) for i in range(1, 9)] or len(images) != 8:
            raise ValueError(f"Unexpected routing for Table 1.7: {cells}")
    return images


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--pdf", type=Path, default=Path("regions.pdf"))
    parser.add_argument("--batch", type=int, nargs="+", default=[1, 4])
    args = parser.parse_args()
    if any(size < 1 for size in args.batch):
        parser.error("batch sizes must be positive")
    os.environ.update(PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="True", HF_HUB_OFFLINE="1")
    import numpy as np
    from paddleocr import FormulaRecognition

    images = [np.asarray(im)[:, :, ::-1].copy() for im in crops(args.pdf)]
    started = time.monotonic()
    model = FormulaRecognition(
        model_name=args.model.name,
        model_dir=str(args.model.resolve()),
        device="cpu",
        cpu_threads=4,
        enable_mkldnn=False,
    )
    loaded = time.monotonic() - started
    for batch in args.batch:
        start = time.monotonic()
        results = [
            item.json["res"]["rec_formula"]
            for item in model.predict(images, batch_size=batch)
        ]
        matches = [
            re.sub(r"\\left|\\right|\s", "", value) == expected
            for value, expected in zip(results, REFERENCE, strict=True)
        ]
        print(
            json.dumps(
                {
                    "model": args.model.name,
                    "batch": batch,
                    "load_seconds": loaded,
                    "seconds": time.monotonic() - start,
                    "matches": sum(matches),
                    "total": len(matches),
                    "results": results,
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
