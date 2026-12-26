"""Container protocol adapter. Only upstream engines interpret document content."""

import json
import os
import resource
import sys
import time
from importlib.metadata import distributions
from pathlib import Path

protocol = os.fdopen(os.dup(1), "w")
os.dup2(2, 1)
sys.stdout = sys.stderr


def send(**data):
    print(json.dumps(data, allow_nan=False), file=protocol, flush=True)


def block(label, rect, width, height, content):
    kind = {
        "formula": "equation",
        "picture": "figure",
        "image": "figure",
        "interline_equation": "equation",
        "display_formula": "equation",
    }.get(label.lower(), label.lower())
    if kind not in ("chart", "figure", "table", "equation"):
        kind = "text"
    return {
        "kind": kind,
        "label": label,
        "method": "structure",
        "review": True,
        "bbox": [
            float(v) / s
            for v, s in zip(rect, (width, height, width, height), strict=True)
        ],
        "content": content or "",
    }


def lightweight(path):
    from docling_parse.pdf_parser import DoclingPdfParser

    doc = DoclingPdfParser().load(path)
    ocr = None

    def parse(i, page):
        nonlocal ocr
        p = doc.get_page(i + 1)
        w, h = p.dimension.width, p.dimension.height
        blocks = []
        raw = []
        for item in [*p.textline_cells, *p.bitmap_resources]:
            box = item.rect.to_bounding_box().to_top_left_origin(page_height=h)
            raw.append(
                {
                    "rect": box.model_dump(mode="json"),
                    "text": getattr(item, "text", None),
                }
            )
            blocks.append(
                block(
                    "text" if hasattr(item, "text") else "picture",
                    [box.l, box.t, box.r, box.b],
                    w,
                    h,
                    getattr(item, "text", ""),
                )
            )
        if not p.textline_cells:
            from rapidocr import RapidOCR

            if ocr is None:
                ocr = RapidOCR(
                    params={
                        "EngineConfig.onnxruntime.intra_op_num_threads": 3,
                        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                    }
                )
            image = page.render(scale=3).to_pil().convert("RGB")
            result = ocr(image)
            if result.boxes is not None:
                for poly, text, score in zip(
                    result.boxes, result.txts, result.scores, strict=True
                ):
                    raw.append(
                        {"polygon": poly.tolist(), "text": text, "score": float(score)}
                    )
                    blocks.append(
                        block("text", [*poly.min(0), *poly.max(0)], *image.size, text)
                    )
        return (
            blocks,
            raw,
            [
                "Text-only profile. Table structure, formulas and chart values unavailable."
            ],
        )

    return parse


def initialize(engine, path):
    if engine == "docling-lite":
        return lightweight(path)
    if engine == "docling":
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import (
            PdfPipelineOptions,
            RapidOcrOptions,
        )
        from docling.document_converter import DocumentConverter, PdfFormatOption

        options = PdfPipelineOptions(
            ocr_options=RapidOcrOptions(backend="onnxruntime"),
            do_formula_enrichment=True,
            do_picture_classification=True,
            do_chart_extraction=True,
        )
        converter = DocumentConverter(
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
        )

        def parse(i, page):
            doc = converter.convert(path, page_range=(i + 1, i + 1)).document
            blocks = []
            for item, _ in doc.iterate_items():
                for loc in getattr(item, "prov", []):
                    size = doc.pages[loc.page_no].size
                    b = loc.bbox.to_top_left_origin(page_height=size.height)
                    label = item.label.value
                    content = getattr(item, "text", "")
                    if label == "table":
                        content = item.export_to_html(doc=doc)
                    elif label == "picture" and item.meta and item.meta.classification:
                        prediction = item.meta.classification.get_main_prediction()
                        if prediction.class_name in ("bar_chart", "line_chart"):
                            label = "chart"
                            if item.meta.tabular_chart:
                                content = item.meta.tabular_chart.model_dump_json()
                    blocks.append(
                        block(
                            label,
                            [b.l, b.t, b.r, b.b],
                            size.width,
                            size.height,
                            content,
                        )
                    )
            return blocks, doc.export_to_dict(), []

        return parse
    if engine == "surya":
        home = Path.home()
        os.environ.setdefault("SURYA_INFERENCE_PARALLEL", "1")
        os.environ.setdefault(
            "LLAMA_CPP_EXTRA_ARGS", "--threads 1 --threads-batch 1 --poll 0"
        )
        os.environ.setdefault(
            "LLAMA_CPP_BINARY", str(home / "llama-b13721/llama-server")
        )
        for var, name in [
            ("MODEL", "surya-2.5.gguf"),
            ("MMPROJ", "surya-2.5-mmproj.gguf"),
        ]:
            if (home / name).is_file():
                os.environ.setdefault(f"SURYA_GGUF_LOCAL_{var}_PATH", str(home / name))
        from surya.inference import SuryaInferenceManager
        from surya.layout import LayoutPredictor
        from surya.recognition import RecognitionPredictor

        manager = SuryaInferenceManager()
        layout, ocr = LayoutPredictor(manager), RecognitionPredictor(manager)

        def parse(i, page):
            img = page.render(scale=3).to_pil().convert("RGB")
            result = ocr([img], layout([img]), full_page=False)[0]
            return (
                [block(b.label, b.bbox, *img.size, b.html) for b in result.blocks],
                result.model_dump(mode="json"),
                [],
            )

        return parse
    if engine == "mineru":
        from mineru.parser import parse as parse_pdf

        def parse(i, page):
            raw = parse_pdf(path, tier="standard", page_range=str(i + 1)).to_dict()
            (info,) = raw["pages"]
            blocks = []
            for item in info["blocks"]:
                if not item.get("bbox"):
                    continue
                parts = item.get("content", [])
                if isinstance(parts, str):
                    content = parts
                else:
                    content = "".join(
                        part["content"]
                        for part in parts
                        if isinstance(part.get("content"), str)
                    )
                blocks.append(block(item["type"], item["bbox"], 1, 1, content))
            return blocks, raw, []

        return parse
    if engine not in ("pp-structure", "paddleocr-vl"):
        raise ValueError(engine)
    from paddleocr import PaddleOCRVL, PPStructureV3

    model = (PPStructureV3 if engine == "pp-structure" else PaddleOCRVL)(
        device="cpu",
        cpu_threads=2,
        enable_mkldnn=engine != "pp-structure",
        use_chart_recognition=True,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
    )

    def parse(i, page):
        import numpy as np

        img = page.render(scale=3).to_pil().convert("RGB")
        raw = list(model.predict(np.array(img)[:, :, ::-1].copy()))[0].json["res"]
        return (
            [
                block(b["block_label"], b["block_bbox"], *img.size, b["block_content"])
                for b in raw["parsing_res_list"]
            ],
            raw,
            [],
        )

    return parse


def main():
    import pypdfium2

    path = Path("/source.pdf")
    pdf = pypdfium2.PdfDocument(path)
    engine = sys.argv[1]
    send(
        count=len(pdf),
        mode=engine,
        device="cpu",
        versions={d.name: d.version for d in distributions()},
    )
    start = int(input())
    t = time.monotonic()
    if start < len(pdf):
        parse = initialize(engine, path)
    send(load_seconds=time.monotonic() - t)
    for i in range(start, len(pdf)):
        t = time.monotonic()
        page = pdf[i]
        blocks, raw, warnings = parse(i, page)
        page.close()
        if not blocks:
            warnings.append("No located content")
        if any(b["kind"] in ("chart", "figure") for b in blocks):
            warnings.append(
                "Visual values unavailable or unverified. Refer to original page."
            )
        send(
            index=i,
            blocks=blocks,
            raw=raw,
            warnings=warnings,
            seconds=time.monotonic() - t,
            peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        send(error=str(exc))
        raise
    finally:
        protocol.close()
