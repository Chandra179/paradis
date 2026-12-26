# Document engines

## Current status

M1b remains open. The default review-only profile is `docling-lite`.
This is a Paradis configuration of two upstream libraries. It uses
[Docling Parse](https://github.com/docling-project/docling-parse) 7.29.1
(MIT) for PDF text lines and bitmap locations. On pages without text lines
it sends a 216 dpi PDFium rendering to [RapidOCR](https://github.com/RapidAI/RapidOCR)
3.10.1 with ONNX Runtime 1.32.0. The wheel bundles Apache 2.0
PP-OCRv6 small detection and recognition weights and a mobile orientation
classifier. See the wheel's MODEL_LICENSES.md for provenance and attribution.

This profile has no layout model, table grids, formula transcription,
caption linking or numerical chart extraction. Mixed pages with even one
native text line skip OCR. Vector illustrations may have no separate
region. Reopen the source PDF for visual evidence. Treat all output as
unverified. The full Docling pipeline is a separate experiment.

## Engine comparison

See the [UniMER-Test pilot](unimer.md) for separate equation localization
and LaTeX recognition measurements.

The following capabilities come from upstream documentation. A detected
region alone establishes neither correct labels nor numeric values.

| Engine and package | Upstream features and output | CPU deployment and observed setup result |
| --- | --- | --- |
| [PP-StructureV3](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PP-StructureV3.html) · paddleocr 3.8.0 | Modular OCR, reading order, region boxes, HTML tables and formula recognition. Optional [PP-Chart2Table](https://www.paddleocr.ai/latest/en/version3.x/module_usage/chart_parsing.html) for chart data. | PaddlePaddle 3.3.1, local model directories. Pin tokenizers 0.22.2 for FormulaNet. PaddleX requests the safetensors variant of Chart2Table. |
| [PaddleOCR-VL](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/PaddleOCR-VL.html) · paddleocr 3.8.0 | Layout detection plus a vision-language model for text, tables, formulas and optional charts. Returns block boxes and structured content. | Direct x64 CPU inference supported. The 1.8 pipeline loads PP-DocLayoutV4 and PaddleOCR-VL-1.8-0.9B. |
| [Docling](https://github.com/docling-project/docling) · 2.159.2 | Native PDF parsing, OCR, reading order, page provenance, table cells and spans, optional formulas and [bar, line and pie data](https://github.com/docling-project/docling/blob/main/docling/datamodel/pipeline_options.py). JSON export retains enrichments. | CPU PyTorch with preloaded artifacts. Heron layout, TableFormer, RapidOCR ONNX, CodeFormulaV2, figure classification and Granite Vision 4.1 chart extraction. |
| [MinerU](https://opendatalab.github.io/MinerU/usage/tiers/) · 4.5.4 | Flash for native text, Basic for OCR, formulas and tables, Standard and Advanced add VLM inference. Middle JSON contains page geometry and nested blocks. Numeric chart support unverified. | Standard tier with ONNX and llama.cpp. Read DocVortex 2.0 blocks and retain nested content in the raw record. |
| [Surya](https://github.com/datalab-to/surya) · surya-ocr 0.24.1 | Layout, reading order, block HTML, polygons, math and a dedicated table API. Adapter exercises layout and block OCR only. Numeric chart support unverified. | Requires llama-server and GGUF model and projector for CPU. Surya 2.5 with llama.cpp b13721 and one inference slot. |

The updated environment can download models from Hugging Face. The
container adapters remain experimental. The historical [controlled table test](evaluation.md#financial-table-reconstruction)
only measured a component on supplied crops.

PaddleOCR code is [Apache 2.0](https://github.com/PaddlePaddle/PaddleOCR/blob/main/LICENSE).
Docling code is MIT. Check each optional model separately before use.
[MinerU terms](https://github.com/opendatalab/MinerU/blob/master/LICENSE.md)
include service attribution and commercial thresholds.
[Surya weights](https://github.com/datalab-to/surya/blob/master/MODEL_LICENSE)
have modified OpenRAIL terms including competitive-use and commercial
restrictions, separate from Apache 2.0 code. Exclude conditional or unverified
licenses from default distribution. Review licenses before preparing images.

## Setup and operation

Use Linux x86-64, Docker and a local daemon with access to the output path.
Build on the same architecture with uv and Python 3.12. The build downloads
dependencies. Only build the desired engine. The CPU smoke test also needs
the benchmark requirements. Podman is selectable through
`PARADIS_RUNTIME=podman` and has not been validated here.

```sh
cargo build -p paradis-document --locked
sh services/extraction/build.sh docling-lite
target/debug/paradis extract book.pdf --output ../run --engine docling-lite
sh benchmarks/document/smoke.sh
```

For experimental builds, install the benchmark requirements in the
active Python 3.12 environment and provide an empty directory outside
the checkout. The optional connected setup runs upstream libraries on
a generated sample. Use a Linux host with the same native dependencies
as the Containerfile. Surya setup uses curl and verifies the published
model and executable archive hashes. The other pipelines use upstream
downloaders. Keep the caches and built images private.

```sh
engine=docling  # or pp-structure, paddleocr-vl, mineru, surya
export PARADIS_MODEL_HOME="$HOME/paradis-models/$engine"
sh services/extraction/build.sh "$engine" --provision
python3 benchmarks/document/fixture.py ../fixture.pdf
target/debug/paradis extract ../fixture.pdf --engine "$engine" --output "../fixtures/$engine"
python3 benchmarks/document/fixture_score.py ../fixture.pdf "../fixtures/$engine"
```

Omit `--provision` to reuse an existing cache. Supply only a dedicated,
credential-free model directory. The builder copies its entire contents
to /tmp in the image, owned by the build user. Run extraction with the
same UID and GID. Never use a personal home directory as a cache.
Extraction runs with networking disabled. A missing model can cause an
offline job to fail even after setup if an engine loads it lazily.
CPU is the only enabled device. GPU requests fail explicitly.

Rust resolves the local image ID and runs it with network and automatic
pulls disabled. It mounts only the copied PDF read-only. Output includes
the source digest, image identity, package versions, manifest, zero-based
pages, raw provider data, normalized top-left boxes, review flags,
diagnostics and timings. Repeat with the same image and input to resume.
Use a fresh directory for a rebuilt image or legacy run. The old mode,
routing, OCR, models and reconcile arguments have been retired.

## Reproduction and selection

[Restore the archive](../README.md#restore-m1b-benchmarks). Then run

```sh
python3 -m pip install -r benchmarks/document/requirements-check.txt
python3 benchmarks/document/compare.py ../m1b ../lite-results --engine docling-lite
```

Use one output directory per engine. Add `--score-only` to recheck an existing
run. The scorer checks the pinned reference set and subset mapping.
Report financial amount matches separately from row and year placement.
Review bar, line and time-series values against printed axes and series.
Preserve illustrations and captions where supplied. Missing chart points
remain omissions. Check nested provider output before attributing misses
to model quality. The scorer cannot evaluate all provider-specific formats.

Compare only candidates with verified permissive code and weight licenses,
offline CPU execution and source coordinates. Apply the
[quality gates](evaluation.md#next-m1b-evaluation) to independent labels.
Prefer higher accuracy, then coverage, then lower runtime and peak memory.
Measure the entire container including subprocesses before selection.
Record hardware and model hashes. No GPU or independent evaluation was
available in this trial.

## Shared accuracy fixture

[Fixture scores](results/engine-fixture.json) cover four generated pages.
The same PDF was supplied to all engines offline on a Linux x86-64 CPU
environment with four cores and 32 GiB of memory. The chart shows two
labeled bars for 2022 and 2023 without a drawn axis. A layout model can
split this graphic into separate regions. A generic figure, a caption or
a pair of OCR tokens does not establish the chart type or year mapping.

| Profile | Native sentence | Raster sentence | Table cells | Equation label | Chart label |
| --- | --- | --- | --- | --- | --- |
| Docling Lite | Yes | Yes | 0/9 | No | No |
| Docling | Yes | Yes | 9/9 | No | No |
| MinerU Standard | Yes | Yes | 9/9 | No | No |
| PaddleOCR-VL | Yes | Yes | 9/9 | No | No |
| PP-StructureV3 | Yes | Yes | 9/9 | Yes | No |
| Surya | Yes | Yes | 9/9 | Yes | No |

A sentence passes if a text block contains it after whitespace normalization.
The table scorer requires a single table and compares the nine cells by
position, including a negative amount in parentheses. The last two columns
check block labels only. MinerU retained inline math inside a text block
and PaddleOCR-VL returned the formula as text. Do not generalize from this
example to other tables, line charts or time series. The 62-page M1b
benchmark and an independent review remain separate requirements.

The PP-Structure run disabled oneDNN after a Paddle operator failed.
Chart2Table logged a newly initialized embedding weight. Treat any
numerical predictions as unverified. The runs overlapped and the MinerU
worker was briefly paused, so page times cannot rank performance.
The [artifact inventory](results/engine-artifacts.json) records SHA-256
for model-cache files of at least 1 MB used to provision the profiles,
plus the llama.cpp archive. The PaddleOCR-VL image used tokenizers 1.0.1.
PP-Structure required 0.22.2. Keep weights outside Git.

For the small fixture we used the CLI for Lite, MinerU and PaddleOCR-VL.
The Docker vfs storage driver duplicated each large layer. To conserve
space, the other engines used the same offline worker protocol with
read-only dependency and cache mounts. Their image ID identifies only the
shared base. To repeat that variant, set DEPS to the Python 3.12 uv target
from build.sh and CACHE to the matching model home. Generate fixture.pdf
as above and run from the repo root.

```sh
docker build --target base --build-arg ENGINE=surya -t paradis-fixture-base -f services/extraction/Containerfile services/extraction
sh benchmarks/document/mounted_fixture.sh "$engine" "$DEPS" "$CACHE" ../fixture.pdf > "../$engine.jsonl"
python3 benchmarks/document/fixture_score.py ../fixture.pdf "../$engine.jsonl"
```

## Measured CPU baseline

The [comparison report](results/m1b-docling-lite.json) records the dependency
versions and benchmark image ID. Docker ran offline on Linux x86-64 with
4 CPU cores and 32 GiB RAM. The image occupied approximately 621 MB.
The 62 pages took 99.6 seconds of summed page processing time excluding
startup and model initialization. Peak worker RSS reached 1,032,528 KiB.
Concurrent test runs affected timings. These are development observations.

| Development sample | Review-only result |
| --- | --- |
| Prose | 2 character errors in 2,690 characters, 8/10 exact targets |
| Reading order | 113/140 pairs |
| Accounting tables | 0/253 cells |
| Chart points and exact equations | 0/20 and 0/10 |
| Diagram caption and footnote links | 0/5 each |
| Financial reports, digital | 26/26 matching amount tokens, 0/26 row and year matches |
| Same financial reports, scanned | 26/26 matching amount tokens, 0/26 row and year matches |

The [archived adaptive trial](evaluation.md#native-row-recovery) placed
26/26 digital and 4/26 scanned amounts and recognized 20/26 scanned
tokens. Removing the custom reconstruction regressed structured coverage.
A token can occur elsewhere on a page. Never infer a year from token recall.
No output is automatically accepted. The benchmark image preceded a stdout
isolation change. The rebuilt image passed a separate digital and scanned
fixture, full resume and modified checkpoint rejection.
