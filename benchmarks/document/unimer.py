"""Paired UniMER-Test layout and oracle-crop recognition benchmark."""

import argparse
import hashlib
import io
import itertools
import json
import os
import re
import time
import zipfile
from pathlib import Path

SHA = "9bf370b8cac868fee84835f40dec26c477430611253e3feb681356a8149a3a90"
SPLITS = ("spe", "sce", "hwe", "cpe")
ENGINES = ("pp-structure", "paddleocr-vl", "surya", "mineru", "docling")


def sample(archive, count):
    selected = []
    for split in SPLITS:
        paths = [
            p
            for p in archive.namelist()
            if p.startswith(f"UniMER-Test/{split}/") and p.endswith(".png")
        ]
        paths.sort(key=lambda p: hashlib.sha256(p.encode()).digest())
        if count < 0 or count > len(paths):
            raise ValueError("Invalid split sample size")
        selected.append(paths[: count or None])
    return [p for batch in itertools.zip_longest(*selected) for p in batch if p]


IOU = 0.5
MATH = {"equation", "display_formula", "inline_formula", "formula"}
PROMPTS = (
    "The first result follows from the definitions in the previous section.",
    "We can express the same relationship in the following form.",
    "The next step uses the initial conditions of the problem.",
    "Substitution gives the final expression shown below.",
)


def sheets(paths):
    for start in range(0, len(paths), 4):
        batch = paths[start : start + 4]
        digest = hashlib.sha256("\n".join(batch).encode()).hexdigest()
        yield f"sheet-v1-{digest}.json", batch


def sheet(archive, batch):
    from PIL import Image, ImageDraw, ImageFont

    page = Image.new("RGB", (832, 240 * len(batch)), "white")
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(size=20)
    targets = []
    for i, path in enumerate(batch):
        draw.text((32, 240 * i + 12), PROMPTS[i], font=font, fill="black")
        im = Image.open(io.BytesIO(archive.read(path))).convert("RGB")
        im.thumbnail((768, 176))
        x = (832 - im.width) // 2
        y = 240 * i + 137 - im.height // 2
        page.paste(im, (x, y))
        targets.append([x, y, x + im.width, y + im.height])
    return page, targets


def layout_score(rows):
    from score import iou

    tp = fp = fn = 0
    for row in rows:
        targets = row["targets"]
        boxes = [box for label, box in row["boxes"] if label.lower() in MATH]
        candidates = sorted(
            (
                (iou(t, b), i, j)
                for i, t in enumerate(targets)
                for j, b in enumerate(boxes)
            ),
            reverse=True,
        )
        matched, used = set(), set()
        for overlap, i, j in candidates:
            if overlap >= IOU and i not in matched and j not in used:
                matched.add(i)
                used.add(j)
        tp += len(matched)
        fp += len(boxes) - len(used)
        fn += len(targets) - len(matched)
    return {
        "pages": len(rows),
        "matched": tp,
        "false_positives": fp,
        "missed": fn,
        "precision": round(tp / (tp + fp), 6) if tp + fp else None,
        "recall": round(tp / (tp + fn), 6),
    }


def surya():
    os.environ.update(
        LLAMA_CPP_BINARY="/cache/llama-b13721/llama-server",
        SURYA_GGUF_LOCAL_MODEL_PATH="/cache/surya-2.5.gguf",
        SURYA_GGUF_LOCAL_MMPROJ_PATH="/cache/surya-2.5-mmproj.gguf",
        SURYA_INFERENCE_PARALLEL="1",
        LLAMA_CPP_EXTRA_ARGS="--threads 1 --threads-batch 1 --poll 0",
    )
    from surya.inference import SuryaInferenceManager
    from surya.inference.schema import PROMPT_TYPE_BLOCK, BatchInputItem
    from surya.layout import LayoutPredictor

    manager = SuryaInferenceManager()
    layout = LayoutPredictor(manager)

    def detect(image):
        page = layout([image])[0]
        if page.error:
            raise RuntimeError("Surya layout failed")
        return [(b.label, b.bbox) for b in page.bboxes]

    def predict(image):
        labels = [label for label, _ in detect(image)]
        out = manager.generate(
            [
                BatchInputItem(
                    image=image, prompt_type=PROMPT_TYPE_BLOCK, max_tokens=1024
                )
            ]
        )[0]
        if out.error:
            raise RuntimeError("Surya recognition failed")
        return labels, out.raw

    return predict, detect


def paddle(engine):
    import numpy as np
    from paddleocr import DocVLM, FormulaRecognition, LayoutDetection

    vl = engine == "paddleocr-vl"
    opts = {"device": "cpu", "cpu_threads": 1, "enable_mkldnn": False}
    layout = LayoutDetection(
        model_name="PP-DocLayoutV4" if vl else "PP-DocLayout_plus-L", **opts
    )
    if vl:
        rec = DocVLM(
            model_name="PaddleOCR-VL-1.8-0.9B",
            model_dir="/cache/.paddlex/official_models/PaddleOCR-VL-1.8",
            **opts,
        )
    else:
        rec = FormulaRecognition(model_name="PP-FormulaNet_plus-L", **opts)

    def detect(image):
        img = np.asarray(image)[:, :, ::-1].copy()
        return [
            (b["label"], list(map(float, b["coordinate"])))
            for b in layout.predict(img)[0]["boxes"]
        ]

    def predict(image):
        labels = [label for label, _ in detect(image)]
        img = np.asarray(image)[:, :, ::-1].copy()
        if vl:
            result = rec.predict(
                [{"image": img, "query": "Formula Recognition:"}],
                use_cache=True,
                max_new_tokens=1024,
                skip_special_tokens=True,
            )[0]["result"]
        else:
            result = rec.predict(img)[0]["rec_formula"]
        return labels, result

    return predict, detect


def run(archive, paths, engine, folder):
    from PIL import Image

    output = folder / engine
    output.mkdir(parents=True, exist_ok=True)
    adapter = {"surya": surya, "mineru": mineru_adapter, "docling": docling_adapter}
    predict, detect = adapter[engine]() if engine in adapter else paddle(engine)
    for name, batch in sheets(paths):
        target = output / name
        if not target.exists():
            image, targets = sheet(archive, batch)
            print(engine, name, flush=True)
            start = time.monotonic()
            boxes = detect(image)
            save(
                target,
                {
                    "engine": engine,
                    "paths": batch,
                    "targets": targets,
                    "boxes": boxes,
                    "dataset": SHA,
                    **resources(start),
                },
            )
        for path in batch:
            target = output / (path.replace("/", "-") + ".json")
            if target.exists():
                continue
            image = Image.open(io.BytesIO(archive.read(path))).convert("RGB")
            print(engine, path, image.size, flush=True)
            start = time.monotonic()
            labels, raw = predict(image)
            if not isinstance(raw, str):
                raise TypeError(type(raw))
            save(
                target,
                {
                    "engine": engine,
                    "path": path,
                    "labels": labels,
                    "raw": raw,
                    "dataset": SHA,
                    **resources(start),
                },
            )


def resources(start):
    elapsed = time.monotonic() - start
    rss = 0
    for status in Path("/proc").glob("[0-9]*/status"):
        try:
            match = re.search(r"VmRSS:\s+(\d+)", status.read_text())
        except FileNotFoundError:
            continue
        if match:
            rss += int(match[1])
    return {"seconds": elapsed, "rss_kib": rss}


def mineru_adapter():
    from mineru.model.layout.pp_doclayout_v4_onnx import PPDocLayoutV4LayoutModelONNX
    from mineru.model.vlm.client import get_vlm_predictor

    layout = PPDocLayoutV4LayoutModelONNX(
        str(
            next(
                Path.home().glob(
                    ".mineru/models/*/Layout/PP-DocLayoutV4/inference.onnx"
                )
            )
        ),
        intra_op_num_threads=1,
    )
    rec, _ = get_vlm_predictor()

    def detect(image):
        return [
            (b["label"], list(map(float, b["bbox"]))) for b in layout.predict(image)
        ]

    def predict(image):
        block = {"type": "equation", "bbox": [0.0, 0.0, 1.0, 1.0]}
        page = rec.batch_extract_with_layout([image], [[block]])[0]
        return [label for label, _ in detect(image)], page[0]["content"] if page else ""

    return predict, detect


def docling_adapter():
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.models.stages.code_formula.code_formula_vlm_model import (
        CodeFormulaVlmModel,
        VlmEngineInput,
    )
    from docling.models.stages.layout.layout_object_detection_model import (
        LayoutObjectDetectionModel,
        ObjectDetectionEngineInput,
    )

    options = PdfPipelineOptions(do_formula_enrichment=True)
    options.accelerator_options.num_threads = 1
    layout = LayoutObjectDetectionModel(
        None, options.accelerator_options, options.layout_options
    )
    rec = CodeFormulaVlmModel(
        True, False, None, options.code_formula_options, options.accelerator_options
    )

    def detect(image):
        result = layout.engine.predict_batch([ObjectDetectionEngineInput(image=image)])[
            0
        ]
        return [
            (layout._label_map[i].value, list(map(float, box)))
            for i, box in zip(result.label_ids, result.bboxes, strict=True)
        ]

    def predict(image):
        req = VlmEngineInput(
            image=image,
            prompt=rec._get_prompt("formula"),
            temperature=0.0,
            max_new_tokens=1024,
        )
        result = rec.engine.predict_batch([req])[0]
        return [label for label, _ in detect(image)], rec._post_process([result.text])[
            0
        ]

    return predict, detect


def save(target, row):
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(row))
    temp.replace(target)


def normalize(text):
    """UniMER whitespace policy. Preserve spaces separating letters and escaped spaces."""
    text = re.sub(
        r"\\(?:operatorname|mathrm|text|mathbf)\s?\*? \{.*?\}",
        lambda m: m[0].replace(" ", ""),
        text.strip(),
    )
    # Whitespace next to punctuation or digits is usually tokenization.
    symbol = r"[\W_^\d]"
    letter = r"[a-zA-Z]"
    while True:
        previous = text
        for left, right in [(symbol, symbol), (symbol, letter), (letter, symbol)]:
            text = re.sub(rf"(?!\\ )({left})\s+?({right})", r"\1\2", text)
        if previous == text:
            return text


def unwrap(raw):
    """Remove only outer response markup, preserving extra content."""
    text = raw.strip()
    for tag in ("div", "p", "math"):
        match = re.fullmatch(rf"<{tag}(?:\s[^>]*)?>(.*)</{tag}>", text, flags=re.S)
        if match:
            text = match[1].strip()
    for start, end in [(r"\[", r"\]"), (r"\(", r"\)"), ("$$", "$$"), ("$", "$")]:
        if text.startswith(start) and text.endswith(end):
            return text[len(start) : -len(end)].strip()
    return text


def measure(row, reference):
    from score import edits

    expected = normalize(reference)
    if not expected:
        raise ValueError("Empty UniMER reference")
    actual = normalize(unwrap(row["raw"]))
    detected = bool(MATH & {label.lower() for label in row["labels"]})
    return (
        detected,
        actual == expected,
        edits(expected, actual) / max(len(expected), len(actual)),
    )


def summarize(values):
    n = len(values)
    return {
        "crops": n,
        "equation_labels": sum(d for d, _, _ in values),
        "latex_exact": sum(e for _, e, _ in values),
        "latex_exact_despite_missed_label": sum(e and not d for d, e, _ in values),
        "latex_mean_normalized_edit_distance": round(
            sum(v for _, _, v in values) / n, 6
        ),
    }


def score(archive, paths, folder, *, pilot=False, symbolic=False):
    if symbolic:
        from equivalence import check

    refs = {
        split: archive.read(f"UniMER-Test/{split}.txt").decode().splitlines()
        for split in SPLITS
    }
    report = {
        "dataset_sha256": SHA,
        "sample_sha256": hashlib.sha256("\n".join(paths).encode()).hexdigest(),
        "layout_iou": IOU,
        "engines": {},
    }
    geometry = {}
    for engine in ENGINES[:3] if pilot else ENGINES:
        groups = {s: [] for s in SPLITS}
        costs = []
        checks = {s: [] for s in SPLITS}
        for path in paths:
            _, split, filename = path.split("/")
            ref = refs[split][int(Path(filename).stem)]
            row = json.loads(
                (folder / engine / (path.replace("/", "-") + ".json")).read_text()
            )
            if (row["path"], row["engine"], row["dataset"]) != (path, engine, SHA):
                raise ValueError(f"Wrong result for {engine} {path}")
            value = measure(row, ref)
            groups[split].append(value)
            if symbolic:
                checks[split].append(value[1] or check(ref, unwrap(row["raw"])))
            if "seconds" in row:
                costs.append(row)
        report["engines"][engine] = {s: summarize(items) for s, items in groups.items()}
        report["engines"][engine]["all"] = summarize(sum(groups.values(), []))
        rows = []
        for name, batch in sheets(paths):
            row = json.loads((folder / engine / name).read_text())
            if (row["engine"], row["paths"], row["dataset"]) != (
                engine,
                batch,
                SHA,
            ) or len(row["targets"]) != len(batch):
                raise ValueError(f"Wrong sheet for {engine} {name}")
            if geometry.setdefault(name, row["targets"]) != row["targets"]:
                raise ValueError(f"Different page geometry for {name}")
            rows.append(row)
        result = report["engines"][engine]
        result["mixed_layout"] = layout_score(rows)
        if symbolic:
            checks["all"] = sum(checks.values(), [])
            for split, outcomes in checks.items():
                result[split]["exact_or_verified"] = outcomes.count(True)
                result[split]["inconclusive"] = outcomes.count(None)
        timed_sheets = [r for r in rows if "seconds" in r]
        if costs and timed_sheets:
            result["resources"] = {
                "timed_crops": len(costs),
                "timed_sheets": len(timed_sheets),
                "sheet_seconds": round(sum(r["seconds"] for r in timed_sheets), 3),
                "crop_seconds": round(sum(r["seconds"] for r in costs), 3),
                "max_sampled_rss_kib": max(r["rss_kib"] for r in timed_sheets + costs),
            }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--engine", choices=ENGINES)
    parser.add_argument(
        "--count", type=int, default=5, help="crops per split, or 0 for every crop"
    )
    parser.add_argument(
        "--pilot", action="store_true", help="score the original three profiles"
    )
    parser.add_argument("--symbolic", action="store_true")
    args = parser.parse_args()
    with args.archive.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != SHA:
            raise ValueError("Unexpected UniMER-Test archive")
    with zipfile.ZipFile(args.archive) as archive:
        paths = sample(archive, args.count)
        if args.engine:
            run(archive, paths, args.engine, args.folder)
        else:
            print(
                json.dumps(
                    score(
                        archive,
                        paths,
                        args.folder,
                        pilot=args.pilot,
                        symbolic=args.symbolic,
                    ),
                    indent=2,
                )
            )


if __name__ == "__main__":
    main()
