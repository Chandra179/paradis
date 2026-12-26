"""Review-only vector bar candidates in displayed PDF points."""

import json
import math
import re
import time


def bar_rects(page, include_neutral=False):
    unique = {}
    for r in page.rects:
        color = r.get("non_stroking_color")
        if not (
            r["fill"]
            and isinstance(color, tuple)
            and len(color) == 3
            and (
                max(color) - min(color) > 0.08 or (include_neutral and max(color) < 0.5)
            )
        ):
            continue
        key = tuple(round(r[k], 1) for k in ("x0", "top", "x1", "bottom")) + (color,)
        if min(r["width"], r["height"]) >= 3:
            unique[key] = r
    return list(unique.values())


def bar_clusters(rects):
    """Find repeated widths or heights. Avoid forcing groups on dense vector art."""
    if not 4 <= len(rects) <= 256:
        return None
    options = []
    for horizontal in (False, True):
        thickness = "height" if horizontal else "width"
        baseline = "x0" if horizontal else "bottom"
        along = "top" if horizontal else "x0"
        for r in rects:
            if not 9 <= r[thickness] <= 110:
                continue
            bars = sorted(
                [
                    s
                    for s in rects
                    if abs(s[thickness] - r[thickness]) < 1.5
                    and (
                        not horizontal
                        or (s["width"] > 20 and abs(s["x0"] - r["x0"]) < 2)
                    )
                ],
                key=lambda s: s[along],
            )
            if len(bars) < 4:
                continue
            aligned = [s for s in bars if abs(s[baseline] - r[baseline]) < 2]
            if len(aligned) >= 4 and len(aligned) >= 0.8 * len(bars):
                bars = aligned
            gap = 1.35 if min(b[thickness] for b in bars) < 20 else 1.20
            groups = []
            for bar in bars:
                if (
                    not groups
                    or bar[along] - groups[-1][-1][along] > gap * r[thickness]
                ):
                    groups.append([])
                groups[-1].append(bar)
            if len(groups) < 2 or min(map(len, groups)) < 2:
                continue
            colors = {b["non_stroking_color"] for b in bars}
            if len(colors) < 2:
                continue
            stack = not horizontal and all(g[-1]["x0"] - g[0]["x0"] < 2 for g in groups)
            if stack:
                for g in groups:
                    g.sort(key=lambda s: -s["bottom"])
                if any(
                    abs(a["top"] - b["bottom"]) > 2
                    for g in groups
                    for a, b in zip(g, g[1:], strict=False)
                ):
                    continue
            edges = (
                [g[0][baseline] for g in groups]
                if stack
                else [b[baseline] for b in bars]
            )
            if max(edges) - min(edges) < 2:
                options.append((len(bars), horizontal, stack, groups))
    return max(options, key=lambda o: o[0]) if options else None


def single_clusters(rects):
    """Try one category per bar when grouping fails. Require a common zero edge."""
    if not 3 <= len(rects) <= 256:
        return None
    choices = []
    for horizontal in (False, True):
        thickness, edge, along, end = (
            ("height", "x0", "top", "bottom")
            if horizontal
            else ("width", "bottom", "x0", "x1")
        )
        for anchor in rects:
            if not 5 <= anchor[thickness] <= 110:
                continue
            bars = sorted(
                [
                    b
                    for b in rects
                    if abs(b[edge] - anchor[edge]) < 1.5
                    and abs(b[thickness] - anchor[thickness]) < 1
                ],
                key=lambda b: b[along],
            )
            if len(bars) < 3 or any(
                b[along] - a[end] < 0.5 for a, b in zip(bars, bars[1:], strict=False)
            ):
                continue
            if max(b["width" if horizontal else "height"] for b in bars) < 25:
                continue
            choices.append((len(bars), horizontal, False, [[b] for b in bars]))
    return max(choices, key=lambda c: c[0], default=None)


def bar_caption(page, top, left, right):
    from pdfplumber.utils import extract_text

    # Use the printed title as context rather than inventing a legend.
    headings = []
    for line in page.extract_text_lines():
        if not top - 210 < line["top"] < top:
            continue
        chars = line["chars"]
        match = re.search(r"\bFigure\s+\d+[.:]\s", line["text"], re.I)
        if match:
            starts = [
                c
                for c in chars
                if c["text"] in ("F", "f") and left - 180 < c["x0"] < right
            ]
            if starts:
                headings.append(
                    (
                        line["text"][match.start() :],
                        chars[-1]["fontname"],
                        line["bottom"],
                    )
                )
        elif headings:
            text, font, bottom = headings[-1]
            if line["top"] - bottom < 6 and chars[-1]["fontname"] == font:
                suffix = extract_text(
                    [c for c in chars if c["fontname"] == font], x_tolerance=1.5
                )
                headings[-1] = (text + " " + suffix, font, line["bottom"])
    return headings[-1][0] if headings else None


def single_category(bar, words, horizontal):
    if horizontal:
        mid = (bar["top"] + bar["bottom"]) / 2
        parts = [
            w
            for w in words
            if bar["x0"] - 165 < w["x0"]
            and w["x1"] <= bar["x0"]
            and abs((w["top"] + w["bottom"]) / 2 - mid) < bar["height"] / 2
        ]
        # Follow contiguous words left from the axis. Stop at column gutters.
        nearby = []
        edge = bar["x0"]
        for w in sorted(parts, key=lambda w: -w["x1"]):
            if edge - w["x1"] > 12:
                break
            nearby.append(w)
            edge = min(edge, w["x0"])
        parts = nearby
    else:
        parts = [
            w
            for w in words
            if abs(bar_mid(w) - bar_mid(bar)) < bar["width"] * 0.55
            and 2 < w["top"] - bar["bottom"] < 24
        ]
    if not parts:
        return ""
    size = max(w["size"] for w in parts)
    parts = [w for w in parts if w["size"] >= 0.9 * size]
    first = min(w["top"] for w in parts)
    return " ".join(
        w["text"]
        for w in sorted(parts, key=lambda w: (w["top"] > first + size * 0.6, w["x0"]))
    )


def dual_axes(chars, groups):
    """Only split two contiguous color runs with two distinct printed scales."""
    if len(groups) != 2 or len(groups[0]) != len(groups[1]):
        return {}
    colors = [{b["non_stroking_color"] for b in g} for g in groups]
    if any(len(c) != 1 for c in colors) or colors[0] == colors[1]:
        return {}
    left, right = groups[0][0]["x0"], groups[-1][-1]["x1"]
    top = min(b["top"] for g in groups for b in g)
    bottom = groups[0][0]["bottom"]
    result = {}
    for i, x in enumerate((left, right)):
        side = [
            c
            for c in chars
            if not c["upright"]
            and top - 30 < c["top"] < bottom
            and 0 < (c["x0"] - x) * (1 if i else -1) < 65
        ]
        if not side or len({round(c["x0"]) for c in side}) != 1:
            return {}
        label = "".join(
            c["text"] for c in sorted(side, key=lambda c: -c["top"])
        ).strip()
        if len(label) < 3 or label in result.values():
            return {}
        result[next(iter(colors[i]))] = label
    return result


def bar_text(words):
    return " ".join(w["text"] for w in sorted(words, key=lambda w: w["x0"]))


def bar_mid(w):
    return (w["x0"] + w["x1"]) / 2


def bar_labels(rects, groups, words, horizontal, stack, inferred):
    bars = [b for g in groups for b in g]
    top = min(b["top"] for b in bars)
    right = max(b["x1"] for b in bars)
    colors = {b["non_stroking_color"] for b in bars}
    legend = {}
    if stack:
        for b in groups[-1]:
            mid = (b["top"] + b["bottom"]) / 2
            label = bar_text(
                [
                    w
                    for w in words
                    if right < w["x0"] < right + 100
                    and abs((w["top"] + w["bottom"]) / 2 - mid)
                    < min(8, b["height"] / 2)
                ]
            )
            if label:
                legend[b["non_stroking_color"]] = label
    else:
        keys = sorted(
            [
                r
                for r in rects
                if r["height"] <= 10
                and r["width"] <= 25
                and (
                    0 < top - r["bottom"] < 200
                    or (
                        horizontal
                        and right <= r["x0"] <= right + 80
                        and top <= r["top"] <= max(b["bottom"] for b in bars)
                    )
                )
                and r not in bars
            ],
            key=lambda r: r["x0"],
        )
        order = [b["non_stroking_color"] for b in groups[0]]
        ordered = (
            len(groups) >= 2
            and len(keys) == len(order) == len(colors) >= 2
            and len(set(order)) == len(order)
            and all([b["non_stroking_color"] for b in g] == order for g in groups)
            and max(k["top"] for k in keys) - min(k["top"] for k in keys) < 2
        )
        residual = []
        for i, k in enumerate(keys):
            stop = min(
                [
                    r["x0"]
                    for r in keys
                    if r["x0"] > k["x1"] and abs(r["top"] - k["top"]) < 4
                ]
                + [k["x1"] + 150]
            )
            label = bar_text(
                [
                    w
                    for w in words
                    if k["x1"] <= w["x0"] < stop and abs(w["top"] - k["top"]) < 4
                ]
            )
            swatch = k["non_stroking_color"]
            matches = [c for c in colors if math.dist(c, swatch) < 0.16]
            if not matches and ordered and label:
                residual.append((order[i], swatch, label))
                continue
            if len(matches) != 1 or not label:
                ordered = False
                continue
            color = matches[0]
            if sum(math.dist(color, r["non_stroking_color"]) < 0.16 for r in keys) != 1:
                ordered = False
                continue
            legend[color] = label
            ordered = ordered and order[i] == color
        if ordered and len(residual) == 1 and len(legend) == len(colors) - 1:
            color, swatch, label = residual[0]
            if (
                color not in legend
                and label not in legend.values()
                and color.index(max(color)) == swatch.index(max(swatch))
            ):
                legend[color] = label
                inferred.add(color)
    if len(set(legend.values())) != len(legend):
        return {}
    return legend


def bar_superscript(m, w):
    return (
        "size" in m
        and "size" in w
        and m["size"] < 0.9 * w["size"]
        and abs(m["x1"] - w["x0"]) < 2
        and 0 < w["top"] - m["top"] < 5
        and bool(re.fullmatch(r"[0-9,†‡*]+", m["text"]))
    )


def bar_reading(b, words, horizontal, stack, outer):
    candidates = []
    center = (b["top"] + b["bottom"]) / 2
    for w in words:
        if not re.fullmatch(
            r"[†‡]?[+−-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", w["text"]
        ):
            continue
        x = bar_mid(w)
        y = (w["top"] + w["bottom"]) / 2
        if horizontal:
            valid = (
                abs(y - center) < b["height"] * 0.45 and -1 <= w["x0"] - b["x1"] <= 18
            )
        elif stack:
            valid = abs(x - bar_mid(b)) < b["width"] * 0.45 and (
                b["top"] <= y < b["bottom"] or (outer and 0 < b["top"] - y < 10)
            )
        else:
            valid = abs(x - bar_mid(b)) < b["width"] * 0.65 and -2 < b["top"] - y < 14
        if valid:
            candidates.append(w)
    if len(candidates) > 1:
        candidates = [
            m for m in candidates if not any(bar_superscript(m, w) for w in candidates)
        ]
    return candidates[0] if len(candidates) == 1 else None


def bar_candidate(page, rects, cluster):
    count, horizontal, stack, groups = cluster
    clean = page.dedupe_chars()
    words = [w for w in clean.extract_words(extra_attrs=["size"]) if w["upright"]]
    raw = [w for w in clean.extract_words() if w["upright"]]
    single = all(len(g) == 1 for g in groups)
    inferred = set()
    legend = (
        {} if single else bar_labels(rects, groups, words, horizontal, stack, inferred)
    )
    axes = (
        dual_axes(clean.chars, groups)
        if not (legend or single or stack or horizontal)
        else {}
    )
    bars = [b for g in groups for b in g]
    left = min(b["x0"] for b in bars)
    right = max(b["x1"] for b in bars)
    top = min(b["top"] for b in bars)
    bottom = max(b["bottom"] for b in bars)
    if horizontal:
        unit = bar_text(
            [
                w
                for w in words
                if not w["text"].isdigit()
                and left < w["x0"] < right
                and 20 < w["top"] - bottom < 50
            ]
        )
    else:
        rotated = [
            c
            for c in clean.chars
            if not c["upright"]
            and left - 65 < c["x0"] < left
            and top - 95 < c["top"] < bottom
        ]
        unit = "".join(
            c["text"] for c in sorted(rotated, key=lambda c: -c["top"])
        ).strip()
    caption = bar_caption(clean, top, left, right)
    if horizontal and (single or legend):
        axis = [
            w
            for w in words
            if w["x0"] > left
            and 20 < w["top"] - bottom < 45
            and any(c.isalpha() for c in w["text"])
        ]
        if axis:
            y = max(w["top"] for w in axis)
            unit = bar_text(
                [w for w in words if w["x0"] > left and abs(w["top"] - y) < 2]
            )
    if axes:
        unit = None
    elif not (legend or single):
        unit = ""
    retry_words = None
    readings = []
    for g in groups:
        if horizontal:
            category = [
                w
                for w in words
                if left - 85 < w["x0"] < left
                and g[0]["top"] < w["top"] < g[-1]["bottom"]
            ]
        else:
            category = [
                w
                for w in words
                if g[0]["x0"] - 10 <= bar_mid(w) <= g[-1]["x1"] + 9
                and 2 < w["top"] - bottom < 16
            ]
        category = bar_text([w for w in category if w["size"] >= 7])
        if not (legend or single or axes):
            category = ""
        for b in g:
            color = b["non_stroking_color"]
            series = legend.get(color)
            if single or axes:
                category = single_category(b, words, horizontal)
                series = axes.get(color) if axes else caption
            w = bar_reading(b, words, horizontal, stack, b is g[-1])
            retried = w is None
            if retried:
                if retry_words is None:
                    retry_words = [
                        v
                        for v in clean.extract_words(
                            extra_attrs=["size"], x_tolerance=0.4
                        )
                        if v["upright"]
                    ]
                w = bar_reading(b, retry_words, horizontal, stack, b is g[-1])
            if horizontal and w and re.fullmatch(r"[+−-]?\d+", w["text"]):
                # A separate fractional suffix must share baseline and font size.
                tails = [
                    v
                    for v in words
                    if 0 <= v["x0"] - w["x1"] < 3
                    and abs(v["top"] - w["top"]) < 0.5
                    and v["size"] == w["size"]
                    and re.fullmatch(r"\.\d+", v["text"])
                ]
                if len(tails) == 1:
                    w = dict(w, text=w["text"] + tails[0]["text"], x1=tails[0]["x1"])
            original = bar_reading(b, raw, horizontal, stack, b is g[-1])
            value = w["text"] if w else None
            markers = []
            if w:
                markers = [m["text"] for m in words if bar_superscript(m, w)]
                if value.startswith(("†", "‡")):
                    markers.append(value[0])
                    value = value[1:]
            readings.append(
                {
                    "category": category,
                    "series": series,
                    "unit": axes.get(color, unit),
                    "value": value,
                    "markers": markers,
                    "retried": retried,
                    "raw": original["text"] if original else None,
                    "color": color,
                    "bar": [b[k] for k in ("x0", "top", "x1", "bottom")],
                    "label": [w[k] for k in ("x0", "top", "x1", "bottom")]
                    if w
                    else None,
                }
            )
    # Preserve both readings. Never infer a missing value from a percentage total.
    for row in readings:
        row["issues"] = []
        if row["color"] in inferred:
            row["issues"].append("legend inferred by order")
        if row["label"] and sum(v["label"] == row["label"] for v in readings) > 1:
            row["issues"].append("shared label")
            row["value"] = None
        if row["raw"] != row["value"]:
            row["issues"].append("text disagreement")
        if row["value"] is None:
            row["issues"].append("missing or ambiguous number")
        elif (row["unit"] or "").lower() == "percent" and not 0 <= float(
            row["value"].replace(",", "").replace("−", "-")
        ) <= 100:
            row["issues"].append("check percentage range")
        if not all((row["series"], row["category"], row["unit"])):
            row["issues"].append("missing association")
    shape = "horizontal" if horizontal else "stacked" if stack else "grouped"
    if single:
        shape = (
            "single"
            if len({b["non_stroking_color"] for b in bars}) == 1
            else "category-colored"
        )
    if axes:
        shape = "dual-axis"
    return {
        "type": shape,
        "caption": caption,
        "orientation": "horizontal" if horizontal else "vertical",
        "unit": unit,
        "bars": count,
        "readings": readings,
        "bounds": [left, top, right, bottom],
    }


def vector_bars(page, blocks, events, warnings):
    start = time.monotonic()
    rects = bar_rects(page)
    cluster = bar_clusters(rects) or single_clusters(
        bar_rects(page, include_neutral=True)
    )
    if cluster is None:
        if len(rects) >= 4:
            warnings.append("unresolved colored rectangles, check chart coverage")
        return
    if len(page.chars) > 20000:
        warnings.append("dense vector page, review bar labels")
        return
    # Repeated colors within each group can encode sections of one series.
    _, horizontal, _, groups = cluster
    if horizontal and all(
        len({b["non_stroking_color"] for b in g}) == 1 for g in groups
    ):
        cluster = single_clusters(bar_rects(page, include_neutral=True)) or cluster
    chart = bar_candidate(page, rects, cluster)
    rows = chart["readings"]
    if chart["type"] in ("single", "category-colored") and (
        not chart["caption"]
        or sum(bool(r["value"] and r["category"]) for r in rows) < len(rows) * 0.6
    ):
        warnings.append("unresolved possible single-series chart")
        return
    conflicts = sum(r["raw"] != r["value"] for r in rows)
    missing = sum(not all((r["category"], r["series"], r["value"])) for r in rows)
    keys = [(r["category"], r["series"]) for r in rows]
    if len(set(keys)) != len(keys) or len({k[0] for k in keys}) * len(
        {k[1] for k in keys}
    ) != len(keys):
        warnings.append("ambiguous or incomplete bar series grid")
    if any(r["issues"] for r in rows):
        warnings.append("incomplete or conflicting bar labels, review source")
    x, y, _, _ = page.bbox
    left, t, r, b = chart["bounds"]
    if not (x <= left < r <= page.bbox[2] and y <= t < b <= page.bbox[3]):
        warnings.append("bar bounds outside page, review source")
        return
    provider = "vector bars"
    blocks.append(
        {
            "kind": "chart",
            "method": "specialist",
            "provider": provider,
            "review": True,
            "decision": len(events),
            "confidence": None,
            "bbox": [
                (left - x) / page.width,
                (t - y) / page.height,
                (r - x) / page.width,
                (b - y) / page.height,
            ],
            "content": json.dumps(chart, allow_nan=False),
        }
    )
    events.append(
        {
            "task": "chart",
            "reason": "repeated colored rectangles",
            "region": chart["bounds"],
            "status": "candidate",
            "outputs": 1,
            "provider": provider,
            "incomplete": missing,
            "conflicts": conflicts,
            "seconds": time.monotonic() - start,
        }
    )


def page_inventory(page, blocks):
    """Spatial omission hints only. A covered center does not prove transcription."""
    x, y, _, _ = page.bbox
    cells = {}

    def cell(value):
        return min(31, max(0, int(value * 32)))

    for b in blocks:
        left, top, right, bottom = b["bbox"]
        for col in range(cell(left), cell(right) + 1):
            for row in range(cell(top), cell(bottom) + 1):
                cells.setdefault((col, row), []).append(b)
    inventory = {}
    for name, objects, kinds in (
        ("glyphs", page.chars, {"text", "table", "equation", "chart"}),
        ("images", page.images, {"figure", "chart", "table"}),
        (
            "vectors",
            page.rects + page.lines + page.curves,
            {"table", "chart", "figure", "equation"},
        ),
    ):
        total = missed = 0
        examples = []
        for obj in objects:
            if name == "glyphs" and not obj["text"].strip():
                continue
            box = [obj[k] for k in ("x0", "top", "x1", "bottom")]
            u = ((box[0] + box[2]) / 2 - x) / page.width
            v = ((box[1] + box[3]) / 2 - y) / page.height
            total += 1
            if not any(
                b["kind"] in kinds and left <= u <= right and top <= v <= bottom
                for b in cells.get((cell(u), cell(v)), [])
                for left, top, right, bottom in [b["bbox"]]
            ):
                missed += 1
                if len(examples) < 8:
                    examples.append(box)
        inventory[name] = {"total": total, "outside": missed, "examples": examples}
    return inventory
