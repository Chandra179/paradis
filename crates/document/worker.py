"""One local PDF per process. Stdout is reserved for the JSONL protocol."""

import hashlib
import json
import os
import resource
import subprocess
import sys
import time
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING

protocol = sys.stdout
sys.stdout = sys.stderr
root, mode, device, models, ocr, routing = sys.argv[1:]
root, models = Path(root), Path(models)
os.environ.update(
    PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="True",
    HF_HUB_OFFLINE="1",
    PADDLE_PDX_DISABLE_FALLBACK="True",
)


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise PermissionError("extraction is offline")


sys.addaudithook(offline)
import pdfplumber  # noqa: E402 - install the offline audit hook first

# Rust embeds adaptive.py before this script.
if TYPE_CHECKING:
    from adaptive import (  # noqa: TC004
        build_specialists,
        column_lines,
        fit_column_ink,
        link_sources,
        route_regions,
    )
    from bars import page_inventory, vector_bars  # noqa: TC004
    from charts import chart_blocks  # noqa: TC004
    from native_rows import recover_native_rows  # noqa: TC004
    from table_geometry import geometry_tables  # noqa: TC004

MOBILE = {
    "text_detection": "PP-OCRv5_mobile_det",
    "text_recognition": "PP-OCRv5_mobile_rec",
}
STRUCTURE = dict(
    textline_orientation="PP-LCNet_x1_0_textline_ori",
    **MOBILE,
    layout_detection="PP-DocLayout_plus-L",
    region_detection="PP-DocBlockLayout",
    table_classification="PP-LCNet_x1_0_table_cls",
    wired_table_structure_recognition="SLANeXt_wired",
    wireless_table_structure_recognition="SLANet_plus",
    wired_table_cells_detection="RT-DETR-L_wired_table_cell_det",
    wireless_table_cells_detection="RT-DETR-L_wireless_table_cell_det",
    table_orientation_classify="PP-LCNet_x1_0_doc_ori",
    formula_recognition="PP-FormulaNet_plus-L",
)


def emit(value):
    print(json.dumps(value, allow_nan=False), file=protocol, flush=True)


def model_config():
    if mode == "native":
        return {}, {}
    names = STRUCTURE if mode in ("structure", "adaptive") else MOBILE
    if mode == "adaptive" and (models / "PP-FormulaNet_plus-S").is_dir():
        names = dict(names, small_formula="PP-FormulaNet_plus-S")
    if routing == "content":
        names = dict(
            names,
            small_formula="PP-FormulaNet_plus-S",
            medium_formula="PP-FormulaNet_plus-M",
        )
        for role in (
            "layout_detection",
            "text_detection",
            "text_recognition",
            "small_formula",
            "medium_formula",
        ):
            if not (models / names[role]).is_dir():
                raise FileNotFoundError(f"missing local model {names[role]}")
    options, hashes = {}, {}
    for key, name in names.items():
        directory = models / name
        if mode == "adaptive" and not directory.is_dir():
            continue
        required = ["inference.json", "inference.pdiparams"]
        for f in required + ["inference.yml"]:
            if not (directory / f).is_file():
                raise FileNotFoundError(f"missing local model {name}/{f}")
        digest = hashlib.sha256()
        for path in sorted(directory.iterdir()):
            if path.is_file():
                digest.update(path.name.encode())
                with path.open("rb") as stream:
                    digest.update(hashlib.file_digest(stream, "sha256").digest())
        hashes[name] = digest.hexdigest()
        options[key + "_model_dir"] = str(directory.resolve())
        if key not in ("small_formula", "medium_formula"):
            options[key + "_model_name"] = name
    return options, hashes


def load(options):
    if not options:
        return None
    from paddleocr import PaddleOCR, PPStructureV3

    options.update(
        device=device,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        enable_mkldnn=False,
        cpu_threads=4,
    )
    if mode == "structure":
        return PPStructureV3(use_chart_recognition=False, **options)
    return PaddleOCR(**options)


def extract(page, engine, pdf_page):
    # pdfplumber reports displayed coordinates relative to the MediaBox.
    crop = page.crop(page.cropbox) if page.cropbox != page.bbox else page
    blocks, warnings = [], []
    tables, decisions = [], []
    if mode == "structure":
        warnings.append("chart transcription disabled, verify values in source")
    x, y, _, _ = crop.bbox

    def add(kind, box, content, method, confidence=None, review=False):
        left_edge, t, r, b = box
        if mode == "adaptive" and kind == "figure":
            visible = (
                max(left_edge, x),
                max(t, y),
                min(r, crop.bbox[2]),
                min(b, crop.bbox[3]),
            )
            if tuple(box) != visible:
                warnings.append("image clipped to visible page")
            left_edge, t, r, b = visible
        bbox = [
            (left_edge - x) / crop.width,
            (t - y) / crop.height,
            (r - x) / crop.width,
            (b - y) / crop.height,
        ]
        if not (0 <= bbox[0] < bbox[2] <= 1 and 0 <= bbox[1] < bbox[3] <= 1):
            warnings.append("invalid or clipped region omitted")
            return
        blocks.append(
            {
                "kind": kind,
                "bbox": bbox,
                "content": content,
                "method": method,
                "confidence": confidence,
                "review": review,
            }
        )

    if mode in ("native", "hybrid", "adaptive"):
        if crop.curves or crop.rects:
            warnings.append("vector graphics present, verify diagrams and charts")
        if any(c.get("text") == "\ufffd" for c in crop.chars):
            warnings.append("unrecognized character in native text")
        grids = crop.find_tables()
        lines = crop.extract_text_lines(return_chars=mode == "adaptive")
        rendered = None
        if mode == "adaptive":
            lines = column_lines(crop, lines, grids)
            if any(line.get("column") for line in lines):
                rendered = crop.to_image(resolution=216).original.convert("RGB")
                fit_column_ink(crop, lines, rendered)
        for line in lines:
            add(
                "text",
                [line[k] for k in ("x0", "top", "x1", "bottom")],
                line["text"],
                "native",
            )
        for table in grids:
            values = table.extract()
            tables.append((table, values))
            add("table", table.bbox, values, "native", review=True)
        for img in crop.images:
            add(
                "figure",
                [img[k] for k in ("x0", "top", "x1", "bottom")],
                "embedded image",
                "native",
                review=True,
            )

    route = "native"
    has_text = any(b["kind"] == "text" for b in blocks)
    if mode == "adaptive":
        decisions = route_regions(
            crop, blocks, tables, engine, warnings, rendered, lines, geometry_tables
        )
        recover_native_rows(crop, tables, blocks, decisions)
        link_sources(crop, blocks, pdf_page)
        vector_bars(crop, blocks, decisions, warnings)
        if ocr == "tesseract":
            chart_blocks(pdf_page, crop, blocks, decisions, warnings)
        route = "adaptive"
    elif engine and (mode != "hybrid" or not has_text or crop.images):
        import numpy as np

        route = (
            mode
            if mode != "hybrid"
            else ("embedded images" if has_text else "no native text")
        )
        image = crop.to_image(resolution=144).original.convert("RGB")
        pixels = np.asarray(image)[:, :, ::-1].copy()
        result = next(iter(engine.predict(pixels))).json["res"]

        def units(box):
            return [
                float(v)
                * (
                    crop.width / image.width
                    if i % 2 == 0
                    else crop.height / image.height
                )
                + (x if i % 2 == 0 else y)
                for i, v in enumerate(box)
            ]

        if mode == "structure":
            for item in result["parsing_res_list"]:
                label = item["block_label"]
                kind = {
                    "formula": "equation",
                    "display_formula": "equation",
                    "table": "table",
                    "image": "figure",
                    "chart": "chart",
                    "figure": "figure",
                }.get(label, "text")
                add(
                    kind,
                    units(item["block_bbox"]),
                    item["block_content"],
                    "structure",
                    review=True,
                )
        else:
            for box, text, score in zip(
                result["rec_boxes"],
                result["rec_texts"],
                result["rec_scores"],
                strict=True,
            ):
                left_edge, t, r, b = units(box)
                # Prefer selectable text where OCR overlaps an existing line.
                if (
                    mode == "hybrid"
                    and has_text
                    and any(
                        line["x0"] < r
                        and line["x1"] > left_edge
                        and line["top"] < b
                        and line["bottom"] > t
                        for line in lines
                    )
                ):
                    continue
                add("text", [left_edge, t, r, b], text, "paddle", score, review=True)

    if not any(b["kind"] in ("text", "table", "equation", "chart") for b in blocks):
        warnings.append("no text extracted")
    return {
        "blocks": blocks,
        "decisions": decisions,
        **({"inventory": page_inventory(crop, blocks)} if mode == "adaptive" else {}),
        "warnings": warnings,
        "route": route,
        "crop": crop.bbox,
        "rotation": page.rotation,
        "index": page.page_number - 1,
    }


def main():
    if device == "gpu":
        import paddle

        if not paddle.device.cuda.device_count():
            emit({"error": "NVIDIA GPU unavailable"})
            sys.exit(1)
    options, hashes = model_config()
    if (
        mode == "adaptive"
        and ocr == "paddle"
        and any(name not in hashes for name in MOBILE.values())
    ):
        emit({"error": "adaptive Paddle OCR requires both local mobile models"})
        sys.exit(1)
    packages = ["pdfplumber", "pdfminer.six", "pypdfium2", "Pillow"]
    if options:
        packages.extend(
            [
                "paddleocr",
                "paddlex",
                "tokenizers",
                "paddlepaddle-gpu" if device == "gpu" else "paddlepaddle",
            ]
        )
    if mode == "adaptive" and ocr == "tesseract":
        hashes["tesseract"] = subprocess.check_output(
            ["tesseract", "--version"], text=True
        ).splitlines()[0]
        languages = subprocess.check_output(["tesseract", "--list-langs"], text=True)
        if "eng" not in languages.splitlines():
            emit({"error": "missing Tesseract English data"})
            sys.exit(1)
        directory = languages.splitlines()[0].split('"')
        if len(directory) > 1:
            with (Path(directory[1]) / "eng.traineddata").open("rb") as stream:
                hashes["eng.traineddata"] = hashlib.file_digest(
                    stream, "sha256"
                ).hexdigest()
    from contextlib import nullcontext

    import pypdfium2

    with (
        pdfplumber.open(root / "source.pdf") as pdf,
        (
            pypdfium2.PdfDocument(root / "source.pdf")
            if mode == "adaptive"
            else nullcontext()
        ) as sample,
    ):
        emit(
            {
                **({"routing": routing} if routing == "content" else {}),
                "count": len(pdf.pages),
                "mode": mode,
                "ocr": ocr if mode == "adaptive" else None,
                "device": device,
                "models": hashes,
                "versions": {p: metadata.version(p) for p in packages},
            }
        )
        start = int(input())
        before = time.monotonic()
        if mode == "adaptive":
            engine = build_specialists(options, device, ocr, STRUCTURE)
        else:
            engine = load(options) if start < len(pdf.pages) else None
        emit({"load_seconds": time.monotonic() - before})
        for page in pdf.pages[start:]:
            before = time.monotonic()
            pdf_page = sample[page.page_number - 1] if sample is not None else None
            try:
                data = extract(page, engine, pdf_page)
            finally:
                if pdf_page is not None:
                    pdf_page.close()
            data.update(
                seconds=time.monotonic() - before,
                peak_rss_kib=resource.getrusage(0).ru_maxrss,
            )
            emit(data)
            page.close()


try:
    main()
except Exception as error:  # noqa: BLE001 - report adapter failures without leaking PDF text
    emit(
        {
            "error": str(error)
            if isinstance(error, FileNotFoundError)
            else type(error).__name__
        }
    )
    sys.exit(1)
