# Planned architecture

Paradis uses an LLM-first hybrid approach. Compare a simple baseline with
specialized methods before taking on extra dependencies. The [README](../README.md)
describes the current starter. The [roadmap](roadmap.md) tracks the transition.

```mermaid
flowchart TD
    PDF[Digital PDF] --> Extract[Native extraction and layout recognition]
    Extract --> Evidence[Versioned evidence]
    Evidence --> Graph[Entities, events, claims and connections]
    Graph --> Discover[Discovery candidates]
    Discover --> Review[Check evidence and rank]
    Review --> UI[Graph explorer and PDF inspector]
    UI -->|Explicit challenge| Review
    UI -->|Optional research| External[Check source and map theory to evidence]
    External --> UI
    UI --> Notes[Private annotations]
```

## How a discovery stays traceable

Each observation links to a version of the original PDF, its page index,
printed page label when available, and a text span or visual region. Keep raw
values alongside normalized data. For a financial table, preserve the row,
column, units, period and sign. Distinguish printed chart labels from estimates.

Each inferred connection records the observations it needs, who proposed it,
the assumptions it depends on and what could weaken it. A quote can verify
what an author said while leaving the underlying claim unproven. A feedback
loop can describe events, but a hypothesis cannot count itself as evidence.

In the bonus example, finding a batch ledger that links the obsolete stock to
the factories would justify revisiting a rejection based on missing records.
Repeating the original claim would not. Keep both assessments and show which
gap the ledger closes. Personal notes never change ranking or reopen a finding
automatically.

For external concepts, check the publication identity, relevant passage and
context separately from the fit to the book. Label sources that could only be
identified by metadata. If a theory requires a condition the book never
establishes, show that gap even when the citation is correct.

## Rust workspace

Start with stable evidence types in `paradis-core`. These are proposed Rust
crate boundaries to introduce as each capability becomes useful.

| Responsibility | Owns |
| --- | --- |
| core | Stable identifiers, source locations, shared types and invariants, free of I/O and provider SDKs |
| document | Native PDF and OCR adapters, layout, normalization and extraction diagnostics |
| storage | DuckDB persistence, version history, filesystem artifacts and retrieval |
| intelligence | Replaceable LLM integration, structured extraction and usage accounting |
| graph | Typed relationships, traversal, dependency tracking and subgraph queries |
| discovery | D1–D9, verification, ranking, external mappings and hypothesis revisions |
| server | Existing executable, orchestration, jobs and eventual HTTP API |

The Rust backend owns the evidence and relationships. The React explorer
requests a subgraph for the selected discovery and expands it on demand.
Keep model providers replaceable and record model, prompt and extraction
versions so readers can compare runs.

Checkpoint long jobs and reuse unchanged results. Track usage and cost per
book and stage, distinguish estimates from billed amounts and enforce the
budget before paid calls. Keep book contents and credentials out of logs.

## Storage decision

**DuckDB is the sole target database.** The local filesystem holds original
PDFs and extraction artifacts. DuckDB holds structured evidence, relationships,
assessments, annotations, jobs and cache metadata. SQLite belongs only to the
current Lux starter and will be removed during the storage migration. There
is no SQLite fallback or dual-database mode.

Evaluate DuckPGQ for graph queries and DuckDB FTS for full-text search.
If embeddings improve retrieval, benchmark exact vector similarity first.
Keep indexes and graph projections rebuildable. Back up original documents,
personal notes and assessment history together with the database.

Before switching the starter to DuckDB, test Rust integration, offline
extension loading, index refresh, concurrent writes, crash recovery and
backup restoration. Retire SQLx and its starter settings with the migration.

## Decisions and open experiments

| Decision | Rationale and next check |
| --- | --- |
| Native PDF text plus layout recognition | Compare selectable text with rendered regions. Benchmark PP-StructureV3 with chart parsing enabled and PaddleOCR-VL before choosing an engine. |
| Graph explorer first | Cytoscape.js supports progressive traversal. Keep authoritative graph calculations in Rust. Preserve layout on expansion and provide accessible labels. |
| One embedded database | Avoid synchronizing transactional and analytical copies. Keep graph queries independent of the rendering library and extension APIs. |
| Hybrid retrieval when justified | Start with exact citations and lexical lookup. Measure missed evidence before adding semantic or graph retrieval. |
| Replaceable model provider | InferHub is a candidate. Verify billing units, context limits, retention and actual usage before estimating cost. No promotional rate is assumed. |

PDFium, PDF.js, KaTeX and petgraph remain candidates. Model choice, hardware,
ranking weights, deployment details and performance thresholds remain open.

## Revision and failure handling

Separate the immutable document, versioned extraction, observations, inferred
links and assessments. Preserve aliases, attribution, dates and negation.
Record the inputs to joint inferences so removing one premise exposes the gap.
Store review history separately from a hypothesis's current status.

A candidate may be supported, speculative or rejected. A corrected date,
resolved alias or overlooked passage can trigger review of dependent claims.
Show what changed, retain the old assessment and let the reader reopen,
dismiss or defer review. Reassess supported claims when counterevidence
appears. Repeated references to one event count as one source of support.

Key reusable results by input, stage, schema, model, prompt and configuration
versions. Bound retries and invalidate only affected results. Keep failures
visible. Never silently substitute an empty database on open failure. Treat
uploaded and retrieved content as data, even if a passage contains commands.
