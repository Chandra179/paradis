"""Restore the M1b evidence archive to a new directory using only Python 3.11+."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "benchmarks/m1b"
DEFAULT_ASSETS = ROOT.parent / "paradis-assets/m1b"


def restore_files(out, assets=DEFAULT_ASSETS):
    names = [path.name for path in assets.iterdir()]
    out.mkdir(parents=True, exist_ok=False)
    for line in (ARCHIVE / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ")
        if Path(name).name != name:
            raise ValueError(name)
        target = out / name
        pieces = sorted(n for n in names if n.startswith(name + ".part-")) or [name]
        with target.open("xb") as dest:
            for piece in pieces:
                directory = ARCHIVE if target.suffix == ".log" else assets
                with (directory / piece).open("rb") as src:
                    shutil.copyfileobj(src, dest)
        with target.open("rb") as src:
            if hashlib.file_digest(src, "sha256").hexdigest() != digest:
                raise ValueError(f"SHA-256 mismatch for {name}")
        if target.suffix == ".zip":
            with ZipFile(target) as packet:
                if bad := packet.testzip():
                    raise ValueError(f"Corrupt member {name}/{bad}")


def unpack(out):
    for name in (
        "reports",
        "runs",
        "candidate-2",
        "dev-3-input",
        "reserve-1",
        "verification-1",
        "formula-audit-1",
        "paddle-matrix-1",
        "routing-1",
        "coverage-1",
        "bars-1",
        "bar-types-1",
        "reconcile-1",
        "exit-1",
        "source-check-1",
        "benchmark-v2",
        "geometry-1",
        "retry-1",
        "native-rows-1",
    ):
        with ZipFile(out / f"{name}.zip") as packet:
            packet.extractall(out / name)
    runs = out / "runs"
    with ZipFile(out / "M1b-reference-pack.zip") as packet:
        for member in packet.namelist():
            if member.startswith("inputs/"):
                packet.extract(member, runs)
    (runs / "inputs").rename(runs / "m1b-inputs")

    # The original CLI copied its input into each run. Store each PDF only once.
    for pdf in (runs / "m1b-inputs").glob("*.pdf"):
        for mode in ("native", "adaptive", "paddle"):
            shutil.copyfile(pdf, runs / f"m1b-{mode}" / pdf.stem / "source.pdf")
        for mode in ("native", "adaptive"):
            for trial in (
                "exit-1",
                "benchmark-v2",
                "geometry-1",
                "retry-1",
                "native-rows-1",
            ):
                shutil.copyfile(pdf, out / trial / mode / pdf.stem / "source.pdf")
    shutil.copyfile(
        runs / "m1b-inputs/calculus-volume-1.pdf", out / "exit-1/resumed/source.pdf"
    )
    for source, folders in [
        (out / "principles-finance.pdf", ["full"]),
        (out / "sample.pdf", ["sample-native", "sample-paddle", "ad50"]),
        (runs / "hybrid.pdf", ["hybrid", "ad1", "ad2", "ad-review"]),
        (runs / "crops.pdf", ["structure"]),
    ]:
        for folder in folders:
            shutil.copyfile(source, runs / folder / "source.pdf")


def check_overlap(out):
    results = ROOT / "docs/results"
    candidate = json.loads((results / "m1b-candidate-2.json").read_text())
    dev = json.loads((results / "m1b-dev-3.json").read_text())
    reference = json.loads((out / "reports/M1b-reference.json").read_text())

    def pages(data):
        return {(row["book"], row["page"]) for row in data["pages"]}

    frozen = pages(reference)
    reserve = {(book, n) for book, nums in dev["reserve"].items() for n in nums}
    for label, sample in [("candidate", pages(candidate)), ("development", pages(dev))]:
        print(f"Frozen overlap with {label}: {sorted(frozen & sample)}")
    overlap = reserve & (frozen | pages(candidate) | pages(dev))
    if overlap:
        raise ValueError(f"Reserve pages already used: {sorted(overlap)}")
    print(f"Checked {len(reserve)} reserve pages against all three sets.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument(
        "--assets",
        type=Path,
        default=DEFAULT_ASSETS,
        help="Directory of PDF and ZIP pieces (default: ../paradis-assets/m1b)",
    )
    args = parser.parse_args()
    output = args.destination
    if not args.assets.is_dir():
        parser.error(
            f"Missing M1b assets at {args.assets}. Supply the archive directory with --assets."
        )
    restore_files(output, args.assets)
    unpack(output)
    check_overlap(output)
