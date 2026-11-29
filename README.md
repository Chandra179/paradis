## Paradis

Paradis contains a Rust extraction and review server (`paradis-server`) and a React frontend. It processes saved snapshots and can import live titles from the approved Hacker News API, RSS feed, and front page.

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

### HTTP API

`paradis-server` binds `0.0.0.0:8080` (override with `LISTEN_ADDR`) and exposes:

- `GET /health` and `GET /ready`: liveness and SQLite readiness checks.
- `POST /documents/extract` accepts `source_id`, `format` (`html`, `html_body`, or `text`), `content`, and optional `metadata_only` and `reporting`. It screens, normalizes, and extracts candidates from the snapshot.
- `POST /feeds/imports` accepts `source_id`, saved RSS or Atom XML in `content`, and optional `base_url` and `retention`. `GET /feeds/imports/{id}` returns the import receipt, including feed item locators, linked document versions, and any discovered links.
- `POST /feeds/imports/hacker-news/{channel}` accepts `{}` for `api`, `rss`, or `page`. It retains story IDs, title locators, normalized titles, evidence, and request metadata including the robots decision for web captures.
- `POST /discovery/imports` accepts `parent_url`, `format` (`html` or `sitemap`), `content`, and a versioned `registry` of source policies. `GET /discovery/imports/{id}` reopens the saved receipt.
- `GET /attempts` lists recent acquisition attempts and their dispositions, including restricted and deferred live requests.
- `GET /documents` and `GET /documents/{id}`: lists stored document versions and retrieves normalized text, metadata, and candidates with UTF-8 byte-offset evidence spans.
- `POST /reviews` verifies selected evidence against stored versions, groups current typed values by declared reporting lineage, and saves the result. `GET /reviews` lists saved reviews.

For a known original or copy, send `"reporting": { "lineage_id": "gallery", "revision_id": "v1" }`
with the snapshot. To submit a correction, use the same lineage, a new revision
ID, and `"supersedes_revision_id": "v1"`. The earlier revision and its copies
remain viewable as historical evidence. A document without a declaration has
unknown lineage.

To review a typed candidate, send its `document_version_id`, `quote`,
`start_byte`, and `method` containing the candidate's `extractor_version` and
`rule_id`. Select candidates that answer the same question. Each supporting
lineage counts once per value. Lineages linked by identical payload or
normalized-text hashes share one `support_groups` entry. Every citation
remains available, and conflicting current values from one lineage are
reported separately. Lineage and revision IDs come from the submitter.

An optional assessment records how a selected passage relates to the
question. Use `supports`, `different_subject`, or `insufficient_context`.
All selected quotes go through the same verification. Only supporting
passages enter the quote and lineage counts. Existing clients that omit
the field keep their original support behavior.

The review groups equivalent supported quantities using exact decimal
conversion. For example, `5.00 kilograms` and `5,000 grams` appear under
`5 kg`, with each citation retaining its original quote and byte range.
Explicit ranges such as `5–10 kg` retain both bounds in a
`quantity_range` candidate. Equivalent supported units are compared at
both bounds, so `5–10 kg` and `5,000–10,000 g` can share a support tally.
Currency ranges retain their currency symbol and any supported recurrence.
For example, `$900 to $1,200 a week` carries two bounds and a weekly unit.
An explicit `US$` is comparable with `USD`, and a bare `$` keeps its own
unit.
[Reported-value benchmark](docs/extraction-benchmark-results.md#reported-value-benchmark)

Re-importing the same snapshot reuses candidate IDs for the same extractor
version and rule. Document detail includes candidates from earlier extractor
versions so a reviewer can reopen their evidence while the document is retained.

Use the **Saved RSS or Atom** format in the app to import XML. Feed retention
can be `fields` for normalized title, summary, and content, `title_only`, or
`metadata_only`. The raw XML stays in memory. Discovery records with query
strings or credentials are withheld. Atom publication and update times remain
separate. Limits cap input size, XML parsing, entries, links, and extraction
output. [RSS 2.0 specification](https://www.rssboard.org/rss-specification) · [Atom RFC 4287](https://www.rfc-editor.org/rfc/rfc4287.html)

Saved text, HTML, RSS, and Atom imports accept an optional `retain_until`
RFC 3339 timestamp, enforced at whole-second precision. The Documents form
accepts the same deadline in local time. Timed imports get a version scoped
to that deadline, so a separately retained capture can remain available.
After expiration, API reads hide the document, its metadata and candidates,
and any saved review that cites it. The attempt and review IDs remain available
for audit. SQLite cleanup runs at startup and every minute while the server
is running. Backups and exported copies have separate retention policies.

The **Documents** page offers live imports for the Hacker News API, RSS feed,
and front page. The API reads the top-stories index and requests up to 15
distinct item records. RSS and the front page evaluate robots for their own
paths and share a cooldown of at least 30 seconds. The server accepts only
its configured HTTPS destinations, checks resolved addresses, and stops on
redirects and access restrictions. SQLite preserves the origin cooldown across
restarts. [Hacker News API](https://github.com/HackerNews/API) · [Hacker News robots policy](https://news.ycombinator.com/robots.txt)

Compare two saved live receipts by story ID, normalized title, and verified
candidate spans. Replace `api-receipt` and `page-receipt` with the import
attempt IDs. Use `--route rss` for an RSS receipt.

```bash
python3 scripts/compare-hacker-news.py --server http://localhost:8080 \
  --route page api-receipt page-receipt
```

### Crawl article bodies

Run the operator CLI from the repository root. Use a new output file for
each run. The CLI shares the server's SQLite origin cooldowns when it uses
the same `SQLITE_DSN`.

```bash
cargo run --locked -p paradis-server --bin paradis-crawl -- \
  --profile crates/server/config/crawl_hacker_news.json \
  --question 'How long does the article say users should wait after Audible refuses a license?' \
  --output results/reported-value-automated-e2e.json
```

The [pilot profile](crates/server/config/crawl_hacker_news.json) reads publisher
links from Hacker News RSS. It defines the approved publisher origins and
paths and the credit and retention policy for each. For a direct web seed,
set `seed` to `{"kind":"html","url":"https://publisher.example/news"}` and
register that origin and path with `http_get` enabled. Each source must
explicitly set `retention` to `full` (normalized text and evidence) or
`metadata_only`. Raw responses stay in memory.

Depth 0 fetches only the seed and records its link decisions. Depth 1
opens eligible links from the seed, and depths 2 and 3 may follow further
links. Links found inside HTML are followed on the same origin. A profile
may set `max_pages` from 0 to 20 (default 10) for linked pages. The seed
and robots checks count toward the per-source and 40-request run limits.

The report lists each fetch's outcome, HTML screening decision, and
extraction result. Link observations carry their parent, locator, and HN
story ID where applicable. `page_index` refers to a zero-based entry in
`pages`. A successfully processed page without a rule match reports
`no_candidates`. The CLI uses direct HTTP and records redirects without
following them.

### Answer reported-value questions

Run the reusable extraction module against retained observation text or a
saved crawl report. For crawl input, the output keeps the acquisition report
and adds normalized value groups, exact evidence spans, section labels,
historical reports, and source-lineage decisions in one JSON file. It contains
no raw HTTP response bodies.

```bash
cargo run --locked -p extraction --bin paradis-answer -- \
  --question 'How long does the article say users should wait after Audible refuses a license?' \
  --crawl-report results/reported-value-automated-e2e.json \
  --output /tmp/reported-value-replay.json
```

The optional `local-nli` feature accepts operator-provided ONNX weights and
tokenizer files; its raw scores remain diagnostic until calibrated on a
publisher-held-out set. The
[reported-value benchmark notes](docs/extraction-benchmark-results.md#automated-reported-value-e2e)
record the live HN result and current limitations.

### Discover links from saved files

The **Discovery** page scans a saved HTML snapshot or XML sitemap against
the supplied origin, path prefixes, and target budget. It resolves relative
HTML links, records duplicate and withheld positions, and distinguishes child
sitemaps from pages. Accepted receipts record the parent, snapshot and policy
digests, and each inspected link decision. Web access checks take place separately
for any future fetch. [Sitemaps protocol](https://www.sitemaps.org/protocol.html)

### Saved snapshots CLI

Run the same Rust extraction library used by the server against local UTF-8
HTML and text files. The command writes JSON Lines to standard output and
runs without a server or database. [JSON Lines format](https://jsonlines.org/)

```bash
cargo run --locked -p extraction --bin paradis-snapshot -- \
  --source-id gallery/notice -- crates/extraction/benchmarks/synthetic/article.html
```

Use `--manifest inputs.json` for portable batches with stable source IDs.
The command resolves relative input paths from the manifest's directory.

```json
{
  "schema_version": 1,
  "inputs": [
    {"source_id": "gallery/notice", "path": "notice.html"},
    {"source_id": "gallery/audit", "path": "audit.txt", "metadata_only": true}
  ]
}
```

Each input emits one `attempt` record. Accepted inputs also emit a
`document` with normalized text and hashes, followed by `candidate`
records with exact UTF-8 evidence spans and extractor versions.
`attempt_index` links rows within the batch. `metadata_only` emits the
attempt without opening the snapshot. Pass `--metadata-only` to apply it
to the whole batch. A batch supports up to 256 snapshots of 2 MiB each.
Positional files use their canonical paths as source IDs when the
caller supplies no ID.

### Extraction benchmark

Build the command and replay the saved corpus.

```bash
cargo build --locked -p extraction --bin paradis-snapshot
python3 scripts/benchmark-extraction.py crates/extraction/benchmarks/synthetic/corpus.json
```

The benchmark report records the historical runs and gives commands for the
saved-page, CaRB, and Stanford OpenIE comparisons. [Benchmark report](docs/extraction-benchmark-results.md#reproduction)

### Layout

```
.
├── crates/
│   ├── example/     example feature crate
│   ├── extraction/  evidence-backed extraction library
│   └── server/      Rust API server and crawl CLI
│       ├── config/      server settings and crawl profiles
│       ├── migrations/ SQL migrations
│       └── src/        server, routes, and CLI source
├── web/           React frontend (Vite)
├── docs/
│   └── style.md   Rust style guide
├── scripts/
│   └── rename-project.sh   renames the project (see "Using this template")
├── Cargo.toml     workspace root: shared dependencies and lints
└── Makefile
```

### Code style

Rust code follows [docs/style.md](docs/style.md), which also maps out where things
live in `crates/server/src`.

### Using this template

To rename the project from Paradis to your own name, run this from the repository root:

```bash
scripts/rename-project.sh acme
```

The name is lowercase letters, digits, `-` and `_`. The script renames the crate and
binary (`acme-server`), the library (`acme_server`), the web package, the default
`acme.db` file name, and the visible "Paradis" titles. It then refreshes
`Cargo.lock` and runs `cargo fmt`. It needs GNU sed (on macOS, install `gnu-sed`) and
is safe to run twice. Review `git diff` afterwards and run `make test`.

This template does not include a `LICENSE`; add the one you want.
