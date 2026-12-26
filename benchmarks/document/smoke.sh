#!/bin/sh
set -eu
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
python3 benchmarks/document/fixture.py "$out/sample.pdf"
extract() {
    target/debug/paradis extract "$out/sample.pdf" --output "$out/job"
}
extract
cmp "$out/sample.pdf" "$out/job/source.pdf"
grep -q Revenue "$out/job/pages/00000.json"
grep -qi Inventory "$out/job/pages/00002.json"
extract
grep -q '"reused_pages": 4' "$out/job/benchmark.json"
echo invalid >> "$out/job/pages/00001.json"
if extract 2>"$out/errors"; then exit 1; fi
grep -q 'checkpoint page changed' "$out/errors"
