"""Raster line charts. Rust embeds this after adaptive.py."""

import json
import re
import subprocess
import time
from itertools import groupby
from statistics import median

from PIL import Image, ImageOps

if __name__ != "__main__":
    from adaptive import tesseract


def require(condition, message):
    if not condition:
        raise ValueError(message)


def bands(indices):
    for _, group in groupby(enumerate(indices), lambda item: item[1] - item[0]):
        run = [n for _, n in group]
        yield run


def axes(gray):
    rows = [gray.crop((0, y, gray.width, y + 1)).tobytes() for y in range(gray.height)]
    counts = [sum(v < 145 for v in row) for row in rows]
    axis = counts.index(max(counts))
    require(
        counts[axis] > 0.6 * gray.width and 3 <= axis < gray.height - 3, "missing axis"
    )
    grid = [
        i for i, n in enumerate(rows) if sum(v < 234 for v in n) > 0.57 * gray.width
    ]
    return axis, [round(median(run)) for run in bands(grid)]


def ticks(gray, axis, grid):
    if len(grid) >= 4:
        positions = grid
    else:
        crosses = [
            x
            for x in range(gray.width)
            if all(gray.getpixel((x, axis + d)) < 200 for d in (-2, -1, 1, 2))
        ]
        positions = [round(median(run)) for run in bands(crosses) if len(run) <= 3]
    require(len(positions) >= 4, "too few ticks")
    pitch = (positions[-1] - positions[0]) / (len(positions) - 1)
    require(
        pitch >= 24
        and all(abs(x - positions[0] - i * pitch) < 2 for i, x in enumerate(positions)),
        "irregular ticks",
    )
    return positions


def geometry(image):
    gray = image.convert("L")
    rotated = gray.transpose(Image.Transpose.TRANSPOSE)
    y, ys = axes(gray)
    x, xs = axes(rotated)
    xt = ticks(gray, y, xs)
    yt = ticks(rotated, x, ys)
    require(
        min(abs(v - x) for v in xt) <= 2 and min(abs(v - y) for v in yt) <= 2,
        "origin missing",
    )
    return x, y, xt, yt, bool(len(xs) >= 4 and len(ys) >= 4)


def labels(image, geo):
    x, y, xt, yt, grid = geo
    bottom = yt[-1] + 9 if grid else y + 6
    require(x > 10 and bottom < image.height and min(yt) >= 10, "labels outside crop")
    require(x <= 70 and len(xt) + len(yt) <= 100, "unsupported tick layout")
    sheet = Image.new("RGB", (5 * 200, 90 * ((len(xt) + len(yt) + 4) // 5)), "white")
    boxes = [
        (
            max(0, p - 15),
            bottom,
            min(image.width, p + 15),
            min(image.height, bottom + 17),
        )
        for p in xt
    ]
    boxes.extend((0, p - 10, x - (9 if grid else 6), p + 10) for p in yt)
    for i, box in enumerate(boxes):
        patch = image.crop(box)
        sheet.paste(
            patch.resize((patch.width * 3, patch.height * 3)),
            (i % 5 * 200 + 10, i // 5 * 90 + 12),
        )
    values = [None] * len(boxes)
    occupied = set()
    for _, (a, t, r, b), word, _ in tesseract(sheet, segmentation=("--psm", "6")):
        index = t // 90 * 5 + a // 200
        if index >= len(values):
            continue
        if index in occupied or (r - 1) // 200 != a // 200 or (b - 1) // 90 != t // 90:
            values[index] = None
            occupied.add(index)
            continue
        occupied.add(index)
        word = word.replace("—", "-").replace("−", "-")
        if re.fullmatch(r"-?\d+(?:\.\d+)?", word):
            values[index] = float(word)
    # Retry inconsistent ticks separately. Never substitute a fitted value.
    raw = [values[: len(xt)], values[len(xt) :]]
    for axis, (positions, origin, direction) in enumerate(((xt, x, 1), (yt, y, -1))):
        zero, slope = scale(positions, raw[axis], origin, direction)
        unit = slope * (positions[-1] - positions[0]) / (len(positions) - 1)
        for j, (pos, value) in enumerate(zip(positions, raw[axis], strict=True)):
            expected = (j - positions.index(zero)) * unit
            if value is not None and abs(value - expected) < 1e-6:
                continue
            if not grid and pos == zero:
                continue
            rect = boxes[j + axis * len(xt)]
            if not grid:
                rect = (
                    (x - 26, pos - 9, x - 6, pos + 9)
                    if axis
                    else (pos - 10, y + 5, pos + 10, y + 24)
                )
            patch = image.crop(rect)
            single = ImageOps.expand(
                patch.resize((patch.width * 4, patch.height * 4)), 20, "white"
            )
            words = list(tesseract(single, segmentation=("--psm", "10")))
            if len(words) == 1 and re.fullmatch(r"-?\d+(?:\.\d+)?", words[0][2]):
                retry = float(words[0][2])
                if abs(retry - expected) < 1e-6:
                    raw[axis][j] = retry
    return raw


def scale(ticks, values, origin, direction):
    zero = min(range(len(ticks)), key=lambda i: abs(ticks[i] - origin))
    steps = [
        v / (i - zero) for i, v in enumerate(values) if i != zero and v is not None
    ]
    require(len(steps) >= 3, "insufficient numeric ticks")
    step = median(steps)
    matches = sum(abs(s - step) < 1e-6 for s in steps)
    require(
        direction * step > 0 and matches >= max(3, 0.6 * (len(ticks) - 1)),
        "ambiguous scale",
    )
    return ticks[zero], step * (len(ticks) - 1) / (ticks[-1] - ticks[0])


def components(image, xt, yt):
    pixels = image.load()
    mask = set()
    for y in range(yt[0], yt[-1] + 1):
        for x in range(xt[0], xt[-1] + 1):
            rgb = pixels[x, y]
            if max(rgb) - min(rgb) > 55:
                mask.add((x, y))
                require(len(mask) < 100000, "dense color field")
    while mask:
        stack = [mask.pop()]
        points = []
        while stack:
            x, y = stack.pop()
            points.append((x, y))
            for a in range(x - 1, x + 2):
                for b in range(y - 1, y + 2):
                    if (a, b) in mask:
                        stack.append((a, b))
                        mask.remove((a, b))
        if len(points) >= 2:
            yield points


def trace(image, geo, readings, queries, stroke):
    require(stroke in ("solid", "dashed"), "unknown stroke")
    x, y, xt, yt, _ = geo
    ox, sx = scale(xt, readings[0], x, 1)
    oy, sy = scale(yt, readings[1], y, -1)
    ink = []
    for group in components(image, xt, yt):
        width = max(a for a, b in group) - min(a for a, b in group)
        if (stroke == "solid" and width >= 20) or (stroke == "dashed" and width < 10):
            ink.extend(group)
    estimates = []
    for query in queries:
        px = ox + query / sx
        if not xt[0] - 1 <= px <= xt[-1] + 1:
            estimates.append(None)
            continue
        near = [(a, b) for a, b in ink if abs(a - px) <= 5]
        if not near or max(b for a, b in near) - min(b for a, b in near) > 40:
            estimates.append(None)
            continue
        d = min(abs(a - px) for a, b in near)
        py = median(b for a, b in near if abs(a - px) <= d + 0.5)
        estimates.append([query, round((py - oy) * sy, 5)])
    return estimates


def extract_chart(image):
    """Return sampled series in stroke order, with no reference coordinates."""
    require(
        100 <= image.width <= 2200 and 100 <= image.height <= 1600,
        "unsupported plot size",
    )
    geo = geometry(image)
    x, y, xt, yt, grid = geo
    readings = labels(image, geo)
    ox, sx = scale(xt, readings[0], x, 1)
    queries = [round((px - ox) * sx, 7) for px in range(xt[0], xt[-1] + 1, 2)]
    series = []
    for stroke in ("solid", "dashed"):
        points = trace(image, geo, readings, queries, stroke)
        if sum(p is not None for p in points) >= 0.45 * len(queries):
            series.append({"stroke": stroke, "estimated_points": points})
    require(series, "no extended line")
    # Preserve raw OCR for the axis names and units. Never invent a unit.
    horizontal = (
        (0, yt[-1] + 25, image.width, image.height)
        if grid and image.height - yt[-1] > 42
        else (xt[-1] + 2, y + 4, image.width, min(image.height, y + 26))
    )
    vertical = (0, max(0, yt[0] - 30), x - 3, yt[0] - 9)
    names = []
    for box in (horizontal, vertical):
        if box[2] - box[0] < 6 or box[3] - box[1] < 6:
            names.append("")
            continue
        patch = image.crop(box)
        factor = 3 if patch.width > 100 else 4
        patch = ImageOps.expand(
            patch.resize((patch.width * factor, patch.height * factor)), 15, "white"
        )
        names.append(
            " ".join(
                w[2]
                for w in tesseract(patch, segmentation=("--psm", "7"))
                if any(c.isalnum() for c in w[2])
            )
        )
    return {
        "axes": names,
        "printed_ticks": [readings[0], readings[1][::-1]],
        "series": series,
        "x_samples": queries,
    }


def chart_blocks(pdf_page, crop, blocks, events, warnings):
    figures = [b for b in blocks if b["kind"] == "figure" and b["method"] == "native"]
    image = None
    x, y, r, b = crop.bbox
    for figure in figures:
        box = figure["bbox"]
        if min(box[2] - box[0], box[3] - box[1]) < 0.10:
            continue
        start = time.monotonic()
        if image is None:
            if max(pdf_page.get_size()) > 2000:
                return
            image = pdf_page.render(scale=2).to_pil().convert("RGB")
        patch = image.crop(
            [round(v * d) for v, d in zip(box, image.size * 2, strict=True)]
        )
        try:
            chart = extract_chart(patch)
        except ValueError:
            continue
        except (OSError, subprocess.SubprocessError):
            warnings.append("chart OCR failed, review figure")
            continue
        provider = "linear chart + tesseract"
        blocks.append(
            {
                "kind": "chart",
                "method": "specialist",
                "bbox": box,
                "content": json.dumps(chart, allow_nan=False),
                "review": True,
                "confidence": None,
                "provider": provider,
                "decision": len(events),
            }
        )
        events.append(
            {
                "task": "chart",
                "reason": "embedded line plot",
                "provider": provider,
                "status": "candidate",
                "outputs": 1,
                "seconds": time.monotonic() - start,
                "figure_bbox": box,
                "region": [
                    x + box[0] * (r - x),
                    y + box[1] * (b - y),
                    x + box[2] * (r - x),
                    y + box[3] * (b - y),
                ],
            }
        )
