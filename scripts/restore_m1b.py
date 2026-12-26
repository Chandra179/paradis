"""Restore the M1b evidence archive to a new directory using only Python 3.11+."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "benchmarks/m1b"
REVISION = "ca87093270cf581feed19d6372a064148f970984"


def restore_files(out, assets=None):
    if assets is None:
        tree = f"{REVISION}:benchmarks/m1b"
        names = subprocess.check_output(
            ["git", "ls-tree", "--name-only", tree], cwd=ROOT, text=True
        ).splitlines()
    else:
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
                if assets is None and target.suffix != ".log":
                    subprocess.run(
                        ["git", "show", f"{tree}/{piece}"],
                        cwd=ROOT,
                        stdout=dest,
                        check=True,
                    )
                else:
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


def rescore(out):
    subprocess.run(
        [
            sys.executable,
            ROOT / "crates/document/check_packet.py",
            out / "reserve-1.zip",
        ],
        check=True,
    )
    runs = out / "runs"
    for name in ("native", "adaptive", "paddle", "exit-1-native", "exit-1-adaptive"):
        trial = name.startswith("exit-1-")
        mode = name.removeprefix("exit-1-")
        directory = out / "exit-1" / mode if trial else runs / f"m1b-{mode}"
        result = subprocess.check_output(
            [
                sys.executable,
                ROOT / "crates/document/score.py",
                out / "reports/M1b-reference.json",
                runs / "m1b-inputs",
                directory,
                "--books",
                out,
                "--aggregate",
            ]
        )
        expected = ROOT / f"docs/results/m1b-{name}.json"
        if json.loads(result) != json.loads(expected.read_bytes()):
            raise ValueError(f"Aggregate differs from {expected}")
        print(f"Verified frozen {name} score.")
    resumed = out / "exit-1/resumed"
    clean = out / "exit-1/adaptive/calculus-volume-1"
    doc = json.loads((resumed / "document.json").read_text())
    benchmark = json.loads((resumed / "benchmark.json").read_text())
    if not doc["complete"] or len(doc["pages"]) != 5 or benchmark["reused_pages"] != 2:
        raise ValueError("Unexpected recovery checkpoint")
    for i, page in enumerate(doc["pages"]):
        name = f"pages/{i:05}.json"
        data = (resumed / name).read_bytes()
        if (
            page["path"] != name
            or hashlib.sha256(data).hexdigest() != page["sha256"]
            or json.loads(data)["blocks"]
            != json.loads((clean / name).read_bytes())["blocks"]
        ):
            raise ValueError(f"Recovery differs on {name}")
    print("Verified all five recovered page hashes and blocks against the clean run.")
    recount = subprocess.check_output(
        [sys.executable, ROOT / "crates/document/exit_audit.py", out]
    )
    if recount != (out / "source-check-1/results.json").read_bytes():
        raise ValueError("Source audit differs from archived recount")
    print("Verified exit-1 source audit for both CPU configurations.")
    for label in ("benchmark-v2", "geometry-1", "retry-1", "native-rows-1"):
        trial = out / label
        scored = out / (label + "-replay")
        scripts = ["benchmark_v2.py"]
        files = ["summary.json", "pages.json"]
        if label == "geometry-1":
            scripts.append("geometry_trial.py")
            files.extend(["comparison.json", "tables.json"])
        for script in scripts:
            subprocess.run(
                [sys.executable, ROOT / "crates/document" / script, out, trial, scored],
                check=True,
            )
        for name in files:
            if (scored / name).read_bytes() != (trial / name).read_bytes():
                raise ValueError(f"{label} replay differs from {name}")
            if name in ("summary.json", "comparison.json"):
                suffix = "-comparison" if name == "comparison.json" else ""
                if (scored / name).read_bytes() != (
                    ROOT / "docs/results" / f"m1b-{label}{suffix}.json"
                ).read_bytes():
                    raise ValueError(f"{label} differs from published {name}")
        print(f"Verified {label} metrics and page diagnostics.")
    trial = out / "native-rows-1"
    rows = subprocess.check_output(
        [sys.executable, ROOT / "crates/document/rows_trial.py", out, trial]
    )
    if (
        rows != (trial / "scores.json").read_bytes()
        or rows != (ROOT / "docs/results/m1b-native-rows-1-scores.json").read_bytes()
    ):
        raise ValueError("Native row evidence differs from saved scores")
    print("Verified native row recovery, OCR comparison and word evidence.")
    trial = out / "retry-1"
    retry = subprocess.check_output(
        [sys.executable, ROOT / "crates/document/retry_trial.py", out, trial]
    )
    if (
        retry != (trial / "diagnostics.json").read_bytes()
        or retry != (ROOT / "docs/results/m1b-retry-1-diagnostics.json").read_bytes()
    ):
        raise ValueError("Retry diagnostics differ from archived scores")
    print("Verified selective retries and new report cells.")
    pilot = out / "reserve-1"
    subprocess.run(
        [sys.executable, ROOT / "crates/document/reserve.py", pilot, out], check=True
    )
    expected = ROOT / "docs/results/m1b-reserve-1.json"
    if json.loads((pilot / "summary.json").read_bytes()) != json.loads(
        expected.read_bytes()
    ):
        raise ValueError(f"Aggregate differs from {expected}")
    print("Verified reserve pilot scores.")
    archive = out / "verification-1"
    replay = out / "verification-replay"
    replay.mkdir()
    shutil.copyfile(archive / "extra.jsonl", replay / "extra.jsonl")
    subprocess.run(
        [sys.executable, ROOT / "crates/document/verification_trial.py", out, replay],
        check=True,
    )
    for name in ("summary.json", "records.json"):
        if (replay / name).read_bytes() != (archive / name).read_bytes():
            raise ValueError(f"Formula replay differs from {name}")
    if (replay / "summary.json").read_bytes() != (
        ROOT / "docs/results/m1b-verification-1.json"
    ).read_bytes():
        raise ValueError("Formula replay differs from published scores")
    print("Verified formula replay and individual decisions.")
    audit = out / "formula-audit-1"
    checked = out / "audit-replay"
    subprocess.run(
        [
            sys.executable,
            ROOT / "crates/document/formula_audit.py",
            out,
            audit,
            checked,
        ],
        check=True,
    )
    for name in ("summary.json", "records.json"):
        if (checked / name).read_bytes() != (audit / name).read_bytes():
            raise ValueError(f"Formula audit differs from {name}")
    if (checked / "summary.json").read_bytes() != (
        ROOT / "docs/results/m1b-formula-audit-1.json"
    ).read_bytes():
        raise ValueError("Formula audit differs from published scores")
    print("Verified formula audit and fresh crop predictions.")
    matrix = out / "paddle-matrix-1"
    scored = out / "matrix-replay"
    subprocess.run(
        [
            sys.executable,
            ROOT / "crates/document/paddle_matrix.py",
            out,
            matrix,
            scored,
        ],
        check=True,
    )
    for name in ("summary.json", "scores.json"):
        if (scored / name).read_bytes() != (matrix / name).read_bytes():
            raise ValueError(f"Paddle matrix differs from {name}")
    if (scored / "summary.json").read_bytes() != (
        ROOT / "docs/results/m1b-paddle-matrix-1.json"
    ).read_bytes():
        raise ValueError("Paddle matrix differs from published scores")
    print("Verified Paddle matrix and individual recognition scores.")
    routing = out / "routing-1"
    scored = out / "routing-replay"
    subprocess.run(
        [
            sys.executable,
            ROOT / "crates/document/routing_trial.py",
            out,
            routing,
            scored,
        ],
        check=True,
    )
    for name in ("summary.json", "scores.json"):
        if (scored / name).read_bytes() != (routing / name).read_bytes():
            raise ValueError(f"Routing pilot differs from {name}")
    if (scored / "summary.json").read_bytes() != (
        ROOT / "docs/results/m1b-routing-1.json"
    ).read_bytes():
        raise ValueError("Routing pilot differs from published scores")
    print("Verified routing pilot and individual recognition scores.")
    coverage = out / "coverage-1"
    scored = out / "coverage-replay"
    subprocess.run(
        [
            sys.executable,
            ROOT / "crates/document/coverage_trial.py",
            coverage,
            routing,
            scored,
        ],
        check=True,
    )
    for name in ("scores.json", "summary.json"):
        if (scored / name).read_bytes() != (coverage / name).read_bytes():
            raise ValueError(f"Coverage trial differs from {name}")
    if (scored / "summary.json").read_bytes() != (
        ROOT / "docs/results/m1b-coverage-1.json"
    ).read_bytes():
        raise ValueError("Coverage trial differs from published scores")
    print("Verified CDC chart and math formatting diagnostics.")
    for name, script in (
        ("bars-1", "bar_trial.py"),
        ("bar-types-1", "bar_types_trial.py"),
        ("bar-types-1/first", "bar_types_trial.py"),
    ):
        bars = out / name
        scored = out / (name.replace("/", "-") + "-replay")
        subprocess.run(
            [sys.executable, ROOT / "crates/document" / script, bars, scored],
            check=True,
        )
        for file in ("scores.json", "summary.json"):
            if (scored / file).read_bytes() != (bars / file).read_bytes():
                raise ValueError(f"{name} replay differs from {file}")
        published = ROOT / "docs/results" / f"m1b-{name.replace('/', '-')}.json"
        if (scored / "summary.json").read_bytes() != published.read_bytes():
            raise ValueError(f"{name} scores differ from published report")
        print(f"Verified {name} vector bar associations and values.")

    summary = subprocess.check_output(
        [
            sys.executable,
            ROOT / "crates/document/reconcile_trial.py",
            out / "bar-types-1",
            out / "reconcile-1",
        ]
    )
    if summary != (ROOT / "docs/results/m1b-reconcile-1.json").read_bytes():
        raise ValueError("Reconciliation replay differs from published scores")
    print("Verified chart-to-table reconciliation.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument(
        "--rescore",
        action="store_true",
        help="Check all archived M1b scores with the extraction environment",
    )
    parser.add_argument(
        "--assets",
        type=Path,
        help="Local directory of original PDF and ZIP pieces instead of Git history",
    )
    args = parser.parse_args()
    output = args.destination
    restore_files(output, args.assets)
    unpack(output)
    check_overlap(output)
    if args.rescore:
        rescore(output)
