"""Publish only identical balanced prefixes of the 400-crop benchmark."""

import argparse
import json
import zipfile
from pathlib import Path

from real_pages import report
from score import file_hash
from unimer import ENGINES, SHA, sample, score, sheets


def ready(folder, paths):
    count = 0
    for name, batch in sheets(paths):
        files = [name] + [p.replace("/", "-") + ".json" for p in batch]
        if not all((folder / e / f).is_file() for e in ENGINES for f in files):
            break
        count += 1
    return count


def checkpoint(root, partial):
    archive = root / "UniMER-Test.zip"
    if file_hash(archive) != SHA:
        raise ValueError("Unexpected UniMER archive")
    with zipfile.ZipFile(archive) as data:
        paths = sample(data, 100)
        folder = root / "runs"
        count = ready(folder, paths)
        if not count or (count < 100 and not partial):
            raise ValueError(f"Only {count}/100 complete groups")
        pdf = report(root, partial=partial)
        return {
            "complete": count == 100 and not pdf["pending"],
            "paired_crops": count * 4,
            "target_crops": 400,
            "unimer": score(data, paths[: count * 4], folder, symbolic=True),
            "pdf": pdf,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--partial", action="store_true")
    args = parser.parse_args()
    print(json.dumps(checkpoint(args.root, args.partial), indent=2))
