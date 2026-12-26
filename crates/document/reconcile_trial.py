"""Replay automatic reconciliation independently of the frozen chart references."""

import json
import sys
from collections import Counter
from pathlib import Path

from reconcile import audit

FRESH = {
    "db515": "f6045a215e2857eda5df83add01edb9ddae62c7cffcea442e94c57b09f487871",
    "db516": "3f1be586396ea8cd1e9910b117a4a244ff5c705476750f62fd5f60baf2873a1f",
    "cpi_01152025": "4ecd75afc137c99301a8699d5ed97698a61b3a0f6f631a3dc73ed57b43c73abc",
    "empsit_01072022": "6a859fc5b2c101f6eaa62cb58bf8552409d02698a2a0431483db09dab7048b47",
}


def replay(previous, trial):
    reference = {
        (r["target"]["report"], r["target"]["page"]): r["chart"]["readings"]
        for r in json.loads((previous / "scores.json").read_text())
    }
    reports = {}
    for name in [*(f"run{n}" for n in sorted({k[0] for k in reference})), *FRESH]:
        fresh = name in FRESH
        run = (trial if fresh else previous) / name
        report = audit(run)
        saved = run / "reconciliation.json" if fresh else trial / f"{name}.json"
        if report != json.loads(saved.read_text()) or (
            fresh and report["source_sha256"] != FRESH[name]
        ):
            raise ValueError(f"Replay differs for {name}")
        metrics = Counter(
            pages=report["pages"],
            charts=len(report["charts"]),
            agree=0,
            conflict=0,
            unresolved=0,
        )
        metrics.update(report["totals"])
        reasons = Counter()
        for chart in report["charts"]:
            rows = chart["rows"]
            reasons.update(r["reason"] for r in rows if "reason" in r)
            metrics["paired"] += int("table_page" in chart)
            metrics["complete"] += int(
                bool(rows) and all(r["status"] == "agree" for r in rows)
            )
            if not fresh:
                frozen = reference.pop((int(name[3:]), chart["page"]))
                for expected, observed in zip(frozen, rows, strict=True):
                    if any(
                        expected[key] != value for key, value in observed["bar"].items()
                    ):
                        raise ValueError("Chart changed")
                    if observed["status"] == "agree":
                        metrics["also_passed_axis_check"] += int(expected["axis_match"])
        reports[name] = {**metrics, "reasons": dict(reasons)}
    if reference:
        raise ValueError("Missing charts")
    return reports


if __name__ == "__main__":
    print(json.dumps(replay(Path(sys.argv[1]), Path(sys.argv[2])), indent=2))
