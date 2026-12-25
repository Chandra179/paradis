"""Development diagnostics against source caption lines, visible ink and named traces."""

import argparse
import json
from pathlib import Path

import pypdfium2 as pdf
from formula_trial import alias_tokens
from fresh import VERSION, load_rows, save, score_run
from inline_trial import probe
from linked_audit import measure
from reference import POLICY, require
from review_packet import digest
from score import iou, read_page, score_target

MINIMUM = POLICY["minimum_region_iou"]

# Additional visual targets in the order of the two printed time labels.
# A single-series chart requires no name to disambiguate its samples.
LEGENDS = {768: (("dashed", "solid"), 1), 774: (("dashed", "solid"), 0)}


def named_chart(row, chart):
    expected = row["printed_annotations"]
    series = chart["series"]
    matched = 0
    selected = []
    if row["page"] in LEGENDS:
        strokes, index = LEGENDS[row["page"]]
        for i, (stroke, name) in enumerate(zip(strokes, expected, strict=True)):
            hits = [s for s in series if s.get("label") == name]
            if len(hits) == 1 and hits[0]["stroke"] == stroke:
                matched += 1
                if i == index:
                    selected = hits[0]["estimated_points"]
    elif len(series) == 1:
        selected = series[0]["estimated_points"]
    observed = chart.get("printed_annotations", [])
    return dict(
        page=row["page"],
        matched_labels=matched,
        annotations=sum(observed.count(a) == 1 for a in expected),
        emitted=len(observed),
        expected=len(expected),
        **measure(row, chart, selected),
    )


def source_caption(page, row):
    """Resolve a unique draft prefix to the PDFium first line and its font boxes."""
    text = page.get_textpage()
    full = text.get_text_range()
    prefix = row["caption_start"]
    require(full.count(prefix) == 1, "ambiguous caption prefix")
    start = full.index(prefix)
    line = full[start:].splitlines()[0].rstrip()
    require(
        text.get_text_range(start, len(line)) == line, "ambiguous PDF character index"
    )
    boxes = [
        text.get_charbox(j, loose=True)
        for j in range(start, start + len(line))
        if not full[j].isspace()
    ]
    x, y, r, b = zip(*boxes, strict=True)
    w, h = page.get_size()
    return line, [min(x) / w, 1 - max(b) / h, max(r) / w, 1 - min(y) / h]


def ink_box(mask, box):
    """Trim blank margins independently, without expanding a clipped region."""
    left, top, right, bottom = [
        round(v * d) for v, d in zip(box, mask.size * 2, strict=True)
    ]
    bounds = mask.crop((left, top, right, bottom)).getbbox()
    if not bounds:
        return None
    return [v + d for v, d in zip(bounds, (left, top) * 2, strict=True)]


# Visually selected vertical intervals within the ten 216 dpi source
# previews (45 px horizontal and 40 px vertical context around each draft).
DISPLAY_BANDS = [
    (40, 120),
    (43, 97),
    (30, 152),
    (38, 238),
    (25, 151),
    (35, 124),
    (24, 145),
    (28, 151),
    (46, 145),
    (32, 100),
]


def source_formula(row, index, mask):
    top, bottom = DISPLAY_BANDS[index]
    x, y, r, _ = [round(v * d) for v, d in zip(row["box"], mask.size * 2, strict=True)]
    region = [x - 45, y - 40 + top, r + 45, y - 40 + bottom]
    size = mask.size * 2
    bounds = ink_box(mask, [v / d for v, d in zip(region, size, strict=True)])
    require(bounds, "empty display band")
    return dict(row, box=[v / d for v, d in zip(bounds, size, strict=True)])


def formula(row, blocks, mask):
    strict = score_target(row, blocks)
    target = ink_box(mask, row["box"])
    hits = []
    for block in blocks:
        if block["kind"] != "equation" or not iou(row["box"], block["bbox"]):
            continue
        box = ink_box(mask, block["bbox"])
        if target and box and iou(target, box) >= MINIMUM:
            hits.append(block)
    return {
        "page": row["page"],
        "localized": strict["found"],
        "exact": strict["correct"],
        "notation": int(
            bool(strict["found"])
            and alias_tokens(strict["actual"]) == alias_tokens(row["latex"])
        ),
        "ink_localized": int(len(hits) == 1),
        "ink_and_notation": int(
            len(hits) == 1
            and alias_tokens(hits[0]["content"]) == alias_tokens(row["latex"])
        ),
    }


def read(path):
    return json.loads(path.read_text())


def inline_metrics(refs, page, mask):
    results = []
    for ref in refs:
        hits = [
            b
            for b in page["blocks"]
            if b["kind"] == "equation" and iou(b["bbox"], ref["box"]) >= MINIMUM
        ]
        visible = formula(
            dict(ref, book="inline", page=ref["index"] + 1, kind="equation"),
            page["blocks"],
            mask,
        )
        ink = (visible["ink_localized"], visible["ink_and_notation"])
        if len(hits) != 1:
            results.append((0, 0, 0, 0, *ink))
            continue
        block = hits[0]
        decision = page["decisions"][block["decision"]]
        value = block["content"]
        original = decision.get("before_outline_check", [value])[0]
        expected = ref["latex"]
        results.append(
            (
                1,
                int(original == expected),
                int(value == expected),
                int(alias_tokens(value) == alias_tokens(expected)),
                *ink,
            )
        )
    return results


def gap_totals(results):
    return {
        key: sum(values)
        for key, values in zip(
            (
                "localized",
                "raw_exact",
                "exact",
                "notation",
                "ink_localized",
                "ink_and_notation",
            ),
            zip(*results, strict=True),
            strict=True,
        )
    }


def audit(labels, root, output, inline_labels):
    require(
        digest(inline_labels)
        == "f61cef14056d4dc25c354ccd1400688ef6b0d475a2a46bada1f025bdb0554ac7",
        "wrong inline drafts",
    )
    drafts = read(inline_labels)
    gaps = []
    combined = []
    probe(labels, root, output, False)
    rows = load_rows(labels)
    folder = root / "tesseract"
    run = read(folder / "document.json")
    layout = output / "layout"
    doc = read(layout / "document.json")
    inline = read(output / "inline/document.json")
    worker = run["config"]["worker"]
    require(
        run["complete"]
        and len(run["pages"]) == len(rows)
        and run["config"]["source_sha256"] == digest(root / "input.pdf")
        and run["config"]["engine"]["ocr"] == "tesseract"
        and run["config"]["engine"]["mode"] == "adaptive"
        and doc["config"]["engine"]["mode"] == "adaptive"
        and set(doc["config"]["engine"]["models"])
        == set(inline["config"]["engine"]["models"]) | {"PP-DocLayout_plus-L"}
        and worker == doc["config"]["worker"] == inline["config"]["worker"],
        "incompatible runs",
    )
    equations = [row for row in rows if row["kind"] == "equation"]
    scores = score_run(layout, output / "eq.pdf", equations)
    charts = []
    captions = []
    formulas = []
    changes = 0
    replacements = 0
    with pdf.PdfDocument(root / "input.pdf") as source:
        for i, row in enumerate(rows):
            if row["kind"] == "equation":
                j = len(formulas)
                page = read_page(layout, doc, j)
                for d in page["decisions"]:
                    if "layout_region" not in d or not d.get("outputs"):
                        continue
                    require(
                        d["reason"] == "inline vector gap"
                        and not any(
                            other["reason"] == "layout detection"
                            and other["task"] == "formula"
                            and other["region"] == d["layout_region"]
                            for other in page["decisions"]
                        ),
                        "duplicate formula inference",
                    )
                    replacements += 1
                refs = [ref for ref in drafts if ref["index"] == j]
                gap_page = read_page(output / "inline", inline, j)
                mask = (
                    source[i]
                    .render(scale=3)
                    .to_pil()
                    .convert("L")
                    .point(lambda v: 255 if v < 175 else 0)
                )
                gaps.extend(inline_metrics(refs, gap_page, mask))
                combined.extend(inline_metrics(refs, page, mask))
                original = formula(row, page["blocks"], mask)
                visible = formula(source_formula(row, j, mask), page["blocks"], mask)
                original["source_ink_and_notation"] = visible["ink_and_notation"]
                formulas.append(original)
                changes += sum(
                    "before_outline_check" in d for d in gap_page["decisions"]
                )
            elif row["kind"] in ("chart", "diagram"):
                blocks = read_page(folder, run, i)["blocks"]
                if row["kind"] == "chart":
                    hits = [
                        b
                        for b in blocks
                        if b["kind"] == "chart"
                        and iou(row["box"], b["bbox"]) >= MINIMUM
                    ]
                    if len(hits) == 1:
                        charts.append(named_chart(row, json.loads(hits[0]["content"])))
                else:
                    line, box = source_caption(source[i], row)
                    fixed = dict(row, caption_start=line, caption_box=box)
                    captions.append(
                        {
                            "page": row["page"],
                            "partial": line != row["caption_start"],
                            "draft_source_iou": iou(row["caption_box"], box),
                            "strict": score_target(row, blocks)["correct"],
                            "source_line": score_target(fixed, blocks)["correct"],
                        }
                    )
    return {
        "version": VERSION,
        "worker": worker,
        "scope": "Development only. Visual series keys, PDFium first lines and separate ink + notation diagnostics. No change to frozen scores.",
        "charts": charts,
        "captions": captions,
        "formulas": formulas,
        "inline_outline_changes": changes,
        **({"layout_crops_replaced": replacements} if replacements else {}),
        "inline_drafts": len(drafts),
        "gaps_only": gap_totals(gaps),
        "with_layout": gap_totals(combined),
        "layout_engine": doc["config"]["engine"],
        "layout_calls": scores["calls"],
        "layout_benchmark": scores["benchmark"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("labels", "root", "output", "inline_labels"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    save(args.root / "source-audit.json", audit(**vars(args)))
