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
        pitch = (positions[-1] - positions[0]) / (len(positions) - 1)
        for j, (pos, value) in enumerate(zip(positions, raw[axis], strict=True)):
            expected = (positions[0] + j * pitch - zero) * slope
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
    # Calendar axes have a nonzero intercept. Require consistent printed
    # years before extrapolating the pixel position of year zero.
    years = [(i, v) for i, v in enumerate(values) if v is not None]
    if (
        direction == 1
        and len(years) >= 3
        and all(1000 <= v <= 2999 and v == int(v) for _, v in years)
    ):
        first, year = years[0]
        last, end = years[-1]
        step = (end - year) / (last - first)
        require(
            step > 0
            and step.is_integer()
            and all(v == year + (i - first) * step for i, v in years),
            "ambiguous year scale",
        )
        pitch = (ticks[-1] - ticks[0]) / (len(ticks) - 1)
        slope = step / pitch
        return ticks[0] + first * pitch - year / slope, slope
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
    yield from connected(mask)


def connected(mask):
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


def legend_lines(image, geo):
    """Separate dark annotation text and leaders from the grid and colored ink."""
    x, y, xt, yt, _ = geo
    pixels = image.load()
    mask = set()
    for b in range(yt[-1]):
        if abs(b - y) <= 3:
            continue
        for a in range(x + 6, xt[-1]):
            rgb = pixels[a, b]
            if max(rgb) < 180 and max(rgb) - min(rgb) < 40:
                mask.add((a, b))
                if len(mask) > 30000:
                    return [], []
    glyphs = []
    arrows = []
    for group in connected(mask):
        xs, ys = zip(*group, strict=True)
        left, t, r, b = min(xs), min(ys), max(xs) + 1, max(ys) + 1
        if 15 <= r - left <= 80 and 22 <= b - t <= 70:
            arrows.append(group)
        elif 7 <= b - t <= 19 and r - left <= 18:
            glyphs.append((left, t, r, b))
    lines = []
    for left, t, r, b in sorted(glyphs):
        for box in lines:
            if abs(box[3] - b) <= 3 and left - box[2] <= 40:
                box[1] = min(t, box[1])
                box[2] = max(r, box[2])
                box[3] = max(b, box[3])
                break
        else:
            lines.append([left, t, r, b])
    return [box for box in lines if 45 <= box[2] - box[0] <= 180], arrows


def leader_stroke(box, arrows, paths):
    left, t, r, b = box

    def distance(p):
        a, h = p
        return max(left - a, 0, a - r) ** 2 + max(t - h, 0, h - b) ** 2

    nearby = [g for g in arrows if min(map(distance, g)) <= 12**2]
    if len(nearby) != 1:
        return None
    a, h = max(nearby[0], key=distance)
    hits = [
        stroke
        for stroke, points in paths.items()
        if any((u - a) ** 2 + (v - h) ** 2 <= 10**2 for u, v in points)
    ]
    return hits[0] if len(hits) == 1 else None


def swatch_stroke(image, box):
    """Look immediately left of text for a short horizontal colored key."""
    left, t, _, b = box
    pixels = image.load()
    runs = []
    for y in range(t + 2, b - 1):
        ink = []
        for x in range(max(0, left - 60), left):
            rgb = pixels[x, y]
            if max(rgb) - min(rgb) > 55:
                ink.append(x)
        if len(ink) >= 10 and 3 <= left - ink[-1] <= 16 and ink[-1] - ink[0] >= 19:
            runs.append(list(bands(ink)))
    if not 1 <= len(runs) <= 5:
        return None
    if all(len(row) == 1 for row in runs):
        return "solid"
    if all(len(row) >= 3 and max(map(len, row)) < 10 for row in runs):
        return "dashed"
    return None


def plot_word(image, box, mode="7"):
    left, top, right, bottom = box
    patch = (
        image.crop((left - 2, top - 2, right + 2, bottom + 2))
        .convert("L")
        .point(lambda v: 255 if v > 190 else v)
    )
    factor = 6 if mode == "13" else 4
    patch = ImageOps.expand(
        patch.resize((patch.width * factor, patch.height * factor)), 16, 255
    )
    return "".join(w for _, _, w, _ in tesseract(patch, segmentation=("--psm", mode)))


def expression_label(image, boxes):
    left = min(a for a, _, _, _ in boxes)
    top = min(t for _, t, _, _ in boxes)
    right = max(r for _, _, r, _ in boxes)
    bottom = max(b for _, _, _, b in boxes)
    if not (36 <= right - left <= 180 and 9 <= bottom - top <= 36):
        return None
    # A fraction rule separates two aligned glyphs. Read each independently.
    for a, t, r, b in boxes:
        if r - a < 8 or b - t > 2:
            continue
        above = [g for g in boxes if a <= g[0] < g[2] <= r and g[3] <= t - 2]
        below = [g for g in boxes if a <= g[0] < g[2] <= r and g[1] >= b + 2]
        if len(above) != 1 or len(below) != 1 or a - left < 15:
            continue
        prefix = plot_word(
            image,
            (
                left + 1,
                min(g[1] for g in boxes if g[0] < a),
                max(g[2] for g in boxes if g[0] < a) + 1,
                max(g[3] for g in boxes if g[0] < a),
            ),
            "13",
        )
        num = plot_word(image, above[0], "10")
        den = plot_word(image, below[0], "10")
        if (
            re.fullmatch("[a-zA-Z]=", prefix)
            and num.isdecimal()
            and re.fullmatch("[a-zA-Z]", den)
        ):
            return f"{prefix[0]} = {num}/{den}"
        return None
    raw = plot_word(image, (left, top, right, bottom))
    match = re.fullmatch(r"([a-zA-Z]\(([a-z])\))=([Il]n|sin|cos|tan|log)\2", raw)
    if match:
        fn, arg, op = match.groups()
        # Tesseract can read a vertical lowercase ell as capital I.
        return f"{fn} = {'ln' if op == 'In' else op} {arg}"
    return None


def ungridded_labels(image, geo):
    x, y, xt, yt, _ = geo
    pixels = image.load()
    mask = set()
    for b in range(yt[0], yt[-1]):
        for a in range(x + 9, xt[-1]):
            rgb = pixels[a, b]
            if max(rgb) - min(rgb) > 30:
                mask.add((a, b))
                if len(mask) > 100000:
                    return []
    groups = []
    for blob in connected(mask):
        xs, ys = zip(*blob, strict=True)
        box = min(xs), min(ys), max(xs) + 1, max(ys) + 1
        if box[2] - box[0] <= 20 and box[3] - box[1] <= 22 and len(blob) >= 5:
            groups.append(box)
    if len(groups) > 80:
        return []
    lines = []
    for box in sorted(groups):
        for line in lines:
            if any(
                0 <= box[0] - g[2] <= 14 and box[1] <= g[3] + 5 and g[1] <= box[3] + 5
                for g in line
            ):
                line.append(box)
                break
        else:
            lines.append([box])
    names = []
    for line in lines[:4]:
        if word := expression_label(image, line):
            names.append(word)
    lines, _ = legend_lines(image, geo)
    for box in lines[:3]:
        if match := re.fullmatch(
            r"([A-Za-z]+)=(-?\d+(?:\.\d+)?)", plot_word(image, box)
        ):
            names.append(f"{match[1]} = {match[2]}")
    # Look below the tick labels for a symbol attached to a vertical leader.
    if 35 <= image.height - y <= 100:
        stems = [
            a
            for a in range(x + 10, xt[-1])
            if all(max(pixels[a, b]) < 185 for b in range(y + 6, y + 26))
        ]
        for run in list(bands(stems))[:3]:
            a = round(median(run))
            end = next(
                (b for b in range(y + 26, image.height) if max(pixels[a, b]) >= 185),
                image.height,
            )
            if 10 <= image.height - end <= 26:
                word = plot_word(image, (a - 7, end + 4, a + 7, image.height - 2), "10")
                if re.fullmatch("[a-zA-Z]", word):
                    names.append(word)
    return names


def identify_series(image, geo, readings, series):
    x, y, xt, yt, grid = geo
    if not grid:
        return ungridded_labels(image, geo)
    ox, sx = scale(xt, readings[0], x, 1)
    oy, sy = scale(yt, readings[1], y, -1)
    paths = {
        s["stroke"]: [
            (ox + p[0] / sx, oy + p[1] / sy) for p in s["estimated_points"] if p
        ]
        for s in series
    }
    lines, arrows = legend_lines(image, geo)
    annotations = []
    assignments = {}
    for left, t, r, b in lines[:8]:
        patch = (
            image.crop((left - 2, t - 2, r + 2, b + 2))
            .convert("L")
            .point(lambda v: 255 if v > 180 else v)
        )
        factor = 5 if b < yt[0] else 3
        patch = ImageOps.expand(
            patch.resize((patch.width * factor, patch.height * factor)), 16, 255
        )
        words = [w for _, _, w, _ in tesseract(patch, segmentation=("--psm", "7"))]
        raw = "".join(words)
        key = swatch_stroke(image, (left, t, r, b))
        stroke = leader_stroke((left, t, r, b), arrows, paths)
        if key and stroke and key != stroke:
            continue
        stroke = stroke or key
        match = re.fullmatch(r"([a-zA-Z])=(-?\d+(?:\.\d+)?)([a-zA-Z]+)", raw)
        if match:
            var, value, unit = match.groups()
            name = f"{var} = {value} {unit}"
        elif key in paths and re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{2,32}", raw):
            name = " ".join(words)
        else:
            continue
        annotations.append(name)
        if stroke:
            assignments.setdefault(stroke, []).append(name)
    for s in series:
        names = assignments.get(s["stroke"], [])
        if len(names) == 1 and annotations.count(names[0]) == 1:
            s["label"] = names[0]
    return annotations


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
        "printed_annotations": identify_series(image, geo, readings, series),
        "printed_ticks": [readings[0], readings[1][::-1]],
        "series": series,
        "x_samples": queries,
    }


def line_regions(crop, blocks, events):
    """Prefer detected chart crops over whole images, including scanned pages."""
    if any(
        e["task"] == "layout" and e["status"] in ("candidate", "no new result")
        for e in events
    ):
        x, y, r, b = crop.bbox
        for index, event in enumerate(events):
            if event["task"] != "chart" or event["reason"] != "layout detection":
                continue
            left, top, right, bottom = event["region"]
            box = [
                (left - x) / (r - x),
                (top - y) / (b - y),
                (right - x) / (r - x),
                (bottom - y) / (b - y),
            ]
            if 0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1:
                yield box, index
    else:
        for block in blocks:
            if block["kind"] == "figure" and block["method"] == "native":
                yield block["bbox"], None


def chart_blocks(pdf_page, crop, blocks, events, warnings):
    image = None
    x, y, r, b = crop.bbox
    for box, source in list(line_regions(crop, blocks, events)):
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
                "reason": "embedded line plot"
                if source is None
                else "layout line plot",
                "provider": provider,
                "status": "candidate",
                "outputs": 1,
                "seconds": time.monotonic() - start,
                **(
                    {"figure_bbox": box}
                    if source is None
                    else {"layout_decision": source}
                ),
                "region": [
                    x + box[0] * (r - x),
                    y + box[1] * (b - y),
                    x + box[2] * (r - x),
                    y + box[3] * (b - y),
                ],
            }
        )
