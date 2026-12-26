"""Review-only financial grids. Preserve page block indices for every cell."""

import re
import subprocess
import time
from bisect import bisect_right
from statistics import median

_AMOUNT = re.compile(r"\(?[+−-]?[$£€¥]?\d[\d,.]*%?\)?")


def _cell(ids, blocks):
    value = " ".join(blocks[i]["content"].strip() for i in ids)
    compact = value.replace(" ", "")
    # Join detached money signs but never fuse two independent numbers.
    if _AMOUNT.fullmatch(compact) and not re.search(r"\d\s+\d", value):
        return compact
    return value


def _dividers(image, box):
    """Use long, thin vertical rules even when horizontal rules are absent."""
    from PIL import Image

    x, y, r, b = box
    left_edge, t, right, bottom = (
        round(x * image.width),
        round(y * image.height),
        round(r * image.width),
        round(b * image.height),
    )
    if right - left_edge < 20 or bottom - t < 20:
        return []
    mask = (
        image.crop((left_edge, t, right, bottom))
        .convert("L")
        .point(lambda p: int(p >= 150))
        .transpose(Image.Transpose.TRANSPOSE)
    )
    data = mask.tobytes()
    bands = []
    for i in range(mask.height):
        if data[i * mask.width : (i + 1) * mask.width].count(0) < 0.48 * mask.width:
            continue
        if bands and i == bands[-1][1]:
            bands[-1][1] += 1
        else:
            bands.append([i, i + 1])
    cuts = [
        (left_edge + (a + b) / 2) / image.width
        for a, b in bands
        if b - a <= 6 and a > 5 and b < mask.height - 5
    ]
    if 2 <= len(cuts) <= 30 and all(
        b - a > 10 / image.width for a, b in zip(cuts, cuts[1:], strict=False)
    ):
        return cuts
    return []


def _lines(blocks, ids, h, step):
    rows = []
    for i in sorted(ids, key=lambda i: sum(blocks[i]["bbox"][1::2])):
        _, y, _, b = blocks[i]["bbox"]
        center = (y + b) / 2
        if not rows or center - rows[-1][0] > 0.55 * h:
            rows.append((center, []))
        rows[-1][1].append(i)
    for cy, row in rows:
        groups = []
        for i in sorted(row, key=lambda i: blocks[i]["bbox"][0]):
            x, _, r, _ = blocks[i]["bbox"]
            if groups and x - groups[-1][1] < step:
                groups[-1][1] = max(groups[-1][1], r)
                groups[-1][2].append(i)
            else:
                groups.append([x, r, [i]])
        yield cy, groups


def _columns(body, blocks, step):
    # Amounts tend to share right edges. Demand repeated evidence per column.
    points = sorted(
        (r, n, left_edge)
        for n, (_, row) in enumerate(body)
        for left_edge, r, ids in row[1:]
        if _AMOUNT.fullmatch(_cell(ids, blocks))
        or _cell(ids, blocks) in {"=", "+", "×", "÷"}
    )
    clusters = []
    for p in points:
        if not clusters or p[0] - clusters[-1][0][0] > 1.45 * step:
            clusters.append([])
        clusters[-1].append(p)
    cols = [
        (min(p[2] for p in group), median(p[0] for p in group))
        for group in clusters
        if len({p[1] for p in group}) >= 2
    ]
    if not cols:
        return []
    left = cols[0][0]
    labels = [
        r
        for _, row in body
        for _, r, ids in row
        if r < left - step and re.search(r"\w", _cell(ids, blocks))
    ]
    if len(labels) < 2:
        return []
    return [
        (max(labels) + left) / 2,
        *[(a[1] + b[0]) / 2 for a, b in zip(cols, cols[1:], strict=False)],
    ]


def _rebuild(lines, blocks, box, cuts, step):
    numeric = [
        n
        for n, (_, row) in enumerate(lines)
        if len(row) >= 2
        and any(_AMOUNT.fullmatch(_cell(ids, blocks)) for _, _, ids in row)
    ]
    if len(numeric) < 2 or len(lines) < 3:
        return None
    first = numeric[0]
    while first and (
        len(lines[first - 1][1]) == 1
        or _cell(lines[first - 1][1][-1][2], blocks) in ("?", "~")
    ):
        if lines[first - 1][1][0][0] > box[0] + 2 * step:
            break
        first -= 1
    body = lines[first:]
    if not cuts:
        cuts = _columns(body, blocks, step)
    if not cuts or len(cuts) > 30 or cuts != sorted(set(cuts)):
        return None
    edges = [box[0], *cuts, box[2]]

    def align(row):
        cells = [[] for _ in edges[1:]]
        for _, _, ids in row:
            for i in ids:
                if blocks[i]["content"].strip() in ("|", "_"):
                    continue
                x, _, r, _ = blocks[i]["bbox"]
                cells[bisect_right(cuts, (x + r) / 2)].append(i)
        return cells

    # Ignore rows made entirely of rule fragments, never an unknown value.
    grid = [cells for _, row in body if any(cells := align(row))]
    # Aligned chart ticks above axis captions can look like two financial
    # rows. Require a majority of body rows with a distinct value cell.
    populated = sum(
        sum(map(bool, row)) >= 2
        and any(_AMOUNT.fullmatch(_cell(ids, blocks)) for ids in row[1:])
        for row in grid
    )
    if populated < 2 or 2 * populated <= len(grid):
        return None
    header = [[] for _ in edges[1:]]
    spans = []
    for _, row in reversed(lines[:first]):
        cells = align(row)
        if any(header) and len(row) == 1:
            left_edge, r, ids = row[0]
            internal = [j for j, x in enumerate(cuts) if left_edge < x < r]
            if internal:
                a, b = internal[0], internal[-1] + 2
                # Expand a centered group title to adjacent narrow children.
                options = [
                    (abs(edges[i] + edges[j] - left_edge - r), i, j)
                    for i in range(a + 1)
                    for j in range(b, len(edges))
                    if (i or j < len(edges) - 1)
                ]
                if options:
                    delta, i, j = min(options)
                    if delta < step and any(header[i:j]):
                        spans.append(
                            {
                                "text": _cell(ids, blocks),
                                "columns": list(range(i, j)),
                                "sources": ids,
                            }
                        )
            break
        if sum(map(bool, cells)) < 2 and len(row) == 1 and row[0][0] < cuts[0]:
            break
        header = [a + b for a, b in zip(cells, header, strict=True)]
    if any(header):
        grid.insert(0, header)
    paths = [
        [s["text"] for s in spans if j in s["columns"]]
        + ([_cell(ids, blocks)] if ids else [])
        for j, ids in enumerate(header)
    ]
    result = {
        "content": [[_cell(ids, blocks) for ids in row] for row in grid],
        "cell_sources": grid,
        "header_paths": paths,
        "column_edges": edges,
        "spans": spans,
    }
    if len(spans) == 1:
        result["merged_header"] = {k: spans[0][k] for k in ("text", "columns")}
    return result


def reconstruct(blocks, box, render, aspect):
    x, y, r, b = box
    ids = [
        i
        for i, v in enumerate(blocks)
        if v["kind"] == "text"
        and v.get("method") == "specialist"
        and x < (v["bbox"][0] + v["bbox"][2]) / 2 < r
        and y < (v["bbox"][1] + v["bbox"][3]) / 2 < b
    ]
    if not 6 <= len(ids) <= 1200:
        return
    h = median(blocks[i]["bbox"][3] - blocks[i]["bbox"][1] for i in ids)
    step = h * aspect
    parts = []
    for cy, row in _lines(blocks, ids, h, step):
        # Widely spaced equation rows can still share an aligned equality column.
        def equal_positions(groups):
            return [a for a, _, indices in groups if _cell(indices, blocks) == "="]

        linked = parts and any(
            abs(a - b) < step
            for a in equal_positions(row)
            for b in equal_positions(parts[-1][-1][1])
        )
        if not parts or cy - parts[-1][-1][0] > (5 if linked else 3) * h:
            parts.append([])
        parts[-1].append((cy, row))
    for lines in parts:
        region = box
        if len(parts) > 1:
            region = [x, max(y, lines[0][0] - h), r, min(b, lines[-1][0] + h)]
        cuts = (
            _dividers(render(), region)
            if any(len(row) >= 5 for _, row in lines)
            else []
        )
        data = _rebuild(lines, blocks, region, cuts, step)
        if data:
            yield {"bbox": region, **data}


def _retry_right(blocks, box, render, retry, aspect, events, warnings):
    """Retry a visibly empty right column only on repeated left-aligned lines."""
    x, y, r, b = box
    words = [
        v["bbox"]
        for v in blocks
        if v["kind"] == "text"
        and v.get("provider") == "tesseract"
        and x < (v["bbox"][0] + v["bbox"][2]) / 2 < r
        and y < (v["bbox"][1] + v["bbox"][3]) / 2 < b
    ]
    if not 6 <= len(words) <= 500:
        return []
    edge = max(w[2] for w in words)
    h = median(w[3] - w[1] for w in words)
    if (
        edge > x + 0.78 * (r - x)
        or sum(w[0] < x + 0.1 * (r - x) for w in words) < 4
        or b - y < 4 * h
    ):
        return []
    image = render()
    left_edge, t, right, bottom = [
        round(v * d) for v, d in zip(box, image.size * 2, strict=True)
    ]
    if right <= left_edge or bottom <= t:
        return []
    start = time.monotonic()
    event = {
        "task": "ocr",
        "reason": "check empty right column with PSM 6",
        "antialias": True,
        "provider": "tesseract",
        "outputs": 0,
        "status": "no new result",
    }
    extra = []
    try:
        for _, (a, c, d, e), text, score in retry(
            image.crop((left_edge, t, right, bottom))
        ):
            if (left_edge + a) / image.width <= edge or not re.fullmatch(
                r"[+−($£€¥0-9,.%)-]+", text
            ):
                continue
            extra.append(
                {
                    "kind": "text",
                    "method": "specialist",
                    "review": True,
                    "provider": "tesseract",
                    "decision": len(events),
                    "confidence": score,
                    "content": text,
                    "bbox": [
                        (left_edge + a) / image.width,
                        (t + c) / image.height,
                        (left_edge + d) / image.width,
                        (t + e) / image.height,
                    ],
                }
            )
    except (subprocess.SubprocessError, OSError):
        warnings.append("right column retry failed")
        extra = []
        event["status"] = "failed"
    proposals = list(reconstruct(blocks + extra, box, render, aspect)) if extra else []
    if proposals:
        blocks.extend(extra)
        event.update(outputs=len(extra), status="candidate")
    event["seconds"] = time.monotonic() - start
    events.append(event)
    return proposals


def _financial(text):
    """A malformed or unbalanced sign needs review, never silent repair."""
    if text.startswith("(") and text.endswith(")"):
        text = text[1:-1]
        if text.startswith(("+", "-", "−")):
            return False
    return bool(
        re.fullmatch(r"[+−-]?[$£€¥]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?", text)
    )


def _issues(grid):
    rows = grid["content"]
    headers = grid["header_paths"]
    body = rows[1:] if any(headers) else rows
    result = []
    if any(
        re.search(r"\d", cell)
        and not _financial(cell)
        and not re.search(r"[a-zA-Z]", cell)
        for row in body
        for cell in row[1:]
    ):
        result.append("malformed amount")
    if any(headers):
        if headers[0] and any(len(" ".join(path).split()) >= 3 for path in headers[1:]):
            result.append("possible merged column labels")
        for col, path in enumerate(headers[1:], 1):
            if not path:
                continue
            filled = sum(bool(r[col]) for r in body)
            if not filled or (len(body) >= 4 and len(body) / 2 < filled < len(body)):
                result.append("incomplete column")
                break
    return result


def _chart_like(grid):
    rows = grid["content"][int(any(grid["header_paths"])) :]
    # Axis tick runs lack repeated row names or complete equation rows.
    labels = sum(
        bool(re.search(r"[^\W\d_]{2}", r[0])) and any(map(_financial, r[1:]))
        for r in rows
    )
    equations = sum("=" in r and _financial(r[0]) for r in rows)
    ticks = any(len(re.findall(r"\d+", r[0])) >= 3 for r in rows)
    axis = any(re.search(r"\w+\s*\([^()]+\)$", r[0]) and not any(r[1:]) for r in rows)
    return labels < 2 and equations < 2 and (ticks or axis)


def _compatible(old, new):
    """Don't trade a recognized amount for higher apparent coverage."""
    if len(old) != len(new) or len(new[0]) < len(old[0]):
        return False
    for before, after in zip(old, new, strict=True):
        if len(before) == len(after):
            if any(
                _financial(a) and a != b for a, b in zip(before, after, strict=True)
            ):
                return False
        else:
            remaining = iter(after)
            if any(_financial(a) and a not in remaining for a in before):
                return False
    return True


def _value_count(rows):
    return sum(_financial(cell) for row in rows for cell in row[1:])


def _retry_grid(
    blocks, box, render, aspect, events, warnings, old, issues, retry, checker
):
    """Resegment a crop, keeping the previous evidence and rejected hypotheses."""
    x, y, r, b = box
    image = render()
    left, top, right, bottom = [
        round(v * d) for v, d in zip(box, image.size * 2, strict=True)
    ]
    if right <= left or bottom <= top:
        return old
    crop = image.crop((left, top, right, bottom))
    options = [("tesseract", retry)]
    if checker:
        options.append((checker.adapters["table_check"][0], None))
    best = old
    for provider, reader in options:
        start = time.monotonic()
        event = {
            "task": "ocr",
            "provider": provider,
            "reason": ", ".join(issues),
            "segmentation": "PSM 6" if reader else "mobile OCR",
            "antialias": True,
            "outputs": 0,
            "status": "no new result",
            "prior_grid": best["content"],
        }
        index = len(events)
        events.append(event)
        try:
            result = reader(crop) if reader else checker.run("table_check", crop, event)
            words = []
            for _, (a, c, d, e), text, score in result:
                if not text.strip() or not (
                    0 <= a < d <= crop.width and 0 <= c < e <= crop.height
                ):
                    continue
                words.append(
                    {
                        "kind": "text",
                        "method": "specialist",
                        "review": True,
                        "provider": provider,
                        "decision": index,
                        "confidence": score,
                        "content": text,
                        "bbox": [
                            (left + a) / image.width,
                            (top + c) / image.height,
                            (left + d) / image.width,
                            (top + e) / image.height,
                        ],
                    }
                )
            proposals = list(reconstruct(words, box, render, aspect))
            event["alternatives"] = [
                [row.copy() for row in v["content"]] for v in proposals
            ]
            if len(proposals) != 1 or _chart_like(proposals[0]):
                continue
            candidate = proposals[0]
            prior = best["content"]
            fresh = candidate["content"]

            # A column split may restore spaces, but cannot change the
            # sequence of column names or erase a merged heading.
            def titles(table):
                if not any(table["header_paths"]):
                    return ""
                return "".join("".join(table["content"][0]).split())

            event["conflict"] = (
                not _compatible(prior, fresh)
                or titles(best) != titles(candidate)
                or best.get("merged_header") != candidate.get("merged_header")
            )
            event["differences"] = [
                [i, j, a, b]
                for i, (u, v) in enumerate(zip(prior, fresh, strict=False))
                for j, (a, b) in enumerate(zip(u, v, strict=False))
                if a != b
            ]
            if event["conflict"] or _value_count(fresh) <= _value_count(prior):
                continue
            # Reuse original source IDs for unchanged cells. Only publish
            # additional tokens when the chosen grid really needs them.
            mapping = {}

            def link(ids, mapping=mapping, words=words):
                for i in ids:
                    if i not in mapping:
                        mapping[i] = len(blocks)
                        blocks.append(words[i])
                return [mapping[i] for i in ids]

            for i, row in enumerate(candidate["cell_sources"]):
                used = set()
                for j, ids in enumerate(row):
                    # Keep existing row names. Column recovery must not
                    # introduce OCR artifacts into a known label.
                    if (
                        j == 0
                        and (i > 0 or not any(best["header_paths"]))
                        and prior[i][0]
                        and not _financial(prior[i][0])
                    ):
                        fresh[i][0] = prior[i][0]
                    match = next(
                        (
                            k
                            for k, value in enumerate(prior[i])
                            if k not in used
                            and value == fresh[i][j]
                            and (k == j or len(row) > len(prior[i]))
                        ),
                        None,
                    )
                    if match is not None:
                        used.add(match)
                        row[j] = best["cell_sources"][i][match]
                    else:
                        row[j] = link(ids)
            for span in candidate["spans"]:
                span["sources"] = link(span["sources"])
            event.update(status="candidate", outputs=len(mapping))
            best = candidate
        except (
            subprocess.SubprocessError,
            OSError,
            RuntimeError,
            ValueError,
            ImportError,
        ) as error:
            event.update(status="failed", error=type(error).__name__)
            warnings.append("table verification failed")
        finally:
            event["seconds"] = time.monotonic() - start
    return best


def geometry_tables(
    page, blocks, events, render, retry=None, warnings=None, smooth=None, checker=None
):
    x, y, _, _ = page.bbox
    retries = 0
    smooth = smooth or render
    for figure in [v for v in blocks if v["kind"] == "figure"]:
        box = figure["bbox"]
        if any(
            v["kind"] in ("table", "chart") and _grid_overlap(v["bbox"], box)
            for v in blocks
        ):
            continue
        start = time.monotonic()
        aspect = page.height / page.width
        grids = list(reconstruct(blocks, box, render, aspect))
        if not grids and retry and warnings is not None and retries < 3:
            before = len(events)
            grids = _retry_right(blocks, box, smooth, retry, aspect, events, warnings)
            if len(events) > before:
                retries += 1
                start = time.monotonic()
                events[-1]["region"] = [
                    x + box[0] * page.width,
                    y + box[1] * page.height,
                    x + box[2] * page.width,
                    y + box[3] * page.height,
                ]
        for data in grids:
            if _chart_like(data):
                continue
            issues = _issues(data)
            if issues and retry and retries < 3 and warnings is not None:
                before = len(events)
                data = _retry_grid(
                    blocks,
                    data["bbox"],
                    smooth,
                    aspect,
                    events,
                    warnings,
                    data,
                    issues,
                    retry,
                    checker,
                )
                retries += 1
                for event in events[before:]:
                    a, c, d, e = data["bbox"]
                    event["region"] = [
                        x + a * page.width,
                        y + c * page.height,
                        x + d * page.width,
                        y + e * page.height,
                    ]
                start = time.monotonic()
            data["validation"] = _issues(data)
            left_edge, t, r, b = data["bbox"]
            provider = "ocr-geometry-v2"
            blocks.append(
                {
                    **data,
                    "kind": "table",
                    "method": "specialist",
                    "provider": provider,
                    "review": True,
                    "confidence": None,
                    "decision": len(events),
                }
            )
            events.append(
                {
                    "task": "table",
                    "reason": "aligned OCR amounts in embedded image",
                    "region": [
                        x + left_edge * page.width,
                        y + t * page.height,
                        x + r * page.width,
                        y + b * page.height,
                    ],
                    "status": "candidate",
                    "provider": provider,
                    "outputs": 1,
                    "seconds": time.monotonic() - start,
                }
            )
            start = time.monotonic()


def _grid_overlap(a, b):
    shared = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0, min(a[3], b[3]) - max(a[1], b[1])
    )
    return shared > 0.5 * min((x[2] - x[0]) * (x[3] - x[1]) for x in (a, b))
