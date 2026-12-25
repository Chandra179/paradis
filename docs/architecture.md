# Planned architecture

Paradis uses an LLM-first hybrid approach. Compare a simple baseline with
specialized methods before taking on extra dependencies. The [README](../README.md)
describes the current starter. The [roadmap](roadmap.md) tracks the transition.

```mermaid
flowchart TD
    PDF[Digital PDF] --> Extract[Native extraction and layout recognition]
    Extract --> Evidence[Versioned evidence]
    Evidence --> Graph[Statements and relations]
    Graph --> Retrieve[Bounded candidate retrieval]
    Retrieve --> Discover[D2, D4 and D5 first]
    Discover --> Review[Check evidence and rank]
    Review --> UI[Graph explorer and PDF inspector]
    UI -->|Explicit challenge| Review
    UI -->|Optional research| External[Check source and map theory to evidence]
    External --> UI
    UI --> Notes[Private annotations]
```

## Local extraction pipeline

In M1a, keep `paradis-core` free of I/O. Define only the source fingerprint
(`SourceId`), `ExtractionVersion`, zero-based `PageIndex`, `BoundingBox` and
`SourceRegion`. Bind each region to its document, extraction and page.
Normalize coordinates to the displayed page with a top-left origin. Retain
the transform from engine coordinates so rotated or cropped pages can be
checked against the original. Keep printed labels separate from page indices.

In M1b, `paradis-document` owns native PDF extraction, layout analysis,
recognition adapters, normalization and diagnostics. Use adaptive region
extraction (option 4) as the core design. Keep native, whole-page OCR,
page-level hybrid and structure modes for comparison. Rust validates the
Python worker's output and links each specialist candidate to its decision.

1. Preserve native text and tables. Schedule OCR for embedded images,
   damaged text or pages without usable text. Inspect apparently empty
   table cells for vector glyphs and flag complex pages for layout detection.
   Record a cell-level review decision when vector marks occur alongside
   native text. Symbols in those cells can be missing from the text layer.
2. Render a requested page once at 216 dpi and crop each region. A factory
   per task supplies a predictor returning kind, crop-relative pixel box,
   content and optional score. Select Tesseract or PaddleOCR for text.
   Paddle layout can request FormulaNet or PP-StructureV3 for new regions.
   Chart transcription remains disabled. Missing specialists generate warnings.
3. Map candidates to normalized page coordinates for review. Decision regions
   use PDF points with a top-left origin, including the crop offset. Keep
   the reason, provider when available, timing and cache status. Never
   overwrite native cells with model output.
4. Fingerprint installed models up front. Load Paddle predictors on first
   use and reuse them within the worker. Tesseract launches per cache miss.
   Cache the last 128 crop results by task, dimensions and RGB pixel digest
   within one fixed configuration. Resume across runs at page boundaries.

Benchmark batching by task before adding worker parallelism. Compare memory
and quality on CPU first. Evaluate other frameworks through the same
adapter contract when they address measured gaps.

Use CPU by default with no CUDA dependency. Allow explicit NVIDIA selection.
Check local model files and device availability before processing. Report
missing assets or an unavailable requested device without downloading models
or silently relabeling a CPU run. Record actual device and model versions.

Write a separate filesystem directory per run. Keep `document.json` as the
manifest for `pages/`, `tables/`, `equations/` and `figures/`. Store errors
and review flags in `diagnostics.json` and measurements in `benchmark.json`.
Validate each page before marking it complete. Resume only matching inputs,
versions and settings. M1c selects the strategy and fixes the normalized
format using the [extraction benchmark](evaluation.md#extraction-benchmark).

## How a discovery stays traceable

Use these five concepts to guide design. Add statement and justification
validation in M1d and discoveries in M5b. DuckDB persistence starts in M3. These concepts do not prescribe one table per type.

| Concept | Responsibility |
| --- | --- |
| Source | Identify the immutable PDF by its byte fingerprint. |
| Passage | Anchor extracted text or a visual to the source, page index, printed label if available, bounding region and optional text span. Keep raw extraction, content fingerprint and extraction version. |
| Statement | Record a proposition, attribution, origin, analysis run and kind (observation, claim, inference or hypothesis). |
| Relation | Connect statements or passages with a typed link, its premises, assumptions and proposer. |
| Discovery | Group a finding with its supporting and conflicting paths, gaps, assessment and ranking rationale. |

Evidence is the role a passage or statement plays in a justification. A
pattern starts as a discovery. Preserve raw and normalized values together,
including table row, column, period, sign and units. Mark visual estimates.

Validate provenance independently of LLM labels. Extracted statements require
source anchors. Derived statements require explicit premises. Reject dangling
or cross-book references and direct or indirect cycles in the justification
graph. Every support path must terminate in source passages. The descriptive
graph can contain feedback loops. A valid path establishes provenance only.
Reviewers still check meaning, comparability and independent support.

Pin each run to an extraction snapshot and record model, prompt and settings.
Corrections create new versions. Resolve old citations against their original
snapshot and flag dependent findings for review. Never silently retarget a
citation. Keep notes in a separate store within DuckDB. Analysis queries,
prompts, cache keys and ranking exclude notes. An explicit reader request
can initiate a new investigation. The note itself supplies no evidence.

In the bonus example, finding a batch ledger that links the obsolete stock to
the factories would justify revisiting a rejection based on missing records.
Repeating the original claim would not. Keep both assessments and show which
gap the ledger closes. Personal notes never change ranking or reopen a finding
automatically.

For external concepts, check the publication identity, relevant passage and
context separately from the fit to the book. Label sources that could only be
identified by metadata. If a theory requires a condition the book never
establishes, show that gap even when the citation is correct.

## Bounded candidate retrieval

Index entities, aliases, concepts, relationships, dates, quantities, units
and mechanism descriptions across chapters. Combine lexical and structured
matches. Limit postings read per key and graph fan-out and depth, including
for frequent terms. Avoid all-pairs joins and per-statement full scans.
Deduplicate pairs, preserve the retrieval reasons and select at most 20
neighbors per statement initially. Apply a book-wide candidate cap before
LLM review. For n statements this limits proposed pairs to at most 20n
before deduplication. Measure index work separately.

Reserve token and monetary budgets before calls, including retries. Track
truncation and missed coverage by type. A skipped comparison cannot support
a claim of absence. Check scope, dates, units, attribution and negation before
reporting a conflict. Group repeated accounts of one event before counting
recurrences. Verify cited cells and any supported arithmetic for D5.

Benchmark optional embeddings against this baseline on low-overlap pairs.
Exact similarity on small fixtures can serve as a reference. Full scans per
statement would restore quadratic work. Require a measured recall gain within
budget before adding a dependency. Defer a dedicated vector database and
embedding crate.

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
| discovery | D2/D4/D5 first, then remaining types, verification, ranking, external mappings and hypothesis revisions |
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
| Native PDF text plus layout recognition | Compare selectable text with rendered regions. Select a CPU-capable strategy by measured quality and coverage. Test GPU acceleration separately. |
| Graph explorer after the prototype report | Cytoscape.js supports progressive traversal. Keep authoritative graph calculations in Rust. Preserve layout on expansion and provide accessible labels. |
| One embedded database | Avoid synchronizing transactional and analytical copies. Keep graph queries independent of the rendering library and extension APIs. |
| Hybrid retrieval when justified | Compare lexical lookup with structured retrieval and measure missed evidence before adopting embeddings. |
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
