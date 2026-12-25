"""Reproduce the exploratory OpenStax comparison in a private working directory."""

import argparse
import json
import os
import re
import subprocess
import time
from collections import Counter
from hashlib import sha256
from pathlib import Path

# One-based PDF pages, independent of the printed numbers.
BOOKS = {
    "principles-finance": (
        "d9dc9bc96cb6e3128a38aabf00609cc72d5e7721565fa3b5a672a41352f4a22c",
        [
            82,
            121,
            132,
            194,
            54,
            55,
            80,
            81,
            84,
            85,
            87,
            106,
            58,
            65,
            67,
            79,
            83,
            86,
            62,
            208,
            209,
            210,
            211,
            270,
            335,
            336,
            342,
            344,
            587,
            616,
        ],
    ),
    "calculus-volume-1": (
        "7303513c1927b9b6d04d150502e769cc1821638a24c774e2f6bba82bf9875990",
        [56, 62, 88, 91, 113, 126, 151, 155, 168, 350],
    ),
    "university-physics-volume-1": (
        "93652b69c43197d10dc83438b813b5f7515e61e7ea4336da8636ff902cb4aba8",
        [54, 57, 64, 69, 79, 83, 126, 245, 279, 361],
    ),
}


def prepare():
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    for name, (digest, pages) in BOOKS.items():
        path = Path(name + ".pdf")
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected edition of {name}")
        reader = PdfReader(path)
        for page in pages:
            writer.add_page(reader.pages[page - 1])
    writer.write("sample.pdf")


def regions():
    """Reproduce the three inputs for page-level and region-level routing."""
    from pypdf import PdfReader, PdfWriter

    reader = PdfReader("sample.pdf")
    writer = PdfWriter()
    for index, box in [
        (7, (156, 530, 408, 750)),
        (30, (116, 128, 495, 365)),
        (40, None),
    ]:
        page = reader.pages[index]
        if box:
            page.cropbox.lower_left = box[:2]
            page.cropbox.upper_right = box[2:]
        writer.add_page(page)
    writer.write("regions.pdf")


def ocr():
    # Independent CPU comparison. This engine is never used in the CLI.
    import pypdfium2 as pdf
    from rapidocr import RapidOCR

    engine = RapidOCR(
        params={
            "EngineConfig.onnxruntime.intra_op_num_threads": 1,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            "Global.use_cls": False,
        }
    )
    doc = pdf.PdfDocument("sample.pdf")
    with Path("rapid.jsonl").open("x") as stream:
        for i, page in enumerate(doc):
            start = time.monotonic()
            result = engine(page.render(scale=1.5).to_numpy().copy())
            print(
                json.dumps([i, time.monotonic() - start, result.txts or []]),
                file=stream,
                flush=True,
            )


def words(text):
    return Counter(re.findall(r"\w+", text.casefold()))


def compare():
    # Order-independent multiset overlap. Embedded PDF text misses raster content.
    reference = (
        subprocess.check_output(["pdftotext", "-enc", "UTF-8", "sample.pdf", "-"])
        .decode()
        .split("\f")
    )
    rows = [json.loads(line) for line in Path("rapid.jsonl").read_text().splitlines()]
    count = sum(len(nums) for _, nums in BOOKS.values())
    if len(reference) != count + 1 or [row[0] for row in rows] != list(range(count)):
        raise ValueError("incomplete or unordered comparison")
    folder = Path("sample-native")
    manifest = json.loads((folder / "document.json").read_text())
    if (
        not manifest["complete"]
        or manifest["config"]["source_sha256"]
        != sha256(Path("sample.pdf").read_bytes()).hexdigest()
    ):
        raise ValueError("sample mismatch")
    index = 0
    for name, (_, pages) in BOOKS.items():
        totals = Counter()
        for _ in pages:
            expected = words(reference[index])
            native = json.loads((folder / f"pages/{index:05}.json").read_text())
            texts = [b["content"] for b in native["blocks"] if b["kind"] == "text"]
            totals["reference"] += expected.total()
            for mode, lines in [("native", texts), ("ocr", rows[index][2])]:
                actual = words(" ".join(lines))
                totals[mode + "_matched"] += (expected & actual).total()
                totals[mode + "_total"] += actual.total()
            index += 1
        print(name, dict(totals))
    print("OCR page seconds", sum(row[1] for row in rows))


def probe(stage, models):
    """Score known regions independently of page layout detection."""
    os.environ.update(
        PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="True",
        HF_HUB_OFFLINE="1",
        OMP_NUM_THREADS="2",
        OPENBLAS_NUM_THREADS="1",
    )
    import pypdfium2 as pdf
    from paddleocr import ChartParsing, DocVLM

    options = {"device": "cpu", "cpu_threads": 2, "enable_mkldnn": False}
    if stage == "chart":
        engine = ChartParsing(
            model_dir=str(models / "PP-Chart2Table_safetensors"), **options
        )
        box = (320, 90, 810, 510)
        query = "Chart Recognition:"
    else:
        engine = DocVLM(
            model_name="PaddleOCR-VL-1.8-0.9B",
            model_dir=str(models / "PaddleOCR-VL-1.8"),
            **options,
        )
        box = (510, 1060, 710, 1330)
        query = "Table Recognition:"
    # Both regions are on PDF page 81 of the specified Finance edition.
    image = pdf.PdfDocument("sample.pdf")[7].render(scale=2).to_pil().crop(box)
    path = stage + ".png"
    image.save(path)
    start = time.monotonic()
    result = next(
        iter(engine.predict({"image": path, "query": query}, max_new_tokens=180))
    ).json
    print(
        json.dumps(
            {"seconds": time.monotonic() - start, "result": result["res"]["result"]}
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "stage", choices=["regions", "prepare", "ocr", "compare", "chart", "table"]
    )
    parser.add_argument("--models", type=Path, default=Path("../models"))
    args = parser.parse_args()
    if args.stage in ("chart", "table"):
        probe(args.stage, args.models)
    else:
        {"regions": regions, "prepare": prepare, "ocr": ocr, "compare": compare}[
            args.stage
        ]()
