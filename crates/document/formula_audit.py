"""Recheck the M1b visual formula drafts against archived pixels and predictions."""

import argparse
import hashlib
import json
import math
from pathlib import Path

import pdfplumber
from adaptive import verification_reason
from formula_trial import recognition
from PIL import Image
from reference import EDITIONS, require
from reserve import RESULTS, digest

ACCOUNTING = "principles-financial-accounting"
PHYSICS = "university-physics-volume-1"
PAGES = {ACCOUNTING: [696, 699, 701, 702, 703], PHYSICS: [778, 779, 780]}
CLIPPED = {"6-3", "6-4", "6-5", "8-11", "9-12", "9-14", "779-4", "779-5"}


def labels(path):
    rows = [s.split(" ", 1) for s in path.read_text().splitlines()]
    require(len(dict(rows)) == len(rows), "duplicate label")
    return dict(rows)


def keyed(paths):
    data = {}
    for path in paths:
        for line in path.read_text().splitlines():
            row = json.loads(line)
            require(row["key"] not in data, "duplicate result")
            data[row["key"]] = row
    return data


def check_pages(books):
    pages = {(book, p) for book, nums in PAGES.items() for p in nums}
    for path in [
        books / "reports/M1b-reference.json",
        *(
            RESULTS / f"m1b-{name}.json"
            for name in ("candidate-2", "dev-3", "reserve-1")
        ),
    ]:
        require(
            not pages.intersection(
                (r["book"], r["page"]) for r in json.loads(path.read_text())["pages"]
            ),
            "overlapping trial",
        )
    for book in PAGES:
        require(digest(books / f"{book}.pdf") == EDITIONS[book], "wrong PDF edition")


def inspect_fresh(books, folder):
    refs = labels(folder / "fresh.txt")
    regions = keyed([folder / "layout.jsonl", folder / "manual.jsonl"])
    small = keyed([folder / "S.jsonl"])
    large = keyed(sorted(folder.glob("L*.jsonl")))
    require(
        set(refs) == set(small) == set(large) and len(refs) == 8, "incomplete inference"
    )
    rows = []
    for book, pages in PAGES.items():
        with pdfplumber.open(books / f"{book}.pdf") as pdf:
            for n in pages:
                page = pdf.pages[n - 1]
                im = None
                for key, region in regions.items():
                    if region["page"] != n:
                        continue
                    require(region["book"] == book, "mismatched book")
                    if im is None:
                        im = page.to_image(resolution=216).original.convert("RGB")
                    x, y, r, b = region["box"]
                    crop = im.crop(
                        (math.floor(x), math.floor(y), math.ceil(r), math.ceil(b))
                    )
                    with Image.open(folder / f"{key}.png") as saved:
                        require(
                            saved.size == crop.size
                            and saved.tobytes() == crop.tobytes(),
                            "changed crop",
                        )
                    if key not in refs:
                        continue
                    for size, pred in [("S", small[key]), ("L", large[key])]:
                        require(
                            pred["model"] == "PP-FormulaNet_plus-" + size
                            and pred["sha256"]
                            == hashlib.sha256(crop.tobytes()).hexdigest(),
                            "wrong model or pixels",
                        )
                    s = small[key]["latex"]
                    large_text = large[key]["latex"]
                    reason = verification_reason(s, region["layout_score"])
                    native = page.crop((x / 3, y / 3, r / 3, b / 3)).extract_text()
                    rows.append(
                        {
                            **region,
                            "reference": refs[key],
                            "native": native,
                            "small": s,
                            "large": large_text,
                            "reason": reason,
                            "selected": large_text if reason else s,
                        }
                    )
    require(len(rows) == len(refs), "unmatched crop")
    return rows


def summarize(rows, methods, route):
    result = {"count": len(rows)}
    if route:
        result["checks"] = sum(bool(r[route]) for r in rows)
    for method in methods:
        strict = matches = missed = 0
        for row in rows:
            target = {
                "kind": "equation",
                "page": row["page"],
                "book": row["book"],
                "box": [0, 0, 1, 1],
                "latex": row["reference"],
            }
            exact, match, _ = recognition(target, row[method])
            row[method + "_match"] = bool(match)
            strict += exact
            matches += match
            missed += int(not match and not row.get(route))
        result[method] = {"strict": strict, "presentation": matches}
        if method in ("after", "selected"):
            result["unchecked_mismatches"] = missed
    return result


def audit(books, folder):
    check_pages(books)
    refs = labels(folder / "reserve.txt")
    prior = json.loads((books / "verification-1/records.json").read_text())
    require(
        len(prior) == len(refs) == 41 and {r["key"] for r in prior} == set(refs),
        "incomplete reserve",
    )
    expanded = labels(folder / "wide.txt")
    retries = keyed([folder / "wide.jsonl"])
    require(
        set(expanded) == set(retries) == {k + "-wide" for k in CLIPPED},
        "incomplete retries",
    )
    for row in prior:
        row["book"] = ACCOUNTING if row["page"] == 697 else PHYSICS
        row["reference"] = refs[row["key"]]

    fresh = inspect_fresh(books, folder)
    wider = []
    for row in prior + fresh:
        row["clipped"] = row["key"] in CLIPPED
        if row["clipped"]:
            key = row["key"] + "-wide"
            pred = retries[key]
            with Image.open(folder / (key + ".png")) as img:
                require(
                    pred["sha256"] == hashlib.sha256(img.tobytes()).hexdigest()
                    and pred["model"] == "PP-FormulaNet_plus-S",
                    "wrong retry",
                )
            row["source_reference"] = expanded[key]
            row["wide"] = pred["latex"]
            wider.append({**row, "reference": expanded[key]})
    methods = ["small", "before", "after"]
    summary = {
        "scope": "Visual AI drafts. Fresh crop targets preceded inference. Wider source readings and reserve audit are retrospective. No human review.",
        "reserve_vs_source": summarize(prior, methods, "reason"),
        "expanded_vs_source": summarize(wider, ["small", "wide"], None),
        "reserve_excluding_clipped": summarize(
            [r for r in prior if not r["clipped"]], methods, "reason"
        ),
        "fresh_pages": PAGES,
        "fresh_detected": summarize(
            [r for r in fresh if r["layout_score"] is not None],
            ["small", "large", "selected"],
            "reason",
        ),
        "fresh_manual": summarize(
            [r for r in fresh if r["layout_score"] is None],
            ["small", "large", "selected"],
            "reason",
        ),
    }
    source = [
        {**r, "reference": r.get("source_reference", r["reference"])}
        for r in fresh
        if r["layout_score"] is not None
    ]
    summary["fresh_detected_vs_source"] = summarize(
        source, ["small", "large", "selected"], "reason"
    )
    return summary, {"reserve": prior, "fresh": fresh, "expanded": wider}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("books", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    summary, records = audit(args.books, args.folder)
    args.output.mkdir(exist_ok=True)
    for name, value in [("summary", summary), ("records", records)]:
        (args.output / f"{name}.json").write_text(json.dumps(value, indent=2) + "\n")
