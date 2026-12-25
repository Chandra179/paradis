"""Run the M1b baselines and specialist comparisons on identical verified inputs."""

import argparse
import json
import os
import subprocess
from pathlib import Path

from reference import EDITIONS, load_release, prepare_inputs
from score import aggregate, evaluate


def configurations(models, empty):
    small = models / "PP-FormulaNet_plus-S"
    if not small.is_dir():
        raise FileNotFoundError(f"Missing selective benchmark model: {small}")
    yield "native", ["--mode", "native"]
    yield "tesseract", ["--mode", "adaptive", "--ocr", "tesseract", "--models", empty]
    yield "mobile", ["--mode", "paddle", "--models", models]
    yield "hybrid", ["--mode", "hybrid", "--models", models]
    yield "structure", ["--mode", "structure", "--models", models]
    paddle = ["--mode", "adaptive", "--ocr", "paddle", "--models"]
    large = empty.parent / "large-models"
    large.mkdir()
    for directory in models.iterdir():
        if directory.is_dir() and directory != small:
            (large / directory.name).symlink_to(
                directory.resolve(), target_is_directory=True
            )
    yield "paddle", [*paddle, large]
    yield "selective", [*paddle, models]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("books", type=Path)
    parser.add_argument("models", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    release = load_release(args.reference, args.books)
    args.output.mkdir()
    inputs = args.output / "inputs"
    prepare_inputs(release, args.books, inputs)
    empty = args.output / "empty"
    empty.mkdir()
    os.environ.update(
        OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1"
    )
    for name, options in configurations(args.models, empty):
        root = args.output / name
        root.mkdir()
        for book in EDITIONS:
            subprocess.run(
                [
                    "target/debug/paradis",
                    "extract",
                    inputs / (book + ".pdf"),
                    "--output",
                    root / book,
                    *options,
                ],
                check=True,
            )
        report = evaluate(release, inputs, root, args.books)
        for filename, data in [("score", report), ("aggregate", aggregate(report))]:
            (root / (filename + ".json")).write_text(
                json.dumps(data, indent=2, allow_nan=False) + "\n"
            )
        print(name, aggregate(report)["page_seconds"], flush=True)


if __name__ == "__main__":
    main()
