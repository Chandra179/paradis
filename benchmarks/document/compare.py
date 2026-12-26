"""Run one locally provisioned engine on the pinned subsets and reports."""

import argparse
import json
import subprocess
from pathlib import Path

from benchmark_v2 import benchmark
from financial import load, score_report
from reference import load_release
from score import file_hash


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--engine", default="docling-lite")
    parser.add_argument("--score-only", action="store_true")
    args = parser.parse_args()
    root, out = args.archive, args.output
    reports = root / "native-rows-1"
    sources = {p.stem: p for p in (root / "runs/m1b-inputs").glob("*.pdf")}
    kinds = ["original", "raster", "new", "new-raster"]
    for name in kinds:
        sources[name] = reports / "reports/native" / name / "source.pdf"
    metrics = {}
    images = set()
    for name, path in sources.items():
        folder = out / name
        if not args.score_only:
            subprocess.run(
                [
                    "target/debug/paradis",
                    "extract",
                    str(path),
                    "--engine",
                    args.engine,
                    "--output",
                    str(folder),
                ],
                check=True,
            )
        doc = json.loads((folder / "document.json").read_text())
        images.add(doc["config"]["worker"])
        if (
            len(images) != 1
            or not doc["complete"]
            or doc["config"]["engine"]["mode"] != args.engine
            or doc["config"]["source_sha256"] != file_hash(path)
            or file_hash(folder / "source.pdf") != file_hash(path)
        ):
            raise ValueError(name)
        metrics[name] = json.loads((folder / "benchmark.json").read_text())
    summary, _ = benchmark(
        root, out, load_release(root / "reports/M1b-reference.json", root)
    )
    summary["resources"] = metrics
    summary["reports"] = {}
    for name in kinds:
        labels = (
            reports / "holdout.json"
            if name.startswith("new")
            else root / "retry-1/fresh/labels.json"
        )
        cells = [
            cell
            for i, label in enumerate(json.loads(labels.read_text()))
            for cell in score_report(load(out / name, i), label)
        ]
        summary["reports"][name] = {
            "targets": len(cells),
            "placed": sum(c["placed"] for c in cells),
            "tokens": sum(c["token"] for c in cells),
        }
    (out / "comparison.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n"
    )


if __name__ == "__main__":
    main()
