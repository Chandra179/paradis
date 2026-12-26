"""Review-only recovery for a collapsed PDF body under ruled year headers."""

import re
import time
from statistics import median

_YEAR = re.compile(r"(?:19|20)\d{2}")
_VALUE = re.compile(
    r"(?:[+−-]?[$€£¥]?|\([$€£¥]?)(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\)?%?"
)
_SCALE = re.compile(r"\bin\s+(thousands|millions|billions)\b", re.I)


def _year_band(table, values):
    """Require one year band followed by one physically merged multiline cell."""
    if len(values) < 2 or not values[-1] or len(values) != len(table.rows):
        return None
    body = values[-1]
    if sum(bool(v) for v in body) != 1 or not body[0] or len(body[0].splitlines()) < 4:
        return None
    header = values[-2]
    years = [
        (j, v.strip()) for j, v in enumerate(header) if v and _YEAR.fullmatch(v.strip())
    ]
    if len(years) < 2 or len({v for _, v in years}) != len(years):
        return None
    if [j for j, _ in years] != list(
        range(len(header) - len(years), len(header))
    ) or not years[0][0]:
        return None
    cells = [table.rows[-2].cells[j] for j, _ in years]
    if any(c is None for c in cells):
        return None
    if any(abs(a[2] - b[0]) > 1 for a, b in zip(cells, cells[1:], strict=False)):
        return None
    merged = table.rows[-1].cells[0]
    if not merged or merged[0] > cells[0][0] or merged[2] < cells[-1][2] - 1:
        return None
    return [v for _, v in years], cells, merged


def _amount(text):
    if len(text) > 1 and text[0] in "$€£¥" and text[1] == "(":
        text = text[1] + text[0] + text[2:]
    return bool(_VALUE.fullmatch(text)) and text.startswith("(") == text.rstrip(
        "%"
    ).endswith(")")


def _native_candidate(words, band, title):
    years, cells, body = band
    if not 6 <= len(words) <= 10000:
        return None
    heights = [w["bottom"] - w["top"] for w in words]
    tolerance = median(heights) * 0.45
    lines = []
    for word in sorted(words, key=lambda w: w["top"] + w["bottom"]):
        center = (word["top"] + word["bottom"]) / 2
        if not lines or center - lines[-1][0] > tolerance:
            lines.append((center, []))
        lines[-1][1].append(word)
    rows = [["", *years]]
    evidence = [
        [
            [],
            *[[{"text": v, "box": list(c)}] for v, c in zip(years, cells, strict=True)],
        ]
    ]
    validation = []
    counts = [0] * len(years)
    markers = [set() for _ in years]
    for _, line in lines:
        sources = [[] for _ in rows[0]]
        for w in sorted(line, key=lambda w: w["x0"]):
            mid = (w["x0"] + w["x1"]) / 2
            col = next((j for j, c in enumerate(cells, 1) if c[0] <= mid < c[2]), 0)
            if col and (
                w["x0"] < cells[col - 1][0] - 1 or w["x1"] > cells[col - 1][2] + 1
            ):
                return None
            sources[col].append(
                {
                    "text": w["text"],
                    "box": [w[k] for k in ("x0", "top", "x1", "bottom")],
                }
            )
        row = [" ".join(w["text"] for w in group) for group in sources]
        for j, value in enumerate(row[1:]):
            if not value:
                continue
            # A printed dash is neither a recovered zero nor a negative sign.
            if re.fullmatch(r"[$€£¥]?\s*[—–-]", value):
                row[j + 1] = value.replace(" ", "")
                validation.append(
                    {"row": len(rows), "column": j + 1, "issue": "printed dash"}
                )
                continue
            # Join detached signs only. Two numbers in one cell are ambiguous.
            compact = value.replace(" ", "")
            if re.search(r"\d\s+\d", value) or not _amount(compact):
                return None
            if not row[0]:
                return None
            row[j + 1] = compact
            counts[j] += 1
            markers[j].update(re.findall(r"[$€£¥]", compact))
        if not any(row[1:]):
            validation.append({"row": len(rows), "issue": "heading or wrapped label"})
        rows.append(row)
        evidence.append(sources)
    if min(counts) < 3:
        return None
    units = {s.lower() for s in _SCALE.findall(title)}
    columns = []
    for year, signs in zip(years, markers, strict=True):
        columns.append(
            {
                "year": year,
                "currency_symbol": next(iter(signs)) if len(signs) == 1 else None,
                "scale": next(iter(units)) if len(units) == 1 else None,
            }
        )
    return {
        "content": rows,
        "word_sources": evidence,
        "financial_columns": columns,
        "validation": validation,
        "body_box": list(body),
    }


def recover_native_rows(page, tables, blocks, events):
    x, y, _, _ = page.bbox
    for table, values in tables:
        band = _year_band(table, values)
        if not band:
            continue
        start = time.monotonic()
        left, top, right, bottom = table.bbox
        norm = [
            (left - x) / page.width,
            (top - y) / page.height,
            (right - x) / page.width,
            (bottom - y) / page.height,
        ]
        block = next(
            (
                b
                for b in blocks
                if b["kind"] == "table"
                and b["method"] == "native"
                and b["bbox"] == norm
                and b["content"] == values
            ),
            None,
        )
        if not block:
            continue
        title = " ".join(v for row in values[:-2] for v in row if v)
        words = page.crop(band[2], strict=False).extract_words()
        proposal = _native_candidate(words, band, title)
        event = {
            "task": "table",
            "reason": "multiline body below distinct year columns",
            "region": list(table.bbox),
            "provider": "native-word-rows-v1",
            "status": "native retained",
            "outputs": 0,
            "seconds": time.monotonic() - start,
        }
        if proposal:
            event.update(status="candidate", outputs=1, prior_grid=values)
            block.update(
                **proposal,
                method="specialist",
                provider=event["provider"],
                decision=len(events),
                review=True,
                confidence=None,
                title=title,
            )
        events.append(event)
