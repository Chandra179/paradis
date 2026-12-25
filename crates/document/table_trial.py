"""Check paired adaptive Paddle table runs on a subset of m1b-dev-3."""

import argparse
import json
from pathlib import Path

import pypdfium2 as pdf
from fresh import VERSION, load_rows, render_hash, save, score_run
from reference import ACCOUNTING, require
from score import read_page

PAGES = (654, 826, 860, 637)


def compare(root, labels):
    manifest = json.loads(
        (
            Path(__file__).resolve().parents[2] / "docs/results/m1b-dev-3.json"
        ).read_text()
    )
    hashes = {
        r["page"]: r["rgb_sha256"] for r in manifest["pages"] if r["book"] == ACCOUNTING
    }
    targets = {r["page"]: r for r in load_rows(labels) if r["book"] == ACCOUNTING}
    source = root / "probe.pdf"
    with pdf.PdfDocument(source) as doc:
        require(
            len(doc) == len(PAGES)
            and all(render_hash(doc, i) == hashes[n] for i, n in enumerate(PAGES)),
            "wrong probe pages",
        )
    runs = {}
    snapshots = []
    engines = []
    regions = []
    for name in ("before", "after"):
        folder = root / ("serial-" + name)
        doc = json.loads((folder / "document.json").read_text())
        engine = doc["config"]["engine"]
        require(
            engine["mode"] == "adaptive"
            and engine["ocr"] == "paddle"
            and engine["device"] == "cpu",
            "unexpected engine",
        )
        engines.append(engine)
        results = score_run(folder, source, [targets[n] for n in PAGES])
        require(results["benchmark"]["reused_pages"] == 0, "reused pages")
        pages = []
        snapshot = []
        detected = []
        for i, n in enumerate(PAGES):
            page = read_page(folder, doc, i)
            tables = [d for d in page["decisions"] if d["task"] == "table"]
            require(
                tables
                and all(
                    d["status"]
                    in ("candidate", "native retained", "skipped", "no new result")
                    for d in tables
                ),
                "table inference failed",
            )
            detected.append([d["region"] for d in tables])
            pages.append(
                {
                    "page": n,
                    "statuses": [d["status"] for d in tables],
                    "table_seconds": sum(d.get("seconds", 0) for d in tables),
                }
            )
            snapshot.append(page["blocks"])
        regions.append(detected)
        snapshots.append(snapshot)
        runs[name] = {
            "worker": doc["config"]["worker"],
            "pages": pages,
            "calls": results["calls"],
            "table": results["categories"]["table"],
            "page_seconds": results["benchmark"]["page_seconds"],
            "peak_rss_kib": results["benchmark"]["worker_peak_rss_kib"],
        }
    require(engines[0] == engines[1], "engine mismatch")
    require(regions[0] == regions[1], "layout detections changed")
    require(runs["before"]["worker"] != runs["after"]["worker"], "same worker")
    return {
        "version": VERSION,
        "scope": "four development pages, serial CPU runs, OMP_THREAD_LIMIT=1",
        "identical_table_regions": True,
        "identical_blocks": snapshots[0] == snapshots[1],
        "runs": runs,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("labels", type=Path)
    args = parser.parse_args()
    save(args.folder / "table-trial.json", compare(args.folder, args.labels))
