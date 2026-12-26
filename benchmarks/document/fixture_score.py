"""Score the small shared fixture separately from the M1b reference set."""

import argparse
import json
from pathlib import Path

from benchmark_v2 import grid
from score import file_hash, normalize, read_page


def load_fixture(folder, expected_hash):
    if folder.is_file():
        header, load, *pages = map(json.loads, folder.read_text().splitlines())
        if (
            header["source_sha256"] != expected_hash
            or header["count"] != 4
            or "load_seconds" not in load
            or [p["index"] for p in pages] != list(range(4))
        ):
            raise ValueError(f"Expected a complete fixture stream in {folder}")
        return header["mode"], header["image"], pages
    doc = json.loads((folder / "document.json").read_text())
    if (
        not doc["complete"]
        or len(doc["pages"]) != 4
        or doc["config"]["source_sha256"] != expected_hash
        or file_hash(folder / "source.pdf") != expected_hash
    ):
        raise ValueError(f"Expected a complete fixture run in {folder}")
    pages = [read_page(folder, doc, i) for i in range(4)]
    return doc["config"]["engine"]["mode"], doc["config"]["worker"], pages


def score(image, pages):
    rows = [
        ["Year", "Revenue", "Income"],
        ["2022", "$120M", "$15M"],
        ["2023", "$135M", "($8M)"],
    ]
    tables = [grid(b, {})[0] for b in pages[1]["blocks"] if b["kind"] == "table"]
    actual = tables[0] if len(tables) == 1 else []
    cells = sum(
        i < len(actual) and j < len(actual[i]) and actual[i][j] == value
        for i, row in enumerate(rows)
        for j, value in enumerate(row)
    )

    def contains(index, text):
        return any(
            text in normalize(b["content"])
            for b in pages[index]["blocks"]
            if b["kind"] == "text"
        )

    return {
        "image": image,
        "digital_sentence": contains(0, "Revenue increased by 20 percent."),
        "raster_sentence": contains(2, "Inventory rose in March."),
        "correct_table_cells_of_9": cells,
        "equation_labeled": any(b["kind"] == "equation" for b in pages[0]["blocks"]),
        "bar_chart_labeled": any(b["kind"] == "chart" for b in pages[3]["blocks"]),
        "other_pages_labeled_chart": sum(
            any(b["kind"] == "chart" for b in p["blocks"]) for p in pages[:3]
        ),
        "seconds": [round(p["seconds"], 2) for p in pages],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("folders", nargs="+", type=Path)
    args = parser.parse_args()
    digest = file_hash(args.fixture)
    results = {}
    for folder in args.folders:
        mode, image, pages = load_fixture(folder, digest)
        if mode in results:
            raise ValueError(f"Duplicate engine {mode}")
        results[mode] = score(image, pages)
    print(
        json.dumps(
            {"source_sha256": digest, "results": results}, indent=2, sort_keys=True
        )
    )
