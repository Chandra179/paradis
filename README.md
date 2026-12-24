# Paradis

Paradis is a personal research tool for discovering connections you didn't know
to ask about in **one factual nonfiction book at a time**. It will suggest
findings on its own, show how each follows from the book, and let you challenge
the interpretation.

**Current state** — The repository contains the Lux starter application.
The Rust executable loads configuration, migrates SQLite and exits. The React
frontend runs in Vite. PDF ingestion, discovery, the graph explorer and HTTP
endpoints are planned. See [local development](#local-development) for what
runs today.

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
cargo fmt --all --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --workspace --locked
```

Run `make verify` for the dependency audit and `make build` for a release build.

## License

[MIT](LICENSE)
