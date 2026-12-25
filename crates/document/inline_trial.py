"""Prepare or audit the separate small-model-only inline routing probe."""

import argparse
import json
from pathlib import Path

import pypdfium2 as pdf
from fresh import VERSION, load_rows, render_hash, save, verify_packet
from reference import require
from review_packet import digest
from score import read_page


def probe(labels, root, output, prepare):
    rows = load_rows(labels)
    indices = [i for i, row in enumerate(rows) if row["kind"] == "equation"]
    verify_packet(root)
    source = output / "eq.pdf"
    if prepare:
        output.mkdir()
        with (
            pdf.PdfDocument(root / "input.pdf") as doc,
            pdf.PdfDocument.new() as sample,
        ):
            sample.import_pages(doc, pages=indices)
            sample.save(source)
        return
    pages = json.loads((root / "manifest.json").read_text())["pages"]
    with pdf.PdfDocument(source) as doc:
        require(
            len(doc) == len(indices)
            and all(
                render_hash(doc, i) == pages[index]["rgb_sha256"]
                for i, index in enumerate(indices)
            ),
            "wrong equation pages",
        )
    folder = output / "inline"
    run = json.loads((folder / "document.json").read_text())
    engine = run["config"]["engine"]
    require(
        run["complete"]
        and len(run["pages"]) == len(indices)
        and run["config"]["source_sha256"] == digest(source)
        and engine["mode"] == "adaptive"
        and engine["ocr"] == "tesseract"
        and engine["device"] == "cpu"
        and set(engine["models"])
        == {"PP-FormulaNet_plus-S", "tesseract", "eng.traineddata"},
        "unexpected probe",
    )
    counts = []
    for i, index in enumerate(indices):
        page = read_page(folder, run, i)
        decisions = page["decisions"]
        gaps = {
            j for j, d in enumerate(decisions) if d["reason"] == "inline vector gap"
        }
        candidates = [b for b in page["blocks"] if b.get("decision") in gaps]
        require(
            len(gaps) <= 3
            and all(
                b["review"]
                and b["kind"] == "equation"
                and "cell_bbox" in decisions[b["decision"]]
                for b in candidates
            ),
            "unlinked or unreviewed prediction",
        )
        counts.append(
            {
                "page": rows[index]["page"],
                "gaps": len(gaps),
                "calls": sum(decisions[j].get("cached") is False for j in gaps),
                "review_candidates": len(candidates),
            }
        )
    bench = json.loads((folder / "benchmark.json").read_text())
    save(
        output / "inline-summary.json",
        {
            "version": VERSION,
            "scope": "Unlabeled inline gaps on equation pages, no layout model or verifier",
            "worker": run["config"]["worker"],
            "engine": engine,
            "page_seconds": bench["page_seconds"],
            "pages": counts,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--prepare", action="store_true")
    probe(**vars(parser.parse_args()))
