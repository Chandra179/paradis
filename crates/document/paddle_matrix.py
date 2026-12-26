"""Score the pinned OpenStax layout and recognition sweep independently."""

import argparse
import hashlib
import json
import math
from pathlib import Path
from zipfile import ZipFile

import pdfplumber
from formula_trial import recognition
from PIL import Image
from reference import POLICY, require
from score import area, intersection, iou

DPI = (144, 216, 300, 400)
PAGES = (696, 777, 779)
LAYOUT = ("PP-DocLayout_plus-L", "PP-DocLayoutV4")
FORMULA = ("PP-FormulaNet_plus-S", "PP-FormulaNet_plus-M", "PP-FormulaNet_plus-L")
TEXT = ("PP-OCRv5_mobile_rec", "PP-OCRv5_server_rec")
# Horizontal corrections from the previous source-context audit, at 216 dpi.
EXTENTS = {
    "779-4": (48, 0),
    "779-5": (48, 0),
    "6-3": (0, 40),
    "6-4": (0, 26),
    "6-5": (0, 26),
    "8-11": (14, 0),
    "9-12": (36, 0),
    "9-14": (0, 174),
}
MONEY = {"696-manual", "701-manual"}


def targets(audit):
    with ZipFile(audit / "blind-review.zip") as archive:
        rows = json.loads(archive.read("readings.json"))
    prior = json.loads((audit / "records.json").read_text())
    labels = {
        r["key"]: r.get("source_reference", r["reference"])
        for r in prior["reserve"] + prior["fresh"]
    }
    result = {}
    for row in rows:
        key = row["key"]
        if key in ("9-13", "9-14"):
            # Combined pair and duplicate fragment, already covered individually.
            continue
        if row["page"] in PAGES:
            x, y, r, b = row["box"]
            left, right = EXTENTS.get(key, (0, 0))
            result.setdefault(row["page"], {})[key] = [x - left, y, r + right, b]
    require(sum(map(len, result.values())) == 15, "incomplete layout reference")
    return result, {k: labels[k] for k in sorted(MONEY | EXTENTS.keys())}


def load(path, model, expected, mkl):
    rows = {}
    for line in path.read_text().splitlines():
        row = json.loads(line)
        params = row.get("params", {})
        key = (row["dpi"], row["key"], params.get("layout_nms", False))
        require(
            key not in rows and row["model"] == model and row.get("mkl", False) == mkl,
            "duplicate or incorrect arm",
        )
        require(math.isfinite(row["seconds"]) and row["seconds"] > 0, "invalid timing")
        if model in LAYOUT:
            require(params["threshold"] == 0.25, "wrong detection floor")
        rows[key] = row
    require(set(rows) == expected, f"incomplete matrix for {path}")
    return rows


def match_page(targets, boxes):
    # Each prediction and source region may be counted at most once.
    pairs = sorted(
        (
            (iou(ref, box), key, j)
            for key, ref in targets.items()
            for j, box in enumerate(boxes)
        ),
        reverse=True,
    )
    matched = {}
    used = set()
    for overlap, key, j in pairs:
        if overlap < POLICY["minimum_region_iou"]:
            break
        if key in matched or j in used:
            continue
        used.add(j)
        fraction = intersection(targets[key], boxes[j]) / area(targets[key])
        matched[key] = {
            "iou": round(overlap, 4),
            "coverage": round(fraction, 4),
            "box": boxes[j],
        }
    return matched


def source_rasters(books):
    """Compare all routes on the same source raster, including split displays."""
    masks = {}
    hashes = {}
    for page in PAGES:
        book = (
            "principles-financial-accounting"
            if page == 696
            else "university-physics-volume-1"
        )
        with pdfplumber.open(books / f"{book}.pdf") as pdf:
            for dpi in DPI:
                im = (
                    pdf.pages[page - 1].to_image(resolution=dpi).original.convert("RGB")
                )
                hashes[dpi, page] = (
                    list(im.size),
                    hashlib.sha256(im.tobytes()).hexdigest(),
                )
                if dpi == 216:
                    masks[page] = im.convert("L").point(lambda x: 255 if x < 128 else 0)
    return masks, hashes


def ink_metrics(mask, targets, boxes):
    """Coverage from all detected regions, including separate lines of a display."""
    coverage = {}
    for key, (x, y, r, b) in targets.items():
        remaining = mask.crop((x, y, r, b))
        source = remaining.histogram()[255]
        require(source > 0, "empty source")
        for left, top, right, bottom in boxes:
            if intersection((x, y, r, b), (left, top, right, bottom)):
                remaining.paste(
                    0,
                    (
                        math.floor(left) - x,
                        math.floor(top) - y,
                        math.ceil(right) - x,
                        math.ceil(bottom) - y,
                    ),
                )
        coverage[key] = round(1 - remaining.histogram()[255] / source, 5)
    return coverage


def extra_ink(mask, target, box):
    x, y, r, b = target
    a, c, d, e = (
        math.floor(box[0]),
        math.floor(box[1]),
        math.ceil(box[2]),
        math.ceil(box[3]),
    )
    total = mask.crop((a, c, d, e)).histogram()[255]
    inside = mask.crop((max(a, x), max(c, y), min(d, r), min(e, b))).histogram()[255]
    return total - inside


def layout_score(rows, refs, masks, dpi, nms, threshold, pad, inline):
    ink = {}
    matched = {}
    count = 0
    seconds = 0
    for page in PAGES:
        row = rows[dpi, page, nms]
        seconds += row["seconds"]
        boxes = []
        for pred in row["value"]:
            if pred["score"] <= threshold or pred["label"] not in (
                "display_formula",
                "formula",
                "inline_formula",
            ):
                continue
            if not inline and pred["label"] == "inline_formula":
                continue
            x, y, r, b = [
                v * dst / src
                for v, dst, src in zip(
                    pred["coordinate"],
                    masks[page].size * 2,
                    row["size"] * 2,
                    strict=True,
                )
            ]
            margin = pad * (r - x)
            boxes.append([max(0, x - margin), y, min(1836, r + margin), b])
        count += len(boxes)
        ink.update(ink_metrics(masks[page], refs[page], boxes))
        hits = match_page(refs[page], boxes)
        for key, hit in hits.items():
            hit["extra_dark_pixels"] = extra_ink(
                masks[page], refs[page][key], hit["box"]
            )
        matched.update(hits)
    return {
        "dpi": dpi,
        "nms": nms,
        "threshold": threshold,
        "pad_each_side": pad,
        "inline": inline,
        "candidates": count,
        "hits": len(matched),
        "ink_99": sum(v >= 0.99 for v in ink.values()),
        "matches_with_extra_ink": sum(
            v["extra_dark_pixels"] > 0 for v in matched.values()
        ),
        "ink": ink,
        "covered_95": sum(m["coverage"] >= 0.95 for m in matched.values()),
        "seconds": round(seconds, 3),
        "matches": matched,
    }


def layout_scores(folder, refs, masks, hashes):
    scores = []
    expected = {
        (dpi, p, nms)
        for dpi in DPI
        for p in PAGES
        for nms in ([False, True] if dpi == 216 else [False])
    }
    for model, mkl in [(LAYOUT[0], False), (LAYOUT[1], False), (LAYOUT[1], True)]:
        path = (folder if mkl else folder / "cpu") / (model + ".jsonl")
        rows = load(path, model, expected, mkl)
        for (dpi, page, _), row in rows.items():
            require(
                hashes[dpi, page] == (row["size"], row["sha256"]),
                "different page pixels",
            )
        for dpi in DPI:
            for nms in [False, True] if dpi == 216 else [False]:
                for floor in (0.25, 0.5, 0.75):
                    for pad in (0, 0.05, 0.15):
                        for inline in [True, False] if model == LAYOUT[1] else [True]:
                            result = layout_score(
                                rows, refs, masks, dpi, nms, floor, pad, inline
                            )
                            scores.append({"model": model, "mkl": mkl, **result})
    return scores


def financial_text(latex):
    """Render only the simple currency syntax used in the two audited labels."""
    return latex.replace(r"\times", "×").replace(r"\$", "$").replace(r"\%", "%")


def recognition_scores(folder, refs):
    scores = []
    for model in (*FORMULA, *TEXT):
        dpis = (216,) if model in FORMULA[1:] else DPI
        keys = sorted(MONEY if model in TEXT else refs)
        expected = {(dpi, k, False) for dpi in dpis for k in keys}
        rows = load(folder / (model + ".jsonl"), model, expected, model in FORMULA)
        for dpi in dpis:
            strict = presentation = alias = 0
            seconds = 0
            details = []
            for k in keys:
                row = rows[dpi, k, False]
                with Image.open(folder / f"{k}-{dpi}.png") as im:
                    require(
                        hashlib.sha256(im.tobytes()).hexdigest() == row["sha256"],
                        "different recognition pixels",
                    )
                seconds += row["seconds"]
                actual = row["value"]
                expected_text = refs[k]
                if model in TEXT:
                    target = financial_text(expected_text)
                    exact = normalized = diagnostic = int(
                        "".join(actual.split()).rstrip(".,") == target
                    )
                else:
                    target = expected_text
                    exact, normalized, diagnostic = recognition(
                        {
                            "book": "audit",
                            "page": k,
                            "kind": "equation",
                            "box": [0, 0, 1, 1],
                            "latex": target,
                        },
                        actual,
                    )
                strict += exact
                presentation += normalized
                alias += diagnostic
                details.append(
                    {
                        "key": k,
                        "expected": target,
                        "actual": actual,
                        "match": normalized,
                    }
                )
            scores.append(
                {
                    "model": model,
                    "dpi": dpi,
                    "count": len(keys),
                    "strict": strict,
                    "presentation": presentation,
                    "alias": alias,
                    "seconds": round(seconds, 3),
                    "details": details,
                }
            )
    return scores


def currency_scores(folder):
    """Use the first matching native line per page as a punctuation-sensitive proxy."""
    rows = list(map(json.loads, (folder / "native.jsonl").read_text().splitlines()))
    require(
        [r["page"] for r in rows] == [706, 707, 713, 718, 727],
        "unexpected financial pages",
    )
    expected = ["".join(r["text"].split()) for r in rows]
    raw = list(map(json.loads, (folder / "results.jsonl").read_text().splitlines()))
    summary = []
    for dpi in (216, 300):
        hashes = []
        for r in rows:
            with Image.open(folder / f"{r['page']}-{dpi}.png") as image:
                hashes.append(hashlib.sha256(image.tobytes()).hexdigest())
        for model in (*TEXT, "tesseract"):
            runs = [r for r in raw if r["model"] == model and r["dpi"] == dpi]
            batches = [1] if model == "tesseract" else [1, 5, 5, 1]
            require(
                [r["batch"] for r in runs] == batches, "incomplete currency comparison"
            )
            require(
                all(
                    r["sha256"] == hashes and len(r["values"]) == len(rows)
                    for r in runs
                ),
                "different currency pixels or output count",
            )
            for batch in sorted(set(batches)):
                trials = [r for r in runs if r["batch"] == batch]
                values = [["".join(v.split()) for v in r["values"]] for r in trials]
                summary.append(
                    {
                        "dpi": dpi,
                        "model": model,
                        "batch": batch,
                        "exact": [
                            sum(a == b for a, b in zip(v, expected, strict=True))
                            for v in values
                        ],
                        "dollar_signs": [
                            sum(s.startswith("$") for s in v) for v in values
                        ],
                        "seconds": [round(r["seconds"], 3) for r in trials],
                        "stable": all(v == values[0] for v in values[1:])
                        if len(values) > 1
                        else None,
                    }
                )
    return summary


def detected_currency(folder):
    """Check every plus-L proposal from the one Accounting layout page."""
    proposals = {}
    for line in (folder / "cpu" / (LAYOUT[0] + ".jsonl")).read_text().splitlines():
        row = json.loads(line)
        if row["key"] == 696 and not row["params"].get("layout_nms"):
            for index, box in enumerate(row["value"]):
                if box["label"] == "formula":
                    proposals[row["dpi"], index] = box
    readings = []
    for line in (folder / "detected.jsonl").read_text().splitlines():
        r = json.loads(line)
        dpi, index = r["dpi"], r["index"]
        box = proposals.pop((dpi, index))
        with Image.open(folder / f"detected-{dpi}-{index}.png") as im:
            require(
                r["model"] == TEXT[0]
                and r["box"] == box["coordinate"]
                and r["score"] == box["score"]
                and hashlib.sha256(im.tobytes()).hexdigest() == r["sha256"],
                "wrong proposal",
            )
        readings.append(r)
    require(not proposals, "unread proposal")
    return readings


def evaluate(books, folder):
    refs, labels = targets(books / "formula-audit-1")
    layout = layout_scores(folder, refs, *source_rasters(books))
    recognition_rows = recognition_scores(folder, labels)
    return {
        "scope": "Development only. Retrospective AI targets, selected from prior detector output. Concurrent CPU timings exclude startup.",
        "layout_targets": 15,
        "layout_216_comparison": [
            {k: v for k, v in r.items() if k not in ("matches", "ink")}
            for r in layout
            if r["model"] == LAYOUT[0]
            and r["dpi"] == 216
            and not r["nms"]
            and r["threshold"] in (0.25, 0.5)
        ],
        "financial_216": [
            {
                "model": r["model"],
                "matches": sum(v["match"] for v in r["details"] if v["key"] in MONEY),
                "total": len(MONEY),
            }
            for r in recognition_rows
            if r["dpi"] == 216
        ],
        "accounting_696": detected_currency(folder),
        "currency_native_comparison": currency_scores(folder / "currency"),
        "minimum_iou": POLICY["minimum_region_iou"],
        "layout": [
            {k: v for k, v in r.items() if k not in ("matches", "ink")}
            for r in layout
            if r["inline"]
            and r["threshold"] == 0.5
            and not r["pad_each_side"]
            and not r["nms"]
        ],
        "recognition": [
            {k: v for k, v in r.items() if k != "details"} for r in recognition_rows
        ],
    }, {"layout": layout, "recognition": recognition_rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("books", "folder", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    summary, records = evaluate(args.books, args.folder)
    args.output.mkdir(exist_ok=True)
    for name, value in (("summary", summary), ("scores", records)):
        (args.output / f"{name}.json").write_text(json.dumps(value, indent=2) + "\n")
