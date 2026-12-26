"""Region routing. Adapters return (kind, crop-relative box, value, score)."""

import csv
import hashlib
import io
import math
import re
import subprocess
import time
from collections import OrderedDict
from xml.etree import ElementTree


def tesseract(image, *, segmentation=()):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    data = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "eng", *segmentation, "tsv"],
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


def ruling_bands(image):
    """Find contiguous bands of nearly full-width dark pixels."""
    width, height = image.size
    pixels = image.tobytes()
    bands = []
    for y in range(height):
        row = pixels[y * width : (y + 1) * width]
        if row.count(0) < width * 0.85:
            continue
        if bands and bands[-1][1] == y:
            bands[-1][1] += 1
        else:
            bands.append([y, y + 1])
    return bands


def ruled_image_table(image):
    """Recover fully ruled, axis-aligned raster grids without Paddle weights."""
    from bisect import bisect_right

    from PIL import Image

    binary = image.convert("L").point(lambda p: 255 if p >= 100 else 0)
    rows = ruling_bands(binary)
    if len(rows) < 3:
        return
    columns = ruling_bands(binary.transpose(Image.Transpose.TRANSPOSE))
    if len(columns) < 3:
        return
    # Reject dense hatching and solid shapes. Do not infer merged cells.
    for bands in (rows, columns):
        if any(end - start > 12 for start, end in bands) or any(
            b[0] - a[1] < 12 for a, b in zip(bands, bands[1:], strict=False)
        ):
            return
    # Remove rules and separate cells so adjacent words do not fuse in OCR.
    gap = 24
    xs = [start + i * gap for i, (start, _) in enumerate(columns)]
    ys = [start + i * gap for i, (start, _) in enumerate(rows)]
    sheet = Image.new(
        "L", (image.width + gap * len(columns), image.height + gap * len(rows)), 255
    )
    grid = [[[] for _ in columns[1:]] for _ in rows[1:]]
    for i, row in enumerate(grid):
        for j in range(len(row)):
            cell = binary.crop(
                (columns[j][1], rows[i][1], columns[j + 1][0], rows[i + 1][0])
            )
            sheet.paste(cell, (xs[j] + gap // 2, ys[i] + gap // 2))
    for _, (left, top, right, bottom), word, _ in tesseract(
        sheet, segmentation=("--psm", "6")
    ):
        i = bisect_right(ys, (top + bottom) / 2) - 1
        j = bisect_right(xs, (left + right) / 2) - 1
        if 0 <= i < len(grid) and 0 <= j < len(grid[i]):
            grid[i][j].append(word)
    if any(words for row in grid for words in row):
        box = (columns[0][0], rows[0][0], columns[-1][1], rows[-1][1])
        yield "table", box, [[" ".join(words) for words in row] for row in grid], None


def layout_task(label):
    """Route formula classes from both DocLayout label sets, excluding equation numbers."""
    if label in ("formula", "display_formula", "inline_formula"):
        return "formula"
    if label in ("table", "chart"):
        return label
    return None


def paddle_adapter(task, options, device):
    import numpy as np
    from paddleocr import FormulaRecognition, LayoutDetection, PaddleOCR, PPStructureV3

    common = {"device": device, "enable_mkldnn": False, "cpu_threads": 4}
    if task == "financial":
        from paddleocr import TextRecognition

        model = TextRecognition(
            model_name=options["text_recognition_model_name"],
            model_dir=options["text_recognition_model_dir"],
            **common,
        )
    elif task in ("formula", "layout"):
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
        if task == "financial":
            yield "equation", (0, 0, *image.size), res["rec_text"], res["rec_score"]
        elif task == "formula":
            yield "equation", (0, 0, *image.size), res["rec_formula"], None
        elif task == "ocr":
            for box, text, score in zip(
                res["rec_boxes"], res["rec_texts"], res["rec_scores"], strict=True
            ):
                yield "text", box, text, score
        elif task == "layout":
            for b in res["boxes"]:
                if layout_task(b["label"]):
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
    options = options.copy()
    medium = options.pop("medium_formula_model_dir", None)
    small = options.pop("small_formula_model_dir", None)
    if small:
        fast = dict(
            options,
            formula_recognition_model_dir=small,
            formula_recognition_model_name="PP-FormulaNet_plus-S",
        )
        adapters["formula"] = (
            "PP-FormulaNet_plus-S",
            lambda: paddle_adapter("formula", fast, device),
        )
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
            key = "verify_formula" if small and task == "formula" else task
            adapters[key] = (name, lambda t=task: paddle_adapter(t, options, device))
    if ocr == "tesseract":
        adapters["digits"] = ("tesseract", lambda: digit_words)
        if requirements["ocr"] <= available:
            adapters["table_check"] = (
                " + ".join(
                    options[k + "_model_name"] for k in sorted(requirements["ocr"])
                ),
                lambda: paddle_adapter("ocr", options, device),
            )
    if ocr == "tesseract" and "table" not in adapters:
        adapters["grid"] = ("tesseract", lambda: ruled_image_table)
    if medium:
        verifier = dict(
            options,
            formula_recognition_model_dir=medium,
            formula_recognition_model_name="PP-FormulaNet_plus-M",
        )
        adapters["verify_formula"] = (
            "PP-FormulaNet_plus-M",
            lambda: paddle_adapter("formula", verifier, device),
        )
        adapters["financial"] = (
            options["text_recognition_model_name"],
            lambda: paddle_adapter("financial", options, device),
        )
    return Specialists(adapters)


def financial_jobs(page):
    """Single-line selectable currency products only. Preserve signs and separators."""
    pattern = r"(?<![\w.,])[-−]?[\$€£¥][ \t]*[-−]?\d+(?:[.,]\d+)*[ \t]*[×*][ \t]*[-−]?\d+(?:[.,]\d+)?[ \t]*%"
    for hit in page.search(pattern):
        box = tuple(hit[k] for k in ("x0", "top", "x1", "bottom"))
        yield (
            "financial",
            box,
            "native currency product",
            {"native_expression": hit["text"]},
        )


def complex_math(latex):
    compact = "".join(latex.split())
    return (
        len(compact) >= 48
        or compact.count("=") >= 2
        or bool(re.search(r"\\(?:frac|sqrt|sum|int|begin)\b", compact))
    )


def simple_formula(compact):
    """Limit the layout exemption to short, unscripted scalar expressions."""
    atom = r"(?:[A-Za-z]|[0-9]+(?:\.[0-9]+)?|\\(?:alpha|beta|gamma|delta|theta|lambda|mu|pi|rho|sigma|phi|omega))"
    return len(compact) <= 16 and bool(
        re.fullmatch(rf"(?:[A-Za-z]=)?[+-]?{atom}(?:/{atom})?", compact)
    )


def verification_reason(latex, layout_score):
    """Flag uncertain readings for comparison, never rewrite the symbols."""
    compact = "".join(latex.split())
    if not compact or (len(compact) - len(compact.rstrip("\\"))) % 2:
        return "empty or truncated"
    if (
        any(compact.count(a) != compact.count(b) for a, b in ("{}", "()", "[]"))
        or re.search(r"[_^]\{?\(\)", compact)
        or re.search(r"\{\}|[=+^_-]$|\^[a-zA-Z]\(|==\\frac", compact)
    ):
        return "suspect syntax"
    # A lost command backslash can leave balanced but unreadable math.
    if re.search(r"(?<![\\a-zA-Z])frac\s*\{", latex):
        return "missing fraction command"
    # A direction subscript can be valid. Compare readings only when it
    # indexes a function call, where narrow digits can look like bars.
    if re.search(r"[_^]\s*\{?\s*\\\s+[a-zA-Z]", latex) or re.search(
        r"[_^]\{\\parallel\}(?:\\left)?\(", compact
    ):
        return "ambiguous script"
    if layout_score is not None and layout_score < 0.8:
        if layout_score < 0.5 or not simple_formula(compact):
            return "low layout confidence"
    return None


def needs_verification(latex, layout_score):
    return verification_reason(latex, layout_score) is not None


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


def inline_boxes(lines, curves, cell):
    """Find outlined glyphs bounded by selectable text on the same line."""
    x, y, r, b = cell
    for line in lines:
        t, end = line["top"], line["bottom"]
        if not y <= t < end <= b or not 6 <= end - t <= 20:
            continue
        chars = sorted(
            (
                c
                for c in line.get("chars", [])
                if c["text"].strip() and x <= c["x0"] < c["x1"] <= r
            ),
            key=lambda c: c["x0"],
        )
        for prior, following in zip(chars, chars[1:], strict=False):
            a, right = prior["x1"], following["x0"]
            if not 10 <= right - a <= 90:
                continue
            marks = [
                m
                for m in curves
                if a < m["x0"] < m["x1"] < right
                and y <= m["top"] < m["bottom"] <= b
                and m["top"] < end
                and m["bottom"] > t
                and m["height"] < 24
            ]
            if len(marks) < 2 or not any(m["height"] >= 3 for m in marks):
                continue
            left = min(m["x0"] for m in marks)
            last = max(m["x1"] for m in marks)
            if left - a > 8 or right - last > 8:
                continue
            # Include limits above and below tall operators, even when
            # they fall outside the neighboring text's line box.
            top, bottom = t, end
            for glyph in marks:
                if glyph["height"] <= end - t:
                    continue
                for m in curves:
                    if (
                        glyph["x0"] < m["x1"]
                        and glyph["x1"] > m["x0"]
                        and glyph["top"] - 8
                        <= m["top"]
                        < m["bottom"]
                        <= glyph["bottom"] + 8
                    ):
                        top = min(top, m["top"])
                        bottom = max(bottom, m["bottom"])
            yield (
                max(a + 0.5, left - 2),
                max(y, top - 2),
                min(right - 0.5, last + 2),
                min(b, bottom + 2),
            )


def refine_inline(value, marks):
    """Check ambiguous OCR against the relative size and spacing of outlines."""
    glyphs = sorted(marks, key=lambda g: g["x0"])
    if len(glyphs) == 2 and re.fullmatch(r"(?:X,|[A-Z]_\{X\})", value):
        first, last = glyphs
        subscript = "_" in value
        cross = last if subscript else first
        # An italic lowercase x is nearly square with curved terminals.
        if not (
            0.95 < cross["width"] / cross["height"] < 1.15 and len(cross["pts"]) >= 20
        ):
            return value
        if subscript:
            if (
                0.45 < last["height"] / first["height"] < 0.63
                and last["top"] > first["top"]
            ):
                return value[:-2] + "x}"
        elif (
            0.42 < last["height"] / first["height"] < 0.65
            and last["bottom"] > first["bottom"]
        ):
            return "x" + value[1:]
    if len(glyphs) == 3 and re.fullmatch(r"l\s+n\s+[a-z]", value):
        first, middle, last = glyphs
        gap = middle["x0"] - first["x1"]
        if (
            0 <= gap < 0.2 * middle["height"]
            and last["x0"] - middle["x1"] > 0.4 * middle["height"]
            and first["height"] > 1.25 * middle["height"]
            and max(g["bottom"] for g in glyphs) - min(g["bottom"] for g in glyphs)
            < 0.15 * middle["height"]
        ):
            return r"\ln " + value[-1]
    return value


def normalized_box(offset, size, rect):
    """Map crop pixels to the displayed page, independently on each axis."""
    x, y = offset
    width, height = size
    a, b, c, d = rect
    return [(x + a) / width, (y + b) / height, (x + c) / width, (y + d) / height]


def matching_table(blocks, bbox, value):
    """Only consolidate plain grids with matching geometry and cell occupancy."""
    if isinstance(value, str):
        if "<!" in value:
            return None
        try:
            root = ElementTree.fromstring(value)
        except ElementTree.ParseError:
            return None
        if sum(node.tag == "table" for node in root.iter()) != 1:
            return None
        value = []
        for row in root.iter("tr"):
            if any(
                cell.tag not in ("td", "th")
                or len(cell)
                or cell.get("rowspan", "1") != "1"
                or cell.get("colspan", "1") != "1"
                for cell in row
            ):
                return None
            value.append([cell.text or "" for cell in row])
    if not isinstance(value, list) or len(value) < 2 or len(value[0]) < 2:
        return None

    def occupancy(grid):
        return [[bool(v.strip()) for v in row] for row in grid]

    for b in blocks:
        if b["kind"] != "table" or b.get("method") != "native":
            continue
        grid = b["content"]
        if len(grid) != len(value) or any(
            len(row) != len(value[0])
            or any(not isinstance(v, str) or "�" in v for v in row)
            for row in grid + value
        ):
            continue
        a, t, r, d = b["bbox"]
        x, y, u, v = bbox
        intersection = max(0, min(r, u) - max(a, x)) * max(0, min(d, v) - max(t, y))
        union = (r - a) * (d - t) + (u - x) * (v - y) - intersection
        if intersection < 0.9 * union or occupancy(grid) != occupancy(value):
            continue
        differences = [
            [i, j]
            for i, row in enumerate(grid)
            for j, cell in enumerate(row)
            if cell.strip() != value[i][j].strip()
        ]
        if len(differences) <= sum(map(sum, occupancy(grid))) * 0.2:
            return {"native_bbox": b["bbox"], "differences": differences}
    return None


def complete_text_grid(page, table, values, region):
    """Allow only an aligned, fully populated grid of plain selectable words."""
    if len(values) < 2 or len(values[0]) < 2 or len(table.rows) != len(values):
        return False
    if any(abs(a - b) > 3 for a, b in zip(table.bbox, region, strict=True)):
        return False
    if any(
        len(row) != len(values[0])
        or any(
            not isinstance(v, str)
            or not re.fullmatch(
                r"[A-Za-z](?:[A-Za-z .’']|(?<=[a-z]{2})-(?=[a-z]{2}))*",
                v.strip(),
            )
            for v in row
        )
        for row in values
    ):
        return False
    left, top, right, bottom = table.bbox

    def touches(mark, box):
        x, y, r, b = box
        return (
            mark["x0"] < r and mark["x1"] > x and mark["top"] < b and mark["bottom"] > y
        )

    if any(touches(img, region) or touches(img, table.bbox) for img in page.images):
        return False
    marks = page.curves + page.lines + page.rects
    xs = [left]
    if any(cell is None for cell in table.rows[0].cells):
        return False
    xs.extend(cell[2] for cell in table.rows[0].cells)
    if xs[-1] != right:
        return False
    for row in table.rows:
        if len(row.cells) != len(values[0]) or any(cell is None for cell in row.cells):
            return False
        end = row.cells[0][3]
        for j, cell in enumerate(row.cells):
            if cell != (xs[j], top, xs[j + 1], end):
                return False
            # Ignore thin boundary rules and solid rectangular cell backgrounds.
            x, y, r, b = cell
            interior = x + 1, y + 1, r - 1, b - 1
            if (
                r - x <= 2
                or b - y <= 2
                or any(
                    touches(m, interior)
                    and not (
                        m.get("object_type") == "rect"
                        and m["x0"] <= x + 1
                        and m["x1"] >= r - 1
                        and m["top"] <= y + 1
                        and m["bottom"] >= b - 1
                    )
                    for m in marks
                )
            ):
                return False
        top = end
    return top == bottom


def visible_grid_text(page, table, image):
    """Require local contrast at every selectable glyph before skipping OCR."""
    x, y = page.bbox[:2]
    sx, sy = image.width / page.width, image.height / page.height
    left, top, right, bottom = table.bbox
    found = False
    for char in page.chars:
        if not char["text"].strip():
            continue
        a, t, r, b = char["x0"], char["top"], char["x1"], char["bottom"]
        if not (left <= (a + r) / 2 < right and top <= (t + b) / 2 < bottom):
            continue
        # Exclude adjacent letters, grid lines and out-of-page padding.
        rect = (
            max(0, math.ceil((a - x) * sx)),
            max(0, math.ceil((t - y) * sy)),
            min(image.width, math.floor((r - x) * sx)),
            min(image.height, math.floor((b - y) * sy)),
        )
        if rect[2] <= rect[0] or rect[3] <= rect[1]:
            return False
        low, high = image.crop(rect).convert("L").getextrema()
        if high - low < 40:
            return False
        found = True
    return found


def digit_words(image):
    # Keep punctuation and signs visible to OCR. A digit whitelist could hide them.
    yield from tesseract(image, segmentation=("--psm", "6"))


# Doubled 216 dpi crops with a white border between successive words.
TILE_WIDTH, TILE_HEIGHT = 420, 180


def digit_sheet(image, page, cells):
    """Pack a regular grid of outlined glyphs into one bounded OCR request."""
    from PIL import Image

    rows = max(c["row"] for c in cells)
    cols = max(c["column"] for c in cells) + 1
    sheet = Image.new("L", (TILE_WIDTH * cols, TILE_HEIGHT * rows), 255)
    sx, sy = image.width / page.width, image.height / page.height
    curves = sorted(page.curves, key=lambda c: c["x0"])
    for cell in cells:
        x, y, r, b = cell["cell_bbox"]
        if (r - x) * sx <= 12 or (b - y) * sy <= 12:
            return None
        if any(
            m["x0"] < r - 1
            and m["x1"] > x + 1
            and m["top"] < b - 1
            and m["bottom"] > y + 1
            and not (
                m.get("object_type") == "rect"
                and m["x0"] <= x + 1
                and m["x1"] >= r - 1
                and m["top"] <= y + 1
                and m["bottom"] >= b - 1
            )
            for m in page.images + page.lines + page.rects
        ):
            return None
        tile = image.crop(
            (
                round((x - page.bbox[0]) * sx) + 6,
                round((y - page.bbox[1]) * sy) + 6,
                round((r - page.bbox[0]) * sx) - 6,
                round((b - page.bbox[1]) * sy) - 6,
            )
        ).convert("L")
        mask = tile.point(lambda p: 255 if p < 175 else 0)
        bounds = mask.getbbox()
        if not bounds:
            return None
        ink = mask.crop(bounds)
        if ink.width > 150 or not 8 <= ink.height <= 40:
            return None
        # Group contours by horizontal overlap before rasterization. Thin
        # strokes can break into several disconnected pixels at OCR resolution.
        spans = []
        for mark in curves:
            if not (
                x < mark["x0"] <= mark["x1"] < r
                and y < mark["top"] <= mark["bottom"] < b
            ):
                continue
            if spans and mark["x0"] < spans[-1][0]:
                end, height = spans.pop()
                spans.append((max(end, mark["x1"]), max(height, mark["height"])))
            else:
                spans.append((mark["x1"], mark["height"]))
        if not spans or any(h * sy < 0.75 * ink.height for _, h in spans):
            return None
        cell["glyph_count"] = len(spans)
        sheet.paste(
            tile.crop(bounds).resize((2 * ink.width, 2 * ink.height)),
            (60 + TILE_WIDTH * cell["column"], 50 + TILE_HEIGHT * (cell["row"] - 1)),
        )
    return sheet


def fill_digits(values, cells, words):
    """Commit a batch only if every target has one confident unsigned integer."""
    targets = {(c["row"], c["column"]): c for c in cells}
    grid = [row.copy() for row in values]
    for _, (x, y, r, b), text, confidence in words:
        key = (y // TILE_HEIGHT + 1, x // TILE_WIDTH)
        cell = targets.pop(key, None)
        if (
            not cell
            or (b - 1) // TILE_HEIGHT != y // TILE_HEIGHT
            or (r - 1) // TILE_WIDTH != x // TILE_WIDTH
            or not re.fullmatch("[0-9]+", text)
            or len(text) != cell["glyph_count"]
            or not confidence >= 0.85
        ):
            return None
        i, j = key
        grid[i][j] = text
        cell.update(confidence=confidence, text=text)
    return None if targets else grid


def recover_digits(page, block, table_box, cells, specialists, events, image, warnings):
    start = time.monotonic()
    record = {
        "task": "digits",
        "region": table_box,
        "reason": "outlined grid body",
        "cells": cells,
    }
    try:
        sheet = digit_sheet(image(), page, cells)
        if sheet is None:
            return False
        words = specialists.run("digits", sheet, record)
        grid = fill_digits(block["content"], cells, words)
    except (subprocess.SubprocessError, RuntimeError, ValueError, OSError) as error:
        record.update(error=type(error).__name__, status="failed")
        warnings.append("digit OCR failed, review source")
        grid = None
    record.update(seconds=time.monotonic() - start, outputs=int(grid is not None))
    events.append(record)
    if grid is None:
        record.setdefault("status", "review")
        return False
    record.update(status="candidate", native_grid=block["content"])
    block.update(
        method="specialist",
        content=grid,
        review=True,
        provider=record["provider"],
        decision=len(events) - 1,
    )
    return True


def matching_inline(gap, region):
    """Prefer bounded outlines when a detection fits mostly inside the gap."""
    width = min(gap[2], region[2]) - max(gap[0], region[0])
    height = min(gap[3], region[3]) - max(gap[1], region[1])
    if width <= 0 or height <= 0:
        return False
    overlap = width * height
    return overlap >= 0.9 * (region[2] - region[0]) * (
        region[3] - region[1]
    ) and overlap >= 0.4 * (gap[2] - gap[0]) * (gap[3] - gap[1])


def route_regions(
    page, blocks, tables, specialists, warnings, rendered=None, lines=(), geometry=None
):
    x, y, _, _ = page.bbox
    width, height = page.width, page.height

    def render():
        nonlocal rendered
        if rendered is None:
            rendered = page.to_image(resolution=216).original.convert("RGB")
        return rendered

    events = []
    jobs = []
    for table, values in tables:
        tasks = list(cell_jobs(table, values, page.curves))
        if (
            "digits" in specialists.adapters
            and len(values) >= 3
            and len(values[0]) >= 2
            and all(isinstance(v, str) and v.strip() for v in values[0])
            and all(
                len(row) == len(values[0]) and all(v == "" for v in row)
                for row in values[1:]
            )
            and len(tasks) == (len(values) - 1) * len(values[0]) <= 100
            and all(task == "formula" and cell["row"] > 0 for task, _, _, cell in tasks)
        ):
            block = next(
                (b for b in blocks if b["kind"] == "table" and b["content"] is values),
                None,
            )
            if block and recover_digits(
                page,
                block,
                table.bbox,
                [cell.copy() for _, _, _, cell in tasks],
                specialists,
                events,
                render,
                warnings,
            ):
                continue
        for task, box, why, cell in tasks:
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
    if "grid" in specialists.adapters:
        for block in blocks:
            if block["kind"] == "figure":
                jobs.append(("grid", coords(block), "embedded raster grid probe", {}))
    # Run layout once in page context, even when native text surrounds a scan.
    # Ignore tiny logos. Include bars and ruled paths as well as Bezier curves.
    embedded = any(
        b["kind"] == "figure" and (r - left) * (bottom - top) >= 0.02
        for b in blocks
        for left, top, r, bottom in [b["bbox"]]
    )
    vectors = (
        len(page.curves) > 30
        or len(getattr(page, "rects", [])) >= 2
        or len(getattr(page, "lines", [])) >= 4
    )
    math_text = any(
        c["text"] in ("∑", "∫", "√") or "math" in str(c.get("fontname")).lower()
        for c in page.chars
    )
    if (
        math_text
        or (vectors and not tables)
        or ("layout" in specialists.adapters and (embedded or not native or vectors))
    ):
        reason = "embedded image" if embedded else "page layout"
        jobs.append(("layout", page.bbox, reason, {}))

    # Schedule after layout and before its queued formula crops. Limit extra
    # work to three small-model crops per page, retaining all review flags.
    if specialists.adapters.get("formula", (None,))[0] == "PP-FormulaNet_plus-S":
        gaps = []
        for task, box, _, context in jobs:
            if task == "inline_math":
                for gap in inline_boxes(lines, page.curves, box):
                    # Padding may touch a crop on the adjacent line.
                    mid = (gap[1] + gap[3]) / 2
                    if not any(
                        overlaps(gap, prior) and prior[1] <= mid <= prior[3]
                        for _, prior, _, _ in gaps
                    ):
                        gaps.append(("formula", gap, "inline vector gap", context))
                    if len(gaps) == 3:
                        break
            if len(gaps) == 3:
                break
        jobs.extend(gaps)

    content = "financial" in specialists.adapters
    if content and page.chars:
        jobs.extend(financial_jobs(page))
    seen = set()
    replaced = set()
    for task, box, why, context in jobs:
        replacement = None
        if why == "inline vector gap":
            candidates = [
                (region, meta)
                for name, region, reason, meta in jobs
                if name == "formula"
                and reason == "layout detection"
                and overlaps(box, region)
            ]
            matches = [c for c in candidates if matching_inline(box, c[0])]
            if len(matches) == 1:
                replacement, meta = matches[0]
                context = dict(
                    context,
                    layout_region=replacement,
                    layout_score=meta["layout_score"],
                )
            elif any(
                (min(box[2], r[2]) - max(box[0], r[0]))
                * (min(box[3], r[3]) - max(box[1], r[1]))
                > 0.2 * (box[2] - box[0]) * (box[3] - box[1])
                for r, _ in candidates
            ):
                continue
        if why == "layout detection" and task == "formula" and tuple(box) in replaced:
            continue
        left_edge, t, r, bt = box
        key = (task, tuple(box), why == "inline vector gap")
        if key in seen:
            continue
        seen.add(key)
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
        if task == "table" and why == "layout detection":
            retained = next(
                (
                    table
                    for table, values in tables
                    if complete_text_grid(page, table, values, box)
                    and visible_grid_text(page, table, render())
                    and any(
                        b["kind"] == "table"
                        and b.get("method") == "native"
                        and b["content"] == values
                        and all(
                            abs(u - v) < 0.01
                            for u, v in zip(coords(b), table.bbox, strict=True)
                        )
                        for b in blocks
                    )
                ),
                None,
            )
            if retained is not None:
                record.update(
                    status="skipped",
                    reason="complete native text grid",
                    native_region=retained.bbox,
                    outputs=0,
                )
                continue
        render()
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
            if why == "inline vector gap":
                from PIL import ImageOps

                padded = ImageOps.expand(
                    image.resize((2 * image.width, 2 * image.height)), 4, "white"
                )
                record["input_scale"] = 2
                record["border_pixels"] = 4
                results = specialists.run(task, padded, record)
                if any(needs_verification(v, None) for _, _, v, _ in results):
                    record["scaled_predictions"] = [v for _, _, v, _ in results]
                    retry = {}
                    results = specialists.run(task, image, retry)
                    record["original_retry"] = retry
                marks = [
                    g
                    for g in page.curves
                    if left_edge <= g["x0"] < g["x1"] <= r
                    and t <= g["top"] < g["bottom"] <= bt
                ]
                refined = []
                for kind, rect, value, score in results:
                    candidate = refine_inline(value, marks)
                    if candidate != value:
                        record.setdefault("before_outline_check", []).append(value)
                        score = None
                    refined.append((kind, rect, candidate, score))
                results = refined
                # Formula recognition covers the entire source gap.
                results = [
                    (kind, (0, 0, *image.size), v, score)
                    for kind, _, v, score in results
                ]
            else:
                results = specialists.run(task, image, record)
            if task == "formula" and "verify_formula" in specialists.adapters:
                prediction = results[0][2] if results else ""
                reason = verification_reason(prediction, context.get("layout_score"))
                if content and not reason and complex_math(prediction):
                    reason = "structured math"
                if reason:
                    record["verification_reason"] = reason
                    jobs.append(
                        (
                            "verify_formula",
                            box,
                            "uncertain small formula",
                            dict(context, first_decision=len(events) - 1),
                        )
                    )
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
                # Transcription is disabled. For vector charts collect printed
                # labels for review unless OCR already covers the region.
                if (
                    kind == "chart"
                    and "chart" not in specialists.adapters
                    and "ocr" in specialists.adapters
                ):
                    if not any(
                        job == "ocr"
                        and bounds[0] <= region[0]
                        and bounds[1] <= region[1]
                        and bounds[2] >= region[2]
                        and bounds[3] >= region[3]
                        for job, bounds, _, _ in jobs
                    ):
                        jobs.append(
                            ("ocr", region, "chart labels", {"layout_score": score})
                        )
                if layout_task(kind) == "formula" and any(
                    name == "financial" and matching_inline(bounds, region)
                    for name, bounds, _, _ in jobs
                ):
                    continue
                # A partial native grid can intersect an entire raster table.
                jobs.append(
                    (
                        layout_task(kind) or kind,
                        region,
                        "layout detection",
                        {"layout_score": score},
                    )
                )
            elif not value or (
                kind == "text"
                and why in ("embedded image", "chart labels")
                and any(overlaps(region, n) for n in native)
            ):
                continue
            else:
                bbox = normalized_box((left, top), rendered.size, rect)
                if kind == "table" and (match := matching_table(blocks, bbox, value)):
                    record.setdefault("alternatives", []).append(
                        dict(match, bbox=bbox, content=value)
                    )
                    if match["differences"]:
                        warnings.append(
                            f"table disagreement at decision {len(events) - 1}, review both grids"
                        )
                    continue
                if task == "financial":
                    record["agrees"] = "".join(value.split()) == "".join(
                        context["native_expression"].split()
                    )
                    if not record["agrees"]:
                        warnings.append(
                            f"currency disagreement at decision {len(events) - 1}, review both readings"
                        )
                if task == "verify_formula":
                    # Retain both predictions and their provenance. Prefer the
                    # verifier for equal boxes only after a successful result.
                    for i, prior in enumerate(blocks):
                        if prior.get("decision") == context["first_decision"]:
                            record["agrees"] = prior["content"] == value
                            record["small_prediction"] = prior["content"]
                            del blocks[i]
                            break
                blocks.append(
                    {
                        "kind": kind,
                        "bbox": bbox,
                        "method": "specialist",
                        "provider": record["provider"],
                        "decision": len(events) - 1,
                        "content": value,
                        "confidence": score,
                        "review": True,
                    }
                )
            record["outputs"] += 1
        if replacement is not None and record["outputs"]:
            replaced.add(tuple(replacement))
        record["status"] = "candidate" if record["outputs"] else "no new result"
        if not record["outputs"] and record.get("alternatives"):
            record["status"] = "native retained"
        elif not record["outputs"] and task != "grid":
            warnings.append(f"{task} returned no new result")
    if geometry:
        smooth = None

        def antialiased():
            nonlocal smooth
            if smooth is None:
                smooth = page.to_image(resolution=216, antialias=True).original.convert(
                    "RGB"
                )
            return smooth

        geometry(
            page,
            blocks,
            events,
            render,
            digit_words if "digits" in specialists.adapters else None,
            warnings,
            antialiased,
            specialists if "table_check" in specialists.adapters else None,
        )
    return events


def fit_column_ink(page, lines, image):
    """Fit column line heights to visible ink, preserving a small edge margin."""
    sx, sy = image.width / page.width, image.height / page.height
    x, y = page.bbox[:2]
    mask = image.convert("L").point(lambda v: 255 if v < 175 else 0)
    for line in lines:
        if not line.get("column"):
            continue
        top, bottom = line["top"], line["bottom"]
        height = bottom - top
        start = max(0, math.floor((top - y - height * 0.15) * sy))
        end = min(image.height, math.ceil((bottom - y) * sy))
        left = max(0, math.floor((line["x0"] - x) * sx))
        right = min(image.width, math.ceil((line["x1"] - x) * sx))
        if end <= start or right <= left:
            continue
        bounds = mask.crop((left, start, right, end)).getbbox()
        if not bounds:
            continue
        _, a, _, b = bounds
        if a > 0 and b < end - start and 0.55 * height * sy <= b - a <= height * sy:
            pad = height * 0.08
            line["top"] = max(y, y + (start + a) / sy - pad)
            line["bottom"] = min(page.bbox[3], y + (start + b) / sy + pad)


def column_lines(page, lines, tables):
    """Read left then right within runs separated by spanning lines or grids."""
    from statistics import median

    from pdfplumber.utils import objects_to_bbox
    from pdfplumber.utils.text import LIGATURES

    if not lines:
        return []
    center = page.bbox[0] + page.width / 2
    margin = page.width * 0.015

    # Unequal margins can put the gutter slightly off the page midpoint.
    # Count interrupted lines, so a single wide heading has only one vote.
    def interruptions(x):
        return sum(
            any(
                c["x0"] < x + margin and c["x1"] > x - margin and c["text"].strip()
                for c in line["chars"]
            )
            for line in lines
            if line["x0"] < x + margin and line["x1"] > x - margin
        )

    middle = min(
        (center + i * page.width / 200 for i in range(-7, 8)),
        key=lambda x: (interruptions(x), abs(x - center)),
    )
    body_height = median(line["bottom"] - line["top"] for line in lines)
    grids = [table.bbox for table in tables]
    pending = []
    original = []
    ordered = []

    def flush():
        left = [line for line in pending if line["x1"] <= middle]
        right = [line for line in pending if line["x0"] >= middle]
        if min(len(left), len(right)) >= 3 and (
            max(left[0]["top"], right[0]["top"])
            < min(left[-1]["bottom"], right[-1]["bottom"])
        ):
            ordered.extend(line | {"column": True} for line in left + right)
        else:
            ordered.extend(original)
        original.clear()
        pending.clear()

    for index, line in enumerate(lines):
        # Keep isolated running headers and footers outside the column flow.
        if len(lines) > 1 and (
            (index == 0 and lines[1]["top"] - line["bottom"] > 2 * body_height)
            or (
                index == len(lines) - 1
                and line["top"] - lines[-2]["bottom"] > 2 * body_height
            )
        ):
            flush()
            ordered.append(line)
            continue
        # Decorative sidebars can look like full-height tables. Only stop
        # at intersecting grids or a larger section heading above both columns.
        if any(
            line["top"] < b
            and line["bottom"] > t
            and line["x0"] < r
            and line["x1"] > lft
            for lft, t, r, b in grids
        ) or (
            line["x1"] <= middle
            # A superscript increases the line box without enlarging the body font.
            and line["chars"]
            and median(c["bottom"] - c["top"] for c in line["chars"])
            >= 1.2 * body_height - 1e-6
            and not any(
                other["x0"] >= middle
                and other["top"] < line["bottom"]
                and other["bottom"] > line["top"]
                for other in lines
            )
        ):
            flush()
            ordered.append(line)
            continue
        if line["x1"] <= middle or line["x0"] >= middle:
            original.append(line)
            pending.append(line)
            continue
        # Multi-character glyphs can repeat the same object once per character.
        chars = list({id(c): c for c in line["chars"] if c["text"].strip()}.values())
        left = [c for c in chars if c["x1"] <= middle]
        right = [c for c in chars if c["x0"] >= middle]
        # pdfplumber omits spaces from line["chars"]. Split the original
        # string only when its non-space characters map to the two runs.
        left_text = "".join(LIGATURES.get(c["text"], c["text"]) for c in left)
        right_text = "".join(LIGATURES.get(c["text"], c["text"]) for c in right)
        positions = [i for i, ch in enumerate(line["text"]) if not ch.isspace()]
        if (
            not left
            or not right
            or len(left) + len(right) != len(chars)
            or min(c["x0"] for c in right) - max(c["x1"] for c in left) < 2 * margin
            or "".join(line["text"][i] for i in positions) != left_text + right_text
        ):
            flush()
            ordered.append(line)
            continue
        original.append(line)
        split = positions[len(left_text)]
        for side, text in ((left, line["text"][:split]), (right, line["text"][split:])):
            x0, top, x1, bottom = objects_to_bbox(side)
            pending.append(
                {
                    "x0": x0,
                    "top": top,
                    "x1": x1,
                    "bottom": bottom,
                    "text": text.strip(),
                }
            )
    flush()
    return ordered


def link_sources(page, blocks, pdf_page):
    """Associate explicit caption labels and unique raised footnote markers."""
    text = [b for b in blocks if b["kind"] == "text" and b["method"] == "native"]
    figures = [b for b in blocks if b["kind"] == "figure"]
    for line in text:
        if not re.match(r"(?i)^fig(?:ure|\.)\s+\d", line["content"]):
            continue
        a, t, r, b = line["bbox"]
        matches = [
            f
            for f in figures
            for x, _, right, bottom in [f["bbox"]]
            if 0 <= (t - bottom) * page.height <= 16 and min(right, r) > max(a, x)
        ]
        if len(matches) == 1 and "link" not in matches[0]:
            matches[0]["link"] = {
                "kind": "caption",
                "text": line["content"],
                "bbox": line["bbox"],
                "review": True,
            }

    notes = {}
    for line in text:
        a, t, _, b = line["bbox"]
        match = re.match(r"^(\d{1,3})\s+\S", line["content"])
        if match and t >= 0.75 and (b - t) * page.height <= 10:
            notes.setdefault(match[1], []).append(line)
    if (
        not notes
        or page.rotation
        or page.bbox[:2] != (0, 0)
        or any(
            abs(u - v) > 0.1
            for u, v in zip(pdf_page.get_size(), (page.width, page.height), strict=True)
        )
    ):
        return
    markers = {}
    chars = page.chars
    for pos, (previous, c) in enumerate(zip(chars, chars[1:], strict=False), 1):
        if (
            not c["text"].isdigit()
            or previous["text"].isspace()
            or not 0.5 * previous["size"] <= c["size"] < 0.94 * previous["size"]
            or not 1 < previous["top"] - c["top"] < previous["size"]
            or abs(previous["x1"] - c["x0"]) > 2
        ):
            continue
        digits = [c]
        for nxt in chars[pos + 1 : pos + 4]:
            if (
                not nxt["text"].isdigit()
                or abs(nxt["top"] - c["top"]) > 0.5
                or abs(nxt["x0"] - digits[-1]["x1"]) > 1
            ):
                break
            digits.append(nxt)
        number = "".join(g["text"] for g in digits)
        if number in notes:
            markers.setdefault(number, []).append(c)
    textpage = pdf_page.get_textpage()
    try:
        for number, candidates in markers.items():
            if len(candidates) != 1 or len(notes[number]) != 1:
                continue
            note = notes[number][0]
            char = candidates[0]
            if char["bottom"] >= note["bbox"][1] * page.height:
                continue
            width, height = page.width, page.height
            index = textpage.get_index(
                (char["x0"] + char["x1"]) / 2,
                height - (char["top"] + char["bottom"]) / 2,
                1,
                1,
            )
            if index is None or textpage.get_text_range(index, len(number)) != number:
                continue
            boxes = [textpage.get_charbox(index + j) for j in range(len(number))]
            xs, ys, rs, tops = zip(*boxes, strict=True)
            x, y, r, top = min(xs), min(ys), max(rs), max(tops)
            if 0 <= x < r <= width and 0 <= y < top <= height:
                note["link"] = {
                    "kind": "marker",
                    "text": number,
                    "bbox": [x / width, 1 - top / height, r / width, 1 - y / height],
                    "review": True,
                }
                note["review"] = True
    finally:
        textpage.close()
