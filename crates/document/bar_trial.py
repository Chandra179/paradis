"""Replay automatic vector bar associations. No label input reaches the CLI."""

import argparse
import json
from collections import Counter
from itertools import product
from pathlib import Path

import pdfplumber
from coverage_trial import REPORTS
from fresh import save
from reference import require
from review_packet import digest
from score import read_page

SOURCES = {
    **REPORTS,
    510: ("bd109b0ad2690f55cdcdf0cdea8aaf5ddaf1d010a5b49e6e0b7b3d33d0fa3baf", 10),
    511: ("298d048e5a2e4d02ddc0c5930df608c87ff6e5181851f5b8af68dd1c538b8428", 11),
    512: ("46a4e67cf695c19f3211cdfdab3f6d67aebe5b29b19b8308a77fd067d7b64d81", 9),
    513: ("ffde65d0479c00920c77be2d2603a9fb64a49205ee24e4c7cd03e8d325265e82", 10),
}
TARGETS = "5e780615b8550986506a1cb2a77049d4cbab13d4b4b4fccf24b6e4fd5763dd80"


def measure(ref, chart):
    rows = chart["readings"] if chart else []
    expected = dict(
        zip(product(ref["groups"], ref["series"]), ref["values"], strict=True)
    )
    keys = Counter((r["category"], r["series"]) for r in rows)
    associated = 0
    for r in rows:
        key = r["category"], r["series"]
        r["matched"] = bool(
            keys[key] == 1
            and key in expected
            and expected[key] == r["value"]
            and chart["unit"] == ref["unit"]
        )
        associated += r["matched"]
    return Counter(
        targets=len(expected),
        readings=len(rows),
        named_correct=associated,
        value_only=sum(
            (Counter(r["value"] for r in rows) & Counter(expected.values())).values()
        ),
        retries=sum(r["retried"] for r in rows),
        disagreements=sum(r["raw"] != r["value"] for r in rows),
        marked=sum(bool(r["markers"]) for r in rows),
        complete=int(associated == len(expected) == len(rows)),
    )


def replay(folder, out, *, sources=SOURCES, targets_hash=TARGETS, measure_fn=measure):
    require(digest(folder / "targets.json") == targets_hash, "changed targets")
    refs = json.loads((folder / "targets.json").read_text())
    targets = {(t["report"], t["page"]): t for t in refs}
    totals = Counter(charts=len(refs), non_target_proposals=0)
    records = []
    per_report = {}
    for n, (sha, count) in sources.items():
        root = folder / f"run{n}"
        doc = json.loads((root / "document.json").read_text())
        require(
            doc["complete"]
            and digest(root / "source.pdf") == sha == doc["config"]["source_sha256"]
            and len(doc["pages"]) == count,
            "wrong source",
        )
        stats = Counter(pages=count)
        with pdfplumber.open(root / "source.pdf") as pdf:
            for i in range(count):
                page = read_page(root, doc, i)
                candidates = [
                    b for b in page["blocks"] if b.get("provider") == "vector bars"
                ]
                require(
                    len(candidates) <= 1
                    and all(
                        b["review"]
                        and page["decisions"][b["decision"]]["provider"]
                        == "vector bars"
                        for b in candidates
                    ),
                    "unexpected candidates",
                )
                if (n, i + 1) not in targets:
                    stats["non_target_proposals"] += len(candidates)
                    continue
                ref = targets[n, i + 1]
                words = [
                    w["text"].lstrip("†‡")
                    for w in pdf.pages[ref["appendix"] - 1].extract_words()
                ]
                if n == 507 and i == 0:
                    words.extend(
                        f"{int(v.replace(',', '')) / 1e6:.3f}"
                        for v in words.copy()
                        if v.count(",") == 2 and v.replace(",", "").isdigit()
                    )
                missing = Counter(ref["values"]) - Counter(words)
                require(not missing, f"check appendix {n}/{i + 1} {missing}")
                chart = json.loads(candidates[0]["content"]) if candidates else None
                stats["proposed"] += len(candidates)
                metrics = measure_fn(ref, chart)
                stats.update(metrics)
                records.append(
                    {"target": ref, "chart": chart, "metrics": dict(metrics)}
                )
        per_report[str(n)] = dict(stats)
        totals.update(stats)
    out.mkdir(exist_ok=True)
    save(
        out / "summary.json",
        {
            "scope": "CDC development bar charts, AI draft associations",
            "totals": dict(totals),
            "reports": per_report,
        },
    )
    save(out / "scores.json", records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    replay(args.folder, args.out)
