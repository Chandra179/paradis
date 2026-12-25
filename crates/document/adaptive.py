"""Region routing. Adapters return (kind, crop-relative box, value, score)."""

import csv
import hashlib
import io
import math
import subprocess
import time
from collections import OrderedDict


def tesseract(image):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    data = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "eng", "tsv"],
        input=buf.getvalue(),
        capture_output=True,
        check=True,
        timeout=90,
    ).stdout.decode()
    for row in csv.DictReader(
        data.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE
    ):
        if row["level"] == "5" and row["text"].strip():
            x, y, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
            yield "text", (x, y, x + w, y + h), row["text"], float(row["conf"]) / 100


def paddle_adapter(task, options, device):
    import numpy as np
    from paddleocr import FormulaRecognition, LayoutDetection, PaddleOCR, PPStructureV3

    common = {"device": device, "enable_mkldnn": False, "cpu_threads": 4}
    if task in ("formula", "layout"):
        key = task + ("_recognition" if task == "formula" else "_detection")
        cls = FormulaRecognition if task == "formula" else LayoutDetection
        model = cls(
            model_name=options[key + "_model_name"],
            model_dir=options[key + "_model_dir"],
            **common,
        )
    else:
        common.update(
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
        if task == "ocr":
            model = PaddleOCR(
                **common, **{k: v for k, v in options.items() if k.startswith("text_")}
            )
        else:
            model = PPStructureV3(use_chart_recognition=False, **common, **options)

    def predict(image):
        pixels = np.asarray(image)[:, :, ::-1].copy()
        res = next(iter(model.predict(pixels))).json["res"]
        if task == "formula":
            yield "equation", (0, 0, *image.size), res["rec_formula"], None
        elif task == "ocr":
            for box, text, score in zip(
                res["rec_boxes"], res["rec_texts"], res["rec_scores"], strict=True
            ):
                yield "text", box, text, score
        elif task == "layout":
            for b in res["boxes"]:
                if b["label"] in ("table", "formula", "display_formula", "chart"):
                    yield b["label"], b["coordinate"], "", b["score"]
        else:
            for b in res["parsing_res_list"]:
                if b["block_label"] == "table":
                    yield "table", b["block_bbox"], b["block_content"], None

    return predict


class Specialists:
    """A run fixes the models and device, so only task and pixels vary."""

    def __init__(self, adapters):
        self.adapters = adapters
        self.loaded = {}
        self.cache = OrderedDict()

    def run(self, task, image, record):
        name, factory = self.adapters[task]
        record["provider"] = name
        key = (task, image.size, hashlib.sha256(image.tobytes()).digest())
        record["cached"] = key in self.cache
        if key not in self.cache:
            if task not in self.loaded:
                start = time.monotonic()
                self.loaded[task] = factory()
                record["model_load_seconds"] = time.monotonic() - start
            result = list(self.loaded[task](image))
            if len(self.cache) >= 128:
                self.cache.popitem(last=False)
            self.cache[key] = result
        self.cache.move_to_end(key)
        return self.cache[key]


def build_specialists(options, device, ocr, structure):
    adapters = {}
    available = {
        key.removesuffix("_model_name")
        for key in options
        if key.endswith("_model_name")
    }
    requirements = {
        "formula": {"formula_recognition"},
        "layout": {"layout_detection"},
        "ocr": {"text_detection", "text_recognition"},
        "table": set(structure),
    }
    for task, required in requirements.items():
        if task == "ocr" and ocr == "tesseract":
            adapters[task] = ("tesseract", lambda: tesseract)
        elif required <= available:
            name = (
                "PP-StructureV3"
                if task == "table"
                else " + ".join(
                    options[key + "_model_name"] for key in sorted(required)
                )
            )
            adapters[task] = (name, lambda t=task: paddle_adapter(t, options, device))
    return Specialists(adapters)


def cell_jobs(table, values, curves):
    for i, row in enumerate(table.rows):
        for j, cell in enumerate(row.cells):
            if not cell:
                continue
            left_edge, t, r, b = cell
            # Empty selectable text plus glyph-sized paths can indicate outlined math.
            marks = [
                c
                for c in curves
                if left_edge <= c["x0"] < c["x1"] <= r
                and t <= c["top"] < c["bottom"] <= b
                and c["width"] < min(30, (r - left_edge) * 0.8)
                and c["height"] < 30
            ]
            context = {"row": i, "column": j, "cell_bbox": cell}
            if (values[i][j] or "").strip():
                if marks:
                    yield (
                        "inline_math",
                        cell,
                        "vector marks beside selectable text",
                        context,
                    )
                continue
            if len(marks) >= 2:
                # Exclude the ruling without trimming thin operators next
                # to glyphs. Keep the full cell for source inspection.
                inset = min(2, (r - left_edge) / 10, (b - t) / 10)
                yield (
                    "formula",
                    (left_edge + inset, t + inset, r - inset, b - inset),
                    "vector marks in empty cell",
                    context,
                )


def normalized_box(offset, size, rect):
    """Map crop pixels to the displayed page, independently on each axis."""
    x, y = offset
    width, height = size
    a, b, c, d = rect
    return [(x + a) / width, (y + b) / height, (x + c) / width, (y + d) / height]


def route_regions(page, blocks, tables, specialists, warnings):
    x, y, _, _ = page.bbox
    width, height = page.width, page.height
    jobs = []
    for table, values in tables:
        for task, box, why, cell in cell_jobs(table, values, page.curves):
            jobs.append((task, box, why, dict(cell, table_bbox=table.bbox)))

    def coords(b):
        left_edge, t, r, bt = b["bbox"]
        return x + left_edge * width, y + t * height, x + r * width, y + bt * height

    def overlaps(a, b):
        return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]

    native = [coords(b) for b in blocks if b["kind"] == "text"]
    if not native and not any(job[0] == "formula" for job in jobs):
        jobs.append(("ocr", page.bbox, "no native text", {}))
    else:
        for b in blocks:
            if b["kind"] == "figure":
                jobs.append(("ocr", coords(b), "embedded image", {}))
            elif b["kind"] == "text" and "\ufffd" in b["content"]:
                jobs.append(("ocr", coords(b), "damaged text", {}))
    if (len(page.curves) > 30 and not tables) or any(
        c["text"] in ("∑", "∫", "√") or "math" in str(c.get("fontname")).lower()
        for c in page.chars
    ):
        jobs.append(
            ("layout", page.bbox, "complex vectors or mathematical symbols", {})
        )

    events = []
    rendered = None
    seen = set()
    for task, box, why, context in jobs:
        left_edge, t, r, bt = box
        if (task, tuple(box)) in seen:
            continue
        seen.add((task, tuple(box)))
        record = dict(task=task, reason=why, region=box, **context)
        events.append(record)
        if task == "inline_math":
            record["status"] = "review"
            warnings.append(
                f"Possible missing inline content at decision {len(events) - 1}"
            )
            continue
        if task not in specialists.adapters:
            record["status"] = "unavailable"
            warnings.append(f"{task} unavailable, review source")
            continue
        if rendered is None:
            rendered = page.to_image(resolution=216).original.convert("RGB")
        sx, sy = rendered.width / width, rendered.height / height
        left, top = (
            max(0, math.floor((left_edge - x) * sx)),
            max(0, math.floor((t - y) * sy)),
        )
        end_x, end_y = (
            min(rendered.width, math.ceil((r - x) * sx)),
            min(rendered.height, math.ceil((bt - y) * sy)),
        )
        if end_x <= left or end_y <= top:
            record["status"] = "outside"
            warnings.append("empty crop")
            continue
        image = rendered.crop((left, top, end_x, end_y))
        start = time.monotonic()
        try:
            results = specialists.run(task, image, record)
        except (subprocess.SubprocessError, RuntimeError, ValueError, OSError) as error:
            record.update(
                status="failed",
                error=type(error).__name__,
                seconds=time.monotonic() - start,
            )
            warnings.append(f"{task} failed, review source")
            continue
        record.update(seconds=time.monotonic() - start, outputs=0)
        for kind, rect, value, score in results:
            a, b, c, d = rect
            if not (0 <= a < c <= image.width and 0 <= b < d <= image.height):
                warnings.append("invalid specialist box")
                continue
            region = (
                (left + a) / sx + x,
                (top + b) / sy + y,
                (left + c) / sx + x,
                (top + d) / sy + y,
            )
            if task == "layout":
                if kind != "table" or not any(
                    overlaps(region, table.bbox) for table, _ in tables
                ):
                    jobs.append(
                        (
                            "formula" if kind == "display_formula" else kind,
                            region,
                            "layout detection",
                            {"layout_score": score},
                        )
                    )
            elif not value or (
                kind == "text"
                and why == "embedded image"
                and any(overlaps(region, n) for n in native)
            ):
                continue
            else:
                blocks.append(
                    {
                        "kind": kind,
                        "bbox": normalized_box((left, top), rendered.size, rect),
                        "method": "specialist",
                        "provider": record["provider"],
                        "decision": len(events) - 1,
                        "content": value,
                        "confidence": score,
                        "review": True,
                    }
                )
            record["outputs"] += 1
        record["status"] = "candidate" if record["outputs"] else "no new result"
        if not record["outputs"]:
            warnings.append(f"{task} returned no new result")
    return events
