## Paradis

Paradis contains a Rust extraction and review server (`paradis-server`) and a React frontend. It processes saved snapshots and can import live titles from the approved Hacker News API, RSS feed, and front page.

See [the architecture guide](docs/architecture.md) for the system diagram, data flows, extraction methods, evidence model, and persistence design.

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
database, applies the migrations, and binds `paradis-server` on `0.0.0.0:8080`
(override with `LISTEN_ADDR`).

Settings come from `crates/server/config/config_<env>.yaml`, where `<env>` is the value
of `APP_ENVIRONMENT` (`dev` by default). The database location can be overridden
with the `SQLITE_DSN` environment variable (`sqlite.dsn` in the YAML); `make run`
defaults it to `paradis.db`. `config_prd.yaml` leaves it empty on purpose, so set it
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

The frontend listens on `http://localhost:5173` and proxies `/api/*` to the Rust
server. The API client can be pointed at another server with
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
