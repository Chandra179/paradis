"""Isolate localization and formula recognition on the private development packet."""

import argparse
import json
import math
from pathlib import Path
from time import monotonic

import pypdfium2 as pdf
from adaptive import needs_verification, paddle_adapter
from fresh import VERSION, load_rows, save, verify_packet
from reference import POLICY, require
from score import formula_tokens, iou, score_target


def crop(image, box):
    x, y, r, b = [v * d for v, d in zip(box, image.size * 2, strict=True)]
    return image.crop((math.floor(x), math.floor(y), math.ceil(r), math.ceil(b)))


def alias_tokens(latex):
    """Post-hoc notation diagnostic only. No algebra or broad brace removal."""
    tokens = [t for t in formula_tokens(latex) if t != r"\displaystyle"]
    operators = ("ln", "cos", "sin", "tan", "log", "exp")
    aliases = {
        (r"\operatorname", "*", "{", "l", "i", "m", "}"): (r"\lim",),
        (r"\mathrm", "{", "a", "n", "d", "}"): (r"\text", "{", "a", "n", "d", "}"),
        ("^", "{", "*", "}"): ("^", "*"),
    }
    for op in operators:
        aliases[(r"\operatorname", "{", *op, "}")] = ("\\" + op,)
    for letter in set(tokens):
        if len(letter) != 1 or not letter.isalpha():
            continue
        for command, normal in (
            (r"\overline", r"\bar"),
            (r"\widehat", r"\hat"),
            (r"\hat", r"\hat"),
            (r"\vec", r"\vec"),
        ):
            prefix = (r"\mathbf",) if normal in (r"\hat", r"\vec") else ()
            replacement = (normal, "{", letter, "}")
            aliases[(command, "{", *prefix, "{", letter, "}", "}")] = replacement
            aliases[(command, "{", letter, "}")] = replacement
    out = []
    lengths = sorted({len(key) for key in aliases}, reverse=True)
    for token in tokens:
        out.append(token)
        if token != "}":
            continue
        for size in lengths:
            replacement = aliases.get(tuple(out[-size:]))
            if replacement:
                out[-size:] = replacement
                break
        # Drop a group around a named function following a coefficient.
        if (
            len(out) >= 4
            and out[-4].isalnum()
            and out[-3] == "{"
            and out[-2] in {"\\" + op for op in operators}
            and out[-1] == "}"
        ):
            out[-3:] = [out[-2]]
    return out


def recognition(row, latex):
    block = {"kind": "equation", "bbox": row["box"], "content": latex, "review": True}
    score = score_target(row, [block])
    return (
        score["correct"],
        int(score["formula_audit"]["presentation_match"]),
        int(alias_tokens(latex) == alias_tokens(row["latex"])),
    )


def summarize(rows, records):
    require(
        [r["index"] for r in records]
        == [i for i, row in enumerate(rows) if row["kind"] == "equation"],
        "incomplete formula trial",
    )
    threshold = POLICY["minimum_region_iou"]
    result = {
        "version": VERSION,
        "scope": "CPU, 216 dpi, draft labels, highest-overlap detection per target, prediction seconds exclude model setup",
        "targets": len(records),
        "layout_seconds": sum(r["seconds"] for r in records),
        "formula_regions": sum(r["regions"] for r in records),
        "minimum_iou": threshold,
        "overlapping": 0,
        "localized": 0,
        "detected_exact_localized": 0,
        "detected_presentation_localized": 0,
        "detected_aliases_localized": 0,
        "localized_with_padding_pixels": {"3": 0, "6": 0},
        "overlap_by_page": [],
    }
    modes = {
        name: {"calls": 0, "seconds": 0, "exact": 0, "presentation": 0, "aliases": 0}
        for name in ("labelS", "labelL", "detectedS", "selectiveLabel")
    }
    bypass = checks = rescued = regressed = 0
    for record in records:
        row = rows[record["index"]]
        best = record["best"]
        overlap = iou(best[0], row["box"]) if best else 0
        localized = overlap >= threshold
        result["overlapping"] += int(bool(best))
        result["localized"] += int(localized)
        if best:
            # The pinned packet uses US Letter pages, rendered at 216 dpi.
            for pixels in result["localized_with_padding_pixels"]:
                dx, dy = int(pixels) / 1836, int(pixels) / 2376
                x, y, r, b = best[0]
                padded = [
                    max(0, x - dx),
                    max(0, y - dy),
                    min(1, r + dx),
                    min(1, b + dy),
                ]
                result["localized_with_padding_pixels"][pixels] += int(
                    iou(padded, row["box"]) >= threshold
                )
        result["overlap_by_page"].append(
            {"book": row["book"], "page": row["page"], "iou": round(overlap, 4)}
        )
        verify = needs_verification(record["labelS"]["latex"], None)
        checks += int(verify)
        scores = {}
        for name, metrics in modes.items():
            if name == "detectedS" and not best:
                continue
            source = (
                ("labelL" if verify else "labelS") if name == "selectiveLabel" else name
            )
            sample = record[source]
            exact, presentation, aliases = recognition(row, sample["latex"])
            scores[name] = presentation
            metrics["calls"] += 1
            metrics["seconds"] += sample["seconds"]
            metrics["exact"] += exact
            metrics["presentation"] += presentation
            metrics["aliases"] += aliases
            if name == "selectiveLabel" and verify:
                metrics["calls"] += 1
                metrics["seconds"] += record["labelS"]["seconds"]
            if name == "detectedS" and localized:
                result["detected_exact_localized"] += exact
                result["detected_presentation_localized"] += presentation
                result["detected_aliases_localized"] += aliases
        bypass += int(not verify and not scores["labelS"])
        rescued += int(not scores["labelS"] and scores["labelL"])
        regressed += int(scores["labelS"] and not scores["labelL"])
    result.update(
        modes=modes,
        checks=checks,
        bypassed_presentation_mismatches=bypass,
        large_only_presentation=rescued,
        small_only_presentation=regressed,
    )
    return result


def trial(labels, root, models, output):
    rows = load_rows(labels)
    verify_packet(root)
    output.mkdir()
    records = []
    for name in ("PP-DocLayout_plus-L", "PP-FormulaNet_plus-S", "PP-FormulaNet_plus-L"):
        layout = name.startswith("PP-Doc")
        key = "layout_detection" if layout else "formula_recognition"
        predict = paddle_adapter(
            "layout" if layout else "formula",
            {key + "_model_name": name, key + "_model_dir": str(models / name)},
            "cpu",
        )
        with pdf.PdfDocument(root / "input.pdf") as doc:
            for i, row in enumerate(rows):
                if row["kind"] != "equation":
                    continue
                page = doc[i]
                image = page.render(scale=3).to_pil().convert("RGB")
                page.close()
                require(image.size == (1836, 2376), "unexpected page dimensions")
                if layout:
                    start = monotonic()
                    boxes = [
                        (
                            [
                                float(v / d)
                                for v, d in zip(box, image.size * 2, strict=True)
                            ],
                            float(score),
                        )
                        for kind, box, _, score in predict(image)
                        if kind in ("formula", "display_formula")
                    ]
                    best = max(boxes, key=lambda p: iou(row["box"], p[0]), default=None)
                    records.append(
                        {
                            "index": i,
                            "seconds": monotonic() - start,
                            "regions": len(boxes),
                            "best": best if best and iou(row["box"], best[0]) else None,
                        }
                    )
                else:
                    record = next(r for r in records if r["index"] == i)
                    for source, box in [
                        ("label", row["box"]),
                        (
                            "detected",
                            record["best"][0]
                            if record["best"] and name.endswith("S")
                            else None,
                        ),
                    ]:
                        if box:
                            patch = crop(image, box)
                            start = monotonic()
                            latex = next(predict(patch))[2]
                            record[source + name[-1]] = {
                                "latex": latex,
                                "seconds": monotonic() - start,
                            }
                save(output / "predictions.json", records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("labels", "root", "models", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--rescore", action="store_true")
    args = parser.parse_args()
    if args.rescore:
        verify_packet(args.root)
    else:
        trial(args.labels, args.root, args.models, args.output)
    records = json.loads((args.output / "predictions.json").read_text())
    save(args.output / "summary.json", summarize(load_rows(args.labels), records))
