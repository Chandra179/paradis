# Paradis

Paradis is a personal research tool for discovering connections you didn't know
to ask about in **one factual nonfiction book at a time**. It will suggest
findings on its own, show how each follows from the book, and let you challenge
the interpretation.

**Current state** — A Rust CLI runs a local extraction container. The
default profile produces review-only text and source locations. Structured
extraction is still under evaluation. The Lux starter migrates SQLite and
exits. The React frontend runs in Vite.

## Extract a PDF

On Linux with Docker, uv and Python 3.12 available for image preparation,
run the following from the repository root.

```sh
sh services/extraction/build.sh docling-lite
cargo build --locked -p paradis-document
target/debug/paradis extract book.pdf --output ../results
```

After setup, inference runs offline with no host Python requirement.
Repeat the command to resume. Open `document.json` and the referenced pages.
Check every result against `source.pdf`. See [engine setup, limitations and
benchmarks](docs/document-engines.md) before selecting another profile.

## Restore M1b benchmarks

Routine tests need no binary archives. Historical replay requires a separate
copy of the original benchmark PDFs, ZIPs and split pieces. If you have
`paradis-m1b.tar`, unpack it from the repository root using
`mkdir -p ../paradis-assets && tar -xf paradis-m1b.tar -C ../paradis-assets`.
The restore script looks in `../paradis-assets/m1b` by default.
Use `--assets PATH` for a different directory. Keep original filenames.


Run `python3 scripts/restore_m1b.py ../m1b` with Python 3.11+ and a new
destination. The script joins split files, verifies [SHA-256 checksums](benchmarks/m1b/SHA256SUMS)
and ZIP contents, restores run directories and checks page overlap.
For the original `--rescore` command and historical dependencies use
revision `4fdece5` in a separate worktree. Open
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
│   ├── document/  Rust extraction CLI
│   ├── example/   example feature crate with its own type, rules, and SQL
│   └── server/    Rust backend (crate lux-server)
│       ├── config/        config_dev.yaml, config_prd.yaml
│       ├── migrations/    SQL migrations
│       └── src/           main.rs, config.rs, db.rs
├── services/extraction/  container adapters
├── benchmarks/document/  development scorers and smoke tests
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
python -m pip install -r benchmarks/document/requirements-check.txt
make check
```

Checks use Python 3.12 for scorer tests and repository maintenance.
Container integration and the private benchmark run separately.

Run `make verify` for the dependency audit and `make build` for a release build.

## License

The code is [MIT licensed](LICENSE). The benchmark books and excerpts have
[separate terms](docs/evaluation.md#m1b-evidence-archive). Access for free at openstax.org.
