"""Score only the frozen M1b targets from complete, matching CLI extractions."""

import argparse
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from html.parser import HTMLParser
from itertools import combinations
from pathlib import Path

from reference import (
    EDITIONS,
    POLICY,
    RELEASE,
    check_box,
    load_release,
    require,
    verify_subset,
)


def area(box):
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def intersection(a, b):
    return area([max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])])


def iou(a, b):
    overlap = intersection(a, b)
    return overlap / (area(a) + area(b) - overlap)


def normalize(text):
    return " ".join(text.split())


def edits(a, b):
    """Levenshtein distance in Unicode characters, with linear working space."""
    if a == b:
        return 0
    prior = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            row.append(min(prior[j] + 1, row[-1] + 1, prior[j - 1] + (x != y)))
        prior = row
    return prior[-1]


def locate(blocks, kind, box, used):
    """Use geometry alone. Assemble line/word fragments in extractor order."""
    candidates = [
        (i, b["bbox"])
        for i, b in enumerate(blocks)
        if b["kind"] == kind and i not in used
    ]
    if not candidates:
        return [], 0
    best, rect = max(candidates, key=lambda pair: iou(pair[1], box))
    score = iou(rect, box)
    indexes = [best]
    if kind == "text":
        parts = [(i, r) for i, r in candidates if intersection(r, box) > area(r) / 2]
        if parts:
            coords = list(zip(*(r for _, r in parts), strict=True))
            union = [min(coords[0]), min(coords[1]), max(coords[2]), max(coords[3])]
            if iou(union, box) >= score:
                indexes = [i for i, _ in parts]
                score = iou(union, box)
    if score < POLICY["minimum_region_iou"]:
        return [], score
    used.update(indexes)
    return indexes, score


def negative(value):
    value = value.strip().replace("$", "").strip()
    return value.startswith(("-", "−")) or (
        value.startswith("(") and value.endswith(")")
    )


class TableParser(HTMLParser):
    """Read PP-Structure grids as inert text. Never guess missing cells."""

    def __init__(self):
        super().__init__()
        self.rows = []
        self.cell = None
        self.spans = []
        self.supported = True

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in ("th", "td"):
            fields = dict(attrs)
            if fields.get("rowspan", "1") != "1" or not self.rows:
                self.supported = False
                return
            span = fields.get("colspan", "1")
            if not span or not span.isdecimal() or len(span) > 3 or int(span) < 1:
                self.supported = False
                return
            self.span = int(span)
            self.cell = []
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            row = self.rows[-1]
            text = normalize("".join(self.cell))
            if self.span > 1:
                self.spans.append(
                    {
                        "text": text,
                        "columns": list(range(len(row), len(row) + self.span)),
                    }
                )
            row.append(text)
            row.extend([None] * (self.span - 1))
            self.cell = None


def grid_metrics(ref, block, record):
    rows = ref["rows"]
    grid = block.get("content", [])
    merged = block.get("merged_header")
    if isinstance(grid, str):
        parser = TableParser()
        parser.feed(grid)
        parser.close()
        if parser.supported and parser.rows:
            grid = parser.rows
            if "merged_header" in ref and ref["merged_header"] in parser.spans:
                merged = ref["merged_header"]
                if grid[0].count(merged["text"]) == 1 and all(
                    v in ("", None, merged["text"]) for v in grid[0]
                ):
                    grid = grid[1:]
    if not isinstance(grid, list) or any(not isinstance(row, list) for row in grid):
        record["unsupported"] = "table is not a cell grid"
        grid = []
    record["errors"] = []
    for i, row in enumerate(rows):
        for j, expected in enumerate(row):
            present = i < len(grid) and j < len(grid[i]) and isinstance(grid[i][j], str)
            got = grid[i][j] if present else None
            record["units"] += 1
            if present:
                record["found"] += 1
                if normalize(expected) == normalize(got):
                    record["correct"] += 1
                if not block["review"] and re.search(r"\d", expected):
                    record["signs"] += 1
                    record["signs_correct"] += int(
                        bool(re.search(r"\d", got))
                        and negative(expected) == negative(got)
                    )
            if not present or normalize(expected) != normalize(got):
                record["errors"].append(
                    {"row": i, "column": j, "expected": expected, "actual": got}
                )
    record["extra_cells"] = sum(
        max(0, len(row) - (len(rows[i]) if i < len(rows) else 0))
        for i, row in enumerate(grid)
    )
    if "merged_header" in ref:
        record["merged_header_correct"] = merged == ref["merged_header"]


def chart_metrics(ref, block, record):
    chart = block.get("content", {})
    if isinstance(chart, str):
        try:
            chart = json.loads(chart)
        except ValueError:
            chart = {}
    if not isinstance(chart, dict):
        chart = {}
    labels = ["title", "axes", "printed_ticks", "printed_annotations"]

    def clean(value):
        if isinstance(value, list):
            return [clean(x) for x in value]
        return normalize(str(value))

    record["labels_correct"] = all(
        k in chart and clean(chart[k]) == clean(ref[k]) for k in labels
    )
    record["units"] = len(ref["estimated_points"])
    record["point_errors"] = []
    if not isinstance(chart.get("estimated_points"), list):
        return
    spans = [ticks[-1] - ticks[0] for ticks in ref["printed_ticks"]]
    # Compare in series order. A point cannot satisfy two reference positions.
    for actual, expected in zip(
        chart.get("estimated_points", []), ref["estimated_points"], strict=False
    ):
        if (
            not isinstance(actual, list)
            or len(actual) != 2
            or not all(type(x) in (float, int) and math.isfinite(x) for x in actual)
        ):
            continue
        record["found"] += 1
        error = max(
            abs(x - y) / span
            for x, y, span in zip(actual, expected, spans, strict=True)
        )
        record["point_errors"].append(error)
        record["correct"] += int(
            error <= POLICY["maximum_chart_error_fraction_of_axis_span"]
        )


def formula_tokens(latex):
    """Conservative presentation audit only. Keep operators and grouping."""
    tokens = re.findall(r"\\[a-zA-Z]+|\\.|[^\s]", latex)
    spacing = {r"\,", r"\!", r"\:", r"\;", r"\quad", r"\qquad", r"\left", r"\right"}
    tokens = [t for t in tokens if t not in spacing]
    while tokens and tokens[-1] in (".", ","):
        tokens.pop()
    result = []
    for token in tokens:
        if (
            token == "}"
            and len(result) >= 3
            and result[-3] in ("^", "_")
            and result[-2] == "{"
            and result[-1].isalnum()
        ):
            del result[-2]
        else:
            result.append(token)
    return result


def score_target(ref, blocks):
    kind = ref["kind"]
    result = {
        "book": ref["book"],
        "page": ref["page"],
        "kind": kind,
        "matches": [],
        "units": 0,
        "found": 0,
        "correct": 0,
        "signs": 0,
        "signs_correct": 0,
    }
    used = set()

    def match(label, box):
        indices, overlap = locate(blocks, label, box, used)
        result["matches"].append({"box": box, "blocks": indices, "iou": overlap})
        return indices

    if kind == "columns":
        anchors = [match("text", rect) for rect, _ in ref["order"]]
        result["review"] = 0
        for a, b in combinations(anchors, 2):
            result["units"] += 1
            if a and b:
                result["found"] += 1
                result["correct"] += int(max(a) < min(b))
                result["review"] += int(any(blocks[i]["review"] for i in a + b))
    else:
        label = {"prose": "text", "footnote": "text", "diagram": "figure"}.get(
            kind, kind
        )
        indices = match(label, ref["box"])
        block = blocks[indices[0]] if indices else {}
        if kind == "table":
            grid_metrics(ref, block, result)
        elif kind == "chart":
            chart_metrics(ref, block, result)
        elif kind == "equation":
            result["units"] = 1
            result["found"] = int(bool(indices))
            # Preserve near misses for inspection without giving them credit.
            if not indices and result["matches"][0]["iou"] > 0:
                nearest = max(
                    (i for i, b in enumerate(blocks) if b["kind"] == "equation"),
                    key=lambda i: iou(ref["box"], blocks[i]["bbox"]),
                )
                result["below_threshold"] = {
                    "block": nearest,
                    "bbox": blocks[nearest]["bbox"],
                    "content": blocks[nearest]["content"],
                }
            actual = block.get("content", "")
            result["correct"] = int(
                "".join(actual.split()).rstrip(".,") == "".join(ref["latex"].split())
            )
            result.update(expected=ref["latex"], actual=actual)
            candidate = block or result.get("below_threshold")
            if candidate:
                predicted = candidate["content"]
                result["formula_audit"] = {
                    "localized": bool(indices),
                    "edge_offsets": [
                        v - target
                        for v, target in zip(candidate["bbox"], ref["box"], strict=True)
                    ],
                    "presentation_match": formula_tokens(predicted)
                    == formula_tokens(ref["latex"]),
                }
        else:
            result["units"] = 1
            result["found"] = int(bool(indices))
            if kind in ("prose", "footnote"):
                text = normalize(" ".join(blocks[i]["content"] for i in indices))
                expected = normalize(ref["text"])
                result.update(
                    chars=len(expected),
                    edits=edits(expected, text),
                    actual=text,
                    expected=expected,
                )
                result["correct"] = int(text == expected)
            if kind in ("diagram", "footnote"):
                # Never infer a link just because two nearby strings look right.
                link = block.get("link")
                target = ref["caption_box"] if kind == "diagram" else ref["marker"][0]
                expected = (
                    ref["caption_start"] if kind == "diagram" else ref["marker"][1]
                )
                linked = False
                if link:
                    check_box(link["bbox"])
                    linked = iou(target, link["bbox"]) >= POLICY[
                        "minimum_region_iou"
                    ] and normalize(link["text"]) == normalize(expected)
                result["localized"] = bool(indices)
                result["correct"] = int(linked)
                result["found"] = int(bool(link))
    if kind != "columns":
        review = any(blocks[i]["review"] for i in used)
        result["review"] = result["found"] if review else 0
    result["accepted"] = result["found"] - result["review"]
    result["missed"] = result["units"] - result["found"]
    return result


def summarize(records):
    groups = defaultdict(list)
    for r in records:
        groups[r["kind"]].append(r)
    categories = {}
    tests = {}

    def test(name, value, total, policy):
        rate = value / total if total else None
        cutoff = POLICY[policy]
        passed = rate is not None and (
            rate <= cutoff if policy.startswith("maximum") else rate >= cutoff
        )
        tests[name] = {
            "numerator": value,
            "denominator": total,
            "rate": rate,
            "threshold": cutoff,
            "status": ("pass" if passed else "fail") if total else "unmeasured",
        }

    for kind, items in groups.items():
        sums = Counter(
            {
                k: sum(r[k] for r in items)
                for k in (
                    "units",
                    "accepted",
                    "review",
                    "missed",
                    "correct",
                    "signs",
                    "signs_correct",
                )
            }
        )
        categories[kind] = dict(sums, pages=len(items))
        test(
            kind + "_coverage",
            sums["accepted"],
            sums["units"],
            "minimum_coverage_per_category",
        )
        if kind == "prose":
            test(
                "prose_cer",
                sum(r["edits"] for r in items),
                sum(r["chars"] for r in items),
                "maximum_prose_cer",
            )
        elif kind == "chart":
            test(
                "chart_labels",
                sum(r["labels_correct"] for r in items),
                len(items),
                "minimum_printed_chart_label_accuracy",
            )
            categories[kind]["point_tolerance"] = POLICY[
                "maximum_chart_error_fraction_of_axis_span"
            ]
        else:
            metric = {
                "columns": "order_pair",
                "table": "table_cell",
                "equation": "formula",
                "diagram": "caption_link",
                "footnote": "footnote_link",
            }[kind]
            test(
                metric,
                sums["correct"],
                sums["units"],
                "minimum_" + metric + "_accuracy",
            )
        if kind in ("footnote", "diagram"):
            categories[kind]["localized"] = sum(r["localized"] for r in items)
        if kind == "footnote":
            categories[kind]["exact_text"] = sum(r["edits"] == 0 for r in items)
        if kind == "table":
            test(
                "accepted_signs",
                sums["signs_correct"],
                sums["signs"],
                "minimum_accepted_sign_accuracy",
            )
            categories[kind]["merged_headers"] = [
                r["merged_header_correct"]
                for r in items
                if "merged_header_correct" in r
            ]
    return categories, tests


def file_hash(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def read_page(root, doc, index):
    entry = doc["pages"][index]
    path = f"pages/{index:05}.json"
    require(entry["path"] == path, "wrong page path")
    raw = (root / path).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == entry["sha256"], f"modified page {path}")
    page = json.loads(raw)
    require(
        page["index"] == index
        and page["source_sha256"] == doc["config"]["source_sha256"]
        and page["extraction_version"] == doc["extraction_version"],
        "wrong page provenance",
    )
    for block in page["blocks"]:
        check_box(block["bbox"])
        require(isinstance(block["review"], bool), "missing review status")
    return page


def diagnostic_context(page, target):
    """Show recognition attempts that touched the target, including page-wide layout."""
    if not page.get("decisions"):
        return []
    x, y, r, b = page["crop"]
    routes = []
    for index, event in enumerate(page.get("decisions", [])):
        left, t, right, bottom = event["region"]
        box = [
            (left - x) / (r - x),
            (t - y) / (b - y),
            (right - x) / (r - x),
            (bottom - y) / (b - y),
        ]
        if intersection(box, target) > 0:
            routes.append(
                {
                    "decision": index,
                    "task": event["task"],
                    "status": event["status"],
                    "iou": iou(box, target),
                }
            )
    return routes


def evaluate(reference, inputs, runs, books_dir):
    manifest = json.loads((inputs / "manifest.json").read_text())
    require(
        manifest["reference"] == RELEASE and manifest["policy"] == POLICY,
        "wrong reference or policy",
    )
    records = []
    configuration = None
    books = {}
    for book, digest in EDITIONS.items():
        targets = sorted(
            (r for r in reference["pages"] if r["book"] == book),
            key=lambda r: r["page"],
        )
        info = manifest["inputs"][book]
        require(
            info["original_sha256"] == digest
            and info["original_pdf_pages"] == [r["page"] for r in targets],
            "wrong original page map",
        )
        verify_subset(
            books_dir / (book + ".pdf"),
            inputs / (book + ".pdf"),
            info["original_pdf_pages"],
        )
        root = runs / book
        doc = json.loads((root / "document.json").read_text())
        config = doc["config"]
        engine = config["engine"].copy()
        require(
            doc["complete"] is True
            and len(doc["pages"]) == engine.pop("count") == len(targets),
            "incomplete extraction",
        )
        require(
            file_hash(inputs / (book + ".pdf"))
            == info["subset_sha256"]
            == config["source_sha256"]
            == file_hash(root / "source.pdf"),
            "wrong extraction source",
        )
        current = {"worker": config["worker"], "engine": engine}
        if configuration is None:
            configuration = current
        require(configuration == current, "mixed extraction configurations")
        books[book] = {
            "original_sha256": digest,
            "subset_sha256": info["subset_sha256"],
            "version": doc["extraction_version"],
            "seconds": 0,
            "routes": Counter(),
            "task_seconds": Counter(),
            "lazy_load_seconds": 0.0,
            "worker_peak_rss_kib": 0,
        }
        for index, target in enumerate(targets):
            page = read_page(root, doc, index)
            record = score_target(target, page["blocks"])
            record.update(
                routes=diagnostic_context(page, target["box"]),
                index=index,
                page_sha256=doc["pages"][index]["sha256"],
            )
            records.append(record)
            stats = books[book]
            stats["seconds"] += page["seconds"]
            stats["worker_peak_rss_kib"] = max(
                stats["worker_peak_rss_kib"], page["peak_rss_kib"]
            )
            for decision in page.get("decisions", []):
                task = decision["task"]
                stats["routes"][task + "/" + decision["status"]] += 1
                stats["task_seconds"][task] += decision.get("seconds", 0.0)
                stats["lazy_load_seconds"] += decision.get("model_load_seconds", 0.0)
    categories, tests = summarize(records)
    return {
        "reference": RELEASE,
        "attribution": reference["attribution"],
        "policy": POLICY,
        "scope": reference["scope"],
        "configuration": configuration,
        "books": books,
        "categories": categories,
        "tests": tests,
        "records": records,
        "unmeasured": ["citation correctness", "unlabeled regions"],
        "milestone": "blocked",
    }


def aggregate(report):
    """Export run metrics without page records, annotations or predictions."""
    summary = {
        key: report[key]
        for key in (
            "reference",
            "scope",
            "configuration",
            "categories",
            "tests",
            "unmeasured",
            "milestone",
        )
    }
    summary["pages"] = len(report["records"])
    summary["page_seconds"] = sum(book["seconds"] for book in report["books"].values())
    summary["books"] = {
        name: {
            key: book[key]
            for key in (
                "subset_sha256",
                "seconds",
                "routes",
                "task_seconds",
                "lazy_load_seconds",
                "worker_peak_rss_kib",
            )
        }
        for name, book in report["books"].items()
    }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("runs", type=Path)
    parser.add_argument("--books", type=Path, default=Path.cwd())
    parser.add_argument(
        "--aggregate",
        action="store_true",
        help="emit only metrics and run metadata, omitting page records",
    )
    args = parser.parse_args()
    data = load_release(args.reference, args.books)
    report = evaluate(data, args.inputs, args.runs, args.books)
    print(
        json.dumps(
            aggregate(report) if args.aggregate else report,
            indent=2,
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
