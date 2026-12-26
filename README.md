# Paradis

Paradis is a personal research tool for discovering connections you didn't know
to ask about in **one factual nonfiction book at a time**. It will suggest
findings on its own, show how each follows from the book, and let you challenge
the interpretation.

**Current state** — A standalone Rust CLI extracts local PDFs through a
Python worker. The separate Lux starter still migrates SQLite and exits.
The React frontend runs in Vite. Discovery, graph exploration and HTTP
endpoints are planned.

## Extract a PDF

From the repository root on Linux with Rust and Python 3.12, create an
environment outside the repository. Keep it active when running the CLI.

```bash
python3 -m venv ../ocr
source ../ocr/bin/activate
python -m pip install pdfplumber==0.11.11 reportlab==5.2.0
cargo build --locked -p paradis-document
python crates/document/smoke.py
target/debug/paradis extract book.pdf --output ../results/native
```

Native mode reads selectable text, ruled tables and image locations. An
image-only page needs OCR. For CPU OCR, install the extra dependencies and
download models once while online. The two mobile models take about 21 MiB.

```bash
python -m pip install paddlepaddle==3.3.1 'paddleocr[doc-parser]==3.8.0' tokenizers==0.22.2
python crates/document/setup_models.py ../models
target/debug/paradis extract book.pdf --output ../results/hybrid --mode hybrid --models ../models
```

Use a separate output directory for each mode. `paddle` runs OCR on every
page. `hybrid` keeps native results and uses OCR on pages with images or no
selectable text. It skips OCR regions overlapping native lines. The experimental
`structure` mode uses PP-StructureV3. Chart transcription is disabled because the tested
checkpoint left model weights uninitialized. Run the model
setup command with `--structure` for the full set (about 1.6 GiB).
CPU is the default. `--device gpu` requires a compatible NVIDIA installation
and GPU build of PaddlePaddle. GPU quality has not been evaluated.

### Adaptive region extraction (M1b experiment)

Install Tesseract 5 with English data for CPU text recognition, or use
`--ocr paddle` with the mobile models above. For optional layout, table
and formula recognition, use the Paddle dependencies above and run

```bash
python crates/document/setup_models.py ../models --structure
target/debug/paradis extract book.pdf --mode adaptive --ocr tesseract --models ../models --output ../results/adaptive
```

Adaptive mode checks substantial embedded images for layout when the
detector is installed. Without a table model, Tesseract can recover
fully ruled image grids. For embedded images without an overlapping table,
adaptive mode can also reconstruct [financial grids](docs/evaluation.md#financial-table-reconstruction)
from OCR coordinates. Review `content` alongside `header_paths` and
`cell_sources` in the page JSON. Each source ID indexes a page block.
An empty list means no assigned word. Check the image before treating a
cell as blank. Tesseract selectively retries suspicious table crops
using antialiasing and PSM 6. Installing both mobile models enables
a second OCR check on suspect grids. Inspect `decisions` for conflicting
alternatives and `validation` on geometry grids for remaining issues.
With Paddle, an aligned and fully populated
native word grid can [skip table inference](docs/evaluation.md#native-grid-routing-trial).
Skipped grids still require review. Detected charts can yield printed labels for
review. Paddle chart transcription remains disabled. Native text in
two columns uses a central gutter heuristic between headings and tables.

Installing `python crates/document/setup_models.py ../models --formula-small`
in the same model directory opts adaptive mode into FormulaNet S.
If L is also present, it rechecks low-confidence layout regions and
suspicious or empty formulas. A successful recheck supplies the candidate,
with the first prediction retained in the verification decision. All
specialist results still require review.

To try [content routing](docs/evaluation.md#content-routing-pilot), install
the structure and small models above. Extract the
[Medium model](https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0/PP-FormulaNet_plus-M_infer.tar)
into `../models/PP-FormulaNet_plus-M` with the inference files directly inside.
Verify the download against SHA-256
`f208430a7ec1079fce53a447b340e0183bf6c5c14e32915886635c37ec4c5fd9`.

```bash
target/debug/paradis extract book.pdf --mode adaptive --ocr paddle --routing content --models ../models --output ../results/content
```

This experiment rechecks selected formulas with Medium and uses Mobile
to read selectable currency products. Use a new output directory when
changing the route, models or worker.

For Tesseract alone, omit the setup and point `--models` at an empty
directory. Missing specialists appear as `unavailable`. The router can miss
regions. Check the PDF even if there are no warnings. Each specialist block
references a zero-based entry in the page's `decisions` array and requires
review. Native mode remains the CLI default.

### Chart detection

In adaptive mode with Tesseract, a successful layout pass restricts line
tracing to regions labeled `chart`. Other illustrations stay available as
figures. Without a successful layout pass the reader probes embedded images.
It requires regular numeric ticks, calibrated axes and an extended colored
trace. Evenly spaced four-digit years can anchor the horizontal axis.
Dates written as month names, irregular intervals and arbitrary diagrams
are outside this reader's scope. A physics plot with clear axes can still
qualify. Layout predicts location, not subject or reliable values.
Review estimated points against the PDF. Missing estimates remain null.

Adaptive runs also emit review-only [vector bar candidates](docs/evaluation.md#automatic-vector-bars)
when a page contains compatible colored rectangles and selectable labels.
Read the JSON string in a chart block with provider `vector bars`.
Bar and label boxes use displayed PDF points from the top left.
Check each reading's `unit` on dual-axis charts. Single-series candidates
use the printed caption as context. Inspect `issues` for inferred legends.
[Compare the original and tuned runs](docs/evaluation.md#bar-formats-and-axes)
in the restored `bar-types-1/first/review.html` and `bar-types-1/review.html`.

Adaptive extraction also writes `reconciliation.json`. Recheck an existing
complete adaptive run with `target/debug/paradis reconcile DIR`. The command
verifies source and page hashes before comparing candidate bars with
explicitly numbered data tables in the same PDF. Inspect `charts[].rows`
for the original reading, any matched table row and the `agree`, `conflict`
or `unresolved` status. Pages count from one. All candidates require review.
See the [reconciliation results](docs/evaluation.md#chart-to-table-reconciliation).

Each adaptive page's `inventory` reports how many nonblank glyphs, image and
vector centers fall outside relevant block boxes, with up to eight examples
per kind. Decorative shapes can be counted. Being inside a box does not
prove that the content was extracted correctly.

### Inspect results

Open `document.json` to locate zero-based page files. Each block has a
normalized bounding box in left, top, right, bottom order on the displayed
page. Compare results against `source.pdf`. Figures are region references.
Tables, equations and figures have separate JSON files when detected. Treat
model output as untrusted data, including any table HTML. Read
`diagnostics.json` for review flags and `benchmark.json` for worker timings
and Linux peak RSS. The projection scales page time only. This includes
lazy model loads in adaptive mode and excludes initial setup and file hashing.
Worker RSS excludes subprocesses such as Tesseract.

Re-run the identical command to resume a partial run. Use a fresh directory
after changing the PDF, adapter or models. Keep output private because it
includes the original PDF and extracted text. To try a generated fixture,
run `python crates/document/fixture.py ../sample.pdf` and use that file as
the input. No API key or database is needed.

## Run Benchmark V2

After [restoring the archive](#restore-m1b-benchmarks) into `../m1b`,
open `../m1b/benchmark-v2/review.html` for all 50 page comparisons.
To [rescore V1 and V2](docs/evaluation.md#benchmark-v2) together, run
the following in the extraction environment.

```bash
python crates/document/benchmark_v2.py ../m1b ../m1b/benchmark-v2 ../v2-results
```

Read `summary.json` for aggregate counts and `pages.json` for the page
hashes, block IDs and measurements. The restored `benchmark-v2/REPRODUCE.txt`
includes fresh extraction commands. Paddle results are archived predictions.

For [native row recovery](docs/evaluation.md#native-row-recovery), open
`../m1b/native-rows-1/report.pdf` for the six financial statement pages.
Use `--mode adaptive` to enable recovery. On a recovered table,
`word_sources` parallels `content` and records PDF coordinates in points
from the top left of the displayed page. Headers use cell bounds.
`financial_columns` describes the value columns after the row label.
Follow `decision` to the archived `prior_grid` in the same page JSON.
To replay the report checks, run

```bash
python crates/document/rows_trial.py ../m1b ../m1b/native-rows-1
```

For the [selective retry trial](docs/evaluation.md#selective-table-retries),
open `../m1b/retry-1/review.pdf` for the accounting grids or
`../m1b/retry-1/review.html` for all 50 pages. The `fresh/` directory
contains both Federal Reserve reports, paired subsets and reference labels.
Replay the extra checks with the following command.

```bash
python crates/document/retry_trial.py ../m1b ../m1b/retry-1
```

For the earlier table experiment open `../m1b/geometry-1/tables.html` to compare
ten source images and four predictions per table. The same folder contains
`review.html` for all 50 pages. To replay without loading Paddle weights, run

```bash
python crates/document/benchmark_v2.py ../m1b ../m1b/geometry-1 ../grid-results
python crates/document/geometry_trial.py ../m1b ../m1b/geometry-1 ../grid-results
python ../m1b/geometry-1/audit.py ../m1b ../grid-results
```

## Restore M1b benchmarks

Routine tests need no binary archives. Historical replay requires a separate
copy of the original benchmark PDFs, ZIPs and split pieces. If you have
`paradis-m1b.tar`, unpack it from the repository root using
`mkdir -p ../paradis-assets && tar -xf paradis-m1b.tar -C ../paradis-assets`.
The restore script looks in `../paradis-assets/m1b` by default.
Use `--assets PATH` for a different directory. Keep original filenames.
The reserve packet integrity test runs with `--rescore`.

Run `python3 scripts/restore_m1b.py ../m1b` with Python 3.11+ and a new
destination. The script joins split files, verifies [SHA-256 checksums](benchmarks/m1b/SHA256SUMS)
and ZIP contents, restores run directories and checks page overlap.
Add `--rescore` in the extraction environment to compare the three frozen
runs, three reserve pilot runs and the selective formula replay with their
published scores without loading OCR models. Open
`../m1b/verification-1/review.html` to inspect all 41 formula crops.
For the [source audit](docs/evaluation.md#formula-source-audit), open
`../m1b/formula-audit-1/review.html`. Give reviewers only the adjacent
`blind-review.zip` before they label the crops.

Open `../m1b/reports/M1b-comparison.html` for the comparison or
`../m1b/reports/M1b-review.html` for the reference pages.
Open `../m1b/reserve-1/review.html` for the ten-page pilot. Independent reviewers
should receive only `../m1b/reserve-1/blind-review.zip` before labeling.
Open `../m1b/paddle-matrix-1/review.html` for the [PaddleOCR comparison](docs/evaluation.md#paddleocr-model-and-parameter-matrix).
The adjacent `REPRODUCE.txt` covers fresh inference.
See the [archive inventory and limitations](docs/evaluation.md#m1b-evidence-archive).

## Project guide

| Document | Purpose |
| --- | --- |
| [Vision](docs/vision.md) | Reader problem, example and scope boundaries |
| [MVP](docs/mvp.md) | Requirements, discovery types and acceptance scenarios |
| [Architecture](docs/architecture.md) | Evidence model, proposed crates and DuckDB decision |
| [Roadmap](docs/roadmap.md) | Current milestone and required exit checks |
| [Evaluation](docs/evaluation.md) | How to run checks, measure results and record a pass |
| [Rust style](docs/style.md) | Existing implementation conventions |

Before advancing a milestone, run its checks and record the results in the
[roadmap](docs/roadmap.md). A successful build alone does not establish
discovery quality.

## Local development

These instructions cover the current SQLite starter until M3.
The existing package names, UI labels and database default still use Lux.
Run commands from the repository root. The starter needs no model credentials.

### Prerequisites

- Rust, installed with [rustup](https://rustup.rs). `rust-toolchain.toml` pins the
  toolchain and rustup picks it up automatically.
- Node 22, for the frontend.
- [podman](https://podman.io), to build the container image (`make podman-build`).
- [cargo-deny](https://crates.io/crates/cargo-deny), for `make verify` (the
  dependency audit that CI also runs): `cargo install cargo-deny --locked`.
- [sqlx-cli](https://crates.io/crates/sqlx-cli), optional: only for
  `make migrate-up` (see below).

### Backend

```bash
make run
```

Run it from the repository root. It loads the configuration, opens the SQLite
database, applies the migrations, prints a line and exits. Nothing listens on a
port yet, so the frontend's `/api` proxy has no server behind it.

Settings come from `crates/server/config/config_<env>.yaml`, where `<env>` is the value
of `APP_ENVIRONMENT` (`dev` by default). The database location can be overridden
with the `SQLITE_DSN` environment variable (`sqlite.dsn` in the YAML); `make run`
defaults it to `lux.db`. `config_prd.yaml` leaves it empty on purpose, so set it
when running with `APP_ENVIRONMENT=prd`.

The SQL migrations in `crates/server/migrations` are embedded in the server and applied
at startup, so a fresh checkout needs no extra step. To apply the same files to
the database in `SQLITE_DSN` by hand, install sqlx-cli and run:

```bash
make migrate-up
```

### Frontend

Install dependencies and start Vite:

```bash
make web-install
make web-dev
```

Vite defaults to `http://localhost:5173` and forwards `/api/*` to
`http://localhost:8080` after stripping the prefix. The API client can be pointed at another server with
`web/.env.local`:

```bash
VITE_API_BASE_URL=/api
```

Frontend checks:

```bash
make web-lint
make web-typecheck
make web-build
```

### Layout

```
.
├── crates/
│   ├── example/   example feature crate with its own type, rules, and SQL
│   └── server/    Rust backend (crate lux-server)
│       ├── config/        config_dev.yaml, config_prd.yaml
│       ├── migrations/    SQL migrations
│       └── src/           main.rs, config.rs, db.rs
├── web/           React frontend (Vite)
├── docs/
│   └── ...        product, engineering and evaluation guides
├── scripts/
│   └── rename-project.sh   renames the project
├── Cargo.toml     workspace root: shared dependencies and lints
└── Makefile
```

### Code style

Rust code follows [docs/style.md](docs/style.md), which also maps out where things
live in `crates/server/src`.

### Backend checks

```bash
python -m pip install -r crates/document/requirements-check.txt
make check
```

Use Python 3.12 in the active virtual environment and install Tesseract
with English data. This runs Rust formatting, linting and tests, Ruff,
workspace and documentation checks, extraction fixtures and a Z3 proof.
The proof covers the crop mapping over exact real numbers. Runtime checks
and tests cover floating-point outputs. No Paddle weights are needed.

Run `make verify` for the dependency audit and `make build` for a release build.

## License

The code is [MIT licensed](LICENSE). The benchmark books and excerpts have
[separate terms](docs/evaluation.md#m1b-evidence-archive). Access for free at openstax.org.
