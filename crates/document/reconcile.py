"""Compare review-only vector bars with explicitly numbered PDF data tables."""

import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import pdfplumber

TITLE = re.compile(r"^Data table for Figure\s+(\d+)[.:]\s*(.*)", re.I)
FIGURE = re.compile(r"^Figure\s+(\d+)[.:]\s*(.*)", re.I)
NUMBER = r"[+−-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?"


def norm(text):
    return " ".join(
        (text or "").casefold().translate(str.maketrans("‒–—", "---")).split()
    )


def numeric(value):
    if value and re.fullmatch(NUMBER, value):
        return Decimal(value.replace(",", "").replace("−", "-"))
    return None


def sections(pdf):
    tables = defaultdict(list)
    for page in pdf.pages:
        current = None
        for line in page.extract_text_lines(return_chars=False):
            text = line["text"]
            title = TITLE.match(text)
            if title:
                current = {"page": page.page_number, "title": title[2], "lines": []}
                tables[title[1]].append(current)
            elif re.match(r"^(?:NOTES?|SOURCE|SOURCES):", text, re.I):
                current = None
            elif current is not None:
                current["lines"].append(
                    (text, [line[k] for k in ("x0", "top", "x1", "bottom")])
                )
        page.close()
    return tables


def parse_table(table):
    """Support one estimate plus uncertainty, or a matrix with year columns."""
    lines = table["lines"]
    header = ""
    for i, (line, _) in enumerate(lines[:9]):
        header += " " + norm(line)
        years = re.search(r"((?:\s(?:19|20)\d\d){2,})$", line)
        if years:
            columns = years[1].split()
            if len(set(columns)) != len(columns):
                return []
            unit = "Number" if norm(table["title"]).startswith("number of ") else None
            if i + 1 < len(lines) and norm(lines[i + 1][0]) == "percent":
                unit = "Percent"
            rows = []
            for raw, box in lines[i + 1 :]:
                fields = raw.rsplit(None, len(columns))
                if len(fields) != len(columns) + 1 or any(
                    numeric(x) is None for x in fields[1:]
                ):
                    continue
                for column, value in zip(columns, fields[1:], strict=True):
                    rows.append(cell(raw, box, fields[0], column, value, unit))
            return rows
        if "standard error" in norm(line):
            break
    else:
        return []
    # Only one identifiable estimate column. Never pick an adjusted column by value.
    if (
        header.count("standard error") != 1
        or len(re.findall(r"\bpercent\b", header)) > 1
    ):
        return []
    unit = (
        "Percent"
        if any(
            norm(text) == "percent"
            or re.search(r"\bpercent (?:standard|\(95%)", norm(text))
            for text, _ in lines[: i + 1]
        )
        else None
    )
    sample = r"\s+[\d,]+" if "sample size" in header else ""
    pattern = re.compile(
        rf"(.+?){sample}\s+[†‡]?({NUMBER})\s+(?:\([^)]+\)\s+)?{NUMBER}(?:\s+\S+[-–‒]\s*\S+)?$"
    )
    rows = []
    group = ""
    for raw, box in lines[i + 1 :]:
        match = pattern.fullmatch(raw)
        if match:
            rows.append(cell(raw, box, match[1], group, match[2], unit))
        elif not re.search(r"\d\.\d", raw):
            group = raw
        else:
            group = ""
    return rows


def cell(raw, box, label, group, value, unit):
    return {
        "label": re.sub(r"[.\s…�]+$", "", label),
        "group": group,
        "value": value,
        "unit": unit,
        "text": raw,
        "bounds": box,
    }


def compare(chart, table):
    rows = parse_table(table)
    single = chart["type"] in ("single", "category-colored")
    results = []
    orientations = set()
    for bar in chart["readings"]:
        category, series = norm(bar["category"]), norm(bar["series"])
        result = {"bar": bar, "status": "unresolved"}
        results.append(result)
        if not category or not series or (single and series != norm(chart["caption"])):
            result["reason"] = "missing chart context"
            continue
        matches = []
        for row in rows:
            label, group = norm(row["label"]), norm(row["group"])
            if (single and category == label) or (
                not single and (category, series) in ((group, label), (label, group))
            ):
                matches.append(row)
        if len(matches) != 1:
            result["reason"] = (
                "ambiguous row"
                if matches
                else (
                    "category or series unresolved"
                    if rows
                    else "unsupported table layout"
                )
            )
            continue
        row = matches[0]
        if not single and category != series:
            orientations.add(category == norm(row["group"]))
        result["table_row"] = row
        if not row["unit"] or not bar.get("unit"):
            result["reason"] = "unit unresolved"
        elif norm(row["unit"]) != norm(bar["unit"]):
            result.update(status="conflict", reason="unit disagreement")
        elif numeric(bar["value"]) is None:
            result["reason"] = "missing value"
        elif numeric(bar["value"]) != numeric(row["value"]):
            result.update(status="conflict", reason="value disagreement")
        else:
            result["status"] = "agree"
    usage = Counter(id(r["table_row"]) for r in results if "table_row" in r)
    for r in results:
        if len(orientations) > 1 and "table_row" in r:
            r.update(status="unresolved", reason="inconsistent series order")
        elif "table_row" in r and usage[id(r["table_row"])] > 1:
            r.update(status="unresolved", reason="reused table cell")
    return results


def reconcile(charts, tables):
    figures = [FIGURE.match(c.get("caption") or "") for _, c in charts]
    counts = Counter(f[1] for f in figures if f)
    results = []
    for (page, chart), f in zip(charts, figures, strict=True):
        entry = {"page": page, "caption": chart.get("caption"), "review": True}
        results.append(entry)
        options = tables.get(f[1], []) if f else []
        reason = None
        if not options:
            reason = "no numbered table"
        elif len(options) != 1 or counts[f[1]] != 1:
            reason = "ambiguous figure number"
        else:
            table = options[0]
            title = norm(table["title"])
            caption = norm(f[2])
            # Require the complete chart caption even when it spans several lines.
            for line, _ in table["lines"][:5]:
                if title == caption or not caption.startswith(title):
                    break
                title += " " + norm(line)
            if not title or title != caption:
                reason = "caption disagreement"
        if reason:
            entry["rows"] = [
                {"bar": r, "status": "unresolved", "reason": reason}
                for r in chart["readings"]
            ]
        else:
            entry.update(
                table_page=table["page"],
                table_title=title,
                rows=compare(chart, table),
            )
    return results


def checked(path, expected):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"changed input {path.name}")


def audit(root):
    doc = json.loads((root / "document.json").read_text())
    engine = doc["config"]["engine"]
    if (
        not doc["complete"]
        or engine["mode"] != "adaptive"
        or len(doc["pages"]) != engine["count"]
    ):
        raise ValueError("complete adaptive extraction required")
    source = root / "source.pdf"
    digest = doc["config"]["source_sha256"]
    checked(source, digest)
    charts = []
    for i, record in enumerate(doc["pages"]):
        path = root / f"pages/{i:05}.json"
        checked(path, record["sha256"])
        page = json.loads(path.read_text())
        if page["index"] != i:
            raise ValueError("page order mismatch")
        for block in page["blocks"]:
            if block.get("provider") == "vector bars":
                charts.append((i + 1, json.loads(block["content"])))
    tables = {}
    if charts:
        with pdfplumber.open(source) as pdf:
            tables = sections(pdf)
    records = reconcile(charts, tables)
    totals = Counter(row["status"] for chart in records for row in chart["rows"])
    return {
        "source_sha256": digest,
        "pages": len(doc["pages"]),
        "charts": records,
        "totals": dict(totals),
    }


if __name__ == "__main__":
    print(json.dumps(audit(Path(sys.argv[1])), ensure_ascii=False, indent=2))
