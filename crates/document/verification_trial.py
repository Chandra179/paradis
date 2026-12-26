"""Replay selective verification on the pinned reserve pilot, with optional CPU inference."""

import argparse
import hashlib
import json
import math
import time
from pathlib import Path

import pdfplumber
from adaptive import paddle_adapter, verification_reason
from reference import require
from reserve import verify_packet
from review_packet import digest
from score import read_page, score_target

DOCUMENT = "9216a7f32973b86bf8bb17a1bb74fead823ae1f7f05ccb82c6733fe75dc41a4c"
MODEL = "PP-FormulaNet_plus-L"


def candidates(root, rows):
    folder = root / "selective"
    manifest = folder / "document.json"
    require(digest(manifest) == DOCUMENT, "expected original reserve predictions")
    doc = json.loads(manifest.read_text())
    source = root / "input.pdf"
    require(digest(source) == doc["config"]["source_sha256"], "wrong pilot PDF")
    with pdfplumber.open(source) as pdf:
        for i, row in enumerate(rows):
            page = read_page(folder, doc, i)
            decisions = page["decisions"]
            checks = {
                d["first_decision"]: (k, d)
                for k, d in enumerate(decisions)
                if d["task"] == "verify_formula"
            }
            blocks = {
                b["decision"]: b
                for b in page["blocks"]
                if b["kind"] == "equation" and "decision" in b
            }
            target = None
            if row["kind"] == "equation":
                (match,) = score_target(row, page["blocks"])["matches"][0]["blocks"]
                target = page["blocks"][match]["decision"]
            image = None
            for j, d in enumerate(decisions):
                if d["task"] != "formula":
                    continue
                if image is None:
                    image = (
                        pdf.pages[i].to_image(resolution=216).original.convert("RGB")
                    )
                    require(
                        page["crop"] == [0, 0, 612, 792] and image.size == (1836, 2376),
                        "unexpected pilot geometry",
                    )
                x, y, r, b = d["region"]
                crop = image.crop(
                    (
                        math.floor(3 * x),
                        math.floor(3 * y),
                        math.ceil(3 * r),
                        math.ceil(3 * b),
                    )
                )
                k, check = checks.get(j, (j, {}))
                old = blocks[k]["content"]
                small = check.get("small_prediction", old)
                yield (
                    {
                        "key": f"{i}-{j}",
                        "page": row["page"],
                        "region": d["region"],
                        "sha256": hashlib.sha256(crop.tobytes()).hexdigest(),
                        "layout_score": d["layout_score"],
                        "small": small,
                        "before": old,
                        "prior_seconds": check.get("seconds", 0),
                        "reason": verification_reason(small, d["layout_score"]),
                    },
                    crop,
                    row if k == target else None,
                )


def infer(models, items, out):
    predict = paddle_adapter(
        "formula",
        {
            "formula_recognition_model_name": MODEL,
            "formula_recognition_model_dir": str(models / MODEL),
        },
        "cpu",
    )
    with (out / "extra.jsonl").open("x") as stream:
        for item, crop, _ in items:
            if item["reason"] and not item["prior_seconds"]:
                start = time.monotonic()
                latex = list(predict(crop))[0][2]
                result = {
                    "key": item["key"],
                    "sha256": item["sha256"],
                    "latex": latex,
                    "seconds": time.monotonic() - start,
                }
                print(json.dumps(result), file=stream, flush=True)


def replay(items, extra):
    records = []
    summary = {
        "scope": "Reserve-1 development replay. AI drafts only. Mixed prior and new verifier timings, excluding new model startup.",
        "document_sha256": DOCUMENT,
        "model": MODEL,
        "regions": len(items),
    }
    for side in ("before", "after"):
        summary[side] = {
            "calls": 0,
            "seconds": 0,
            "strict": 0,
            "presentation": 0,
            "missed_without_check": 0,
        }
    summary.update(targets=0, added=0, removed=0, removed_with_changed_output=0)
    for item, _, row in items:
        old = item["prior_seconds"]
        seconds = 0
        after = item["small"]
        if item["reason"]:
            if old:
                seconds = old
                after = item["before"]
            else:
                summary["added"] += 1
                result = extra.pop(item["key"])
                require(result["sha256"] == item["sha256"], "wrong crop")
                seconds = result["seconds"]
                require(
                    math.isfinite(seconds) and seconds > 0 and result["latex"],
                    "invalid inference",
                )
                after = result["latex"]
        elif old:
            summary["removed"] += 1
            summary["removed_with_changed_output"] += int(after != item["before"])
        item.update(after=after, replay_seconds=seconds)
        summary["targets"] += int(row is not None)
        for side, cost in (("before", old), ("after", seconds)):
            stats = summary[side]
            stats["calls"] += int(cost > 0)
            stats["seconds"] += cost
            if row:
                block = {
                    "kind": "equation",
                    "bbox": row["box"],
                    "content": item[side],
                    "review": True,
                }
                score = score_target(row, [block])
                match = score["formula_audit"]["presentation_match"]
                stats["strict"] += score["correct"]
                stats["presentation"] += int(match)
                stats["missed_without_check"] += int(not match and not cost)
                item[side + "_score"] = {
                    "strict": score["correct"],
                    "presentation": match,
                }
                item["reference"] = row["latex"]
        records.append(item)
    require(not extra and summary["targets"] == 3, "unmatched predictions or targets")
    for side in ("before", "after"):
        summary[side]["seconds"] = round(summary[side]["seconds"], 3)
    return summary, records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("books", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--models",
        type=Path,
        help="Generate fresh extra.jsonl instead of reusing saved predictions",
    )
    args = parser.parse_args()
    root = args.books / "reserve-1"
    items = list(candidates(root, verify_packet(root, args.books)))
    out = args.output
    out.mkdir(exist_ok=True)
    if args.models:
        infer(args.models, items, out)
    extra = {}
    for line in (out / "extra.jsonl").read_text().splitlines():
        result = json.loads(line)
        require(result["key"] not in extra, "duplicate prediction")
        extra[result["key"]] = result
    summary, records = replay(items, extra)
    for item, crop, _ in items:
        crop.save(out / (item["key"] + ".png"))
    for name, data in (("summary", summary), ("records", records)):
        (out / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
