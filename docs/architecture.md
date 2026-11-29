# Paradis architecture

This document describes the current implementation in this repository. It separates implemented behavior from optional analysis and from ideas documented as research directions.

## Purpose and boundaries

Paradis is an evidence-backed information-extraction and review workbench. Its current core workflow is:

1. Accept saved text or HTML, feed records, or content acquired through an approved source policy.
2. Record whether each input was accepted, skipped, uncertain, restricted, or deferred.
3. Normalize usable content and identify candidate dates, quantities, ranges, and relationships.
4. Tie each candidate to an immutable document version and exact UTF-8 byte spans.
5. Let reviewers verify selected passages and compare reported values while preserving corrections, conflicts, and source lineage.

The system records what documents say. A candidate or a `direct_report` assessment is not a determination that the underlying statement is true. Missing or ambiguous provenance remains unknown instead of being treated as independent support.

## System overview

```mermaid
flowchart LR
    Person[User]

    subgraph Web[Browser application]
        UI[React and Vite]
        Docs[Documents workbench]
        DiscoverUI[Discovery page]
        APIClient[Typed JSON API client]
        UI --> Docs
        UI --> DiscoverUI
        Docs --> APIClient
        DiscoverUI --> APIClient
    end

    subgraph Backend[Rust server]
        Router[Axum routes]
        Acquisition[Feed and Hacker News imports]
        Discovery[Saved HTML and sitemap discovery]
        Crawl[Profile-limited live crawl]
        Persistence[SQLite persistence]
        Router --> Acquisition
        Router --> Discovery
        Router --> Persistence
        Crawl --> Persistence
    end

    subgraph Library[Shared extraction crate]
        Screen[HTML screening]
        Normalize[Text and HTML normalization]
        Metadata[Local publisher metadata]
        Version[Versioned normalized document]
        Candidates[Typed candidate extraction]
        Analysis[Reported-value analysis]
        Screen --> Normalize
        Normalize --> Version
        Normalize --> Metadata
        Version --> Candidates
        Candidates --> Analysis
    end

    Person --> Web
    APIClient --> Router
    Acquisition --> Library
    Discovery --> Library
    Router --> Library
    Persistence --> Router

    subgraph CLI[Command-line tools]
        Snapshot[paradis-snapshot]
        Answer[paradis-answer]
        CrawlCLI[paradis-crawl]
    end
    Snapshot --> Library
    Answer --> Library
    CrawlCLI --> Crawl
    Crawl --> Library
```

The main crates are:

| Component | Responsibility |
| --- | --- |
| `web/` | React/Vite UI. The Documents page submits snapshots, imports feed titles, displays evidence, and submits reviews. The Discovery page inspects links in a supplied snapshot. |
| `crates/server/` | Axum API, runtime configuration, SQLite access, feed/discovery routes, live Hacker News capture, and the operator-configured crawl CLI. |
| `crates/extraction/` | Reusable parsing and extraction logic. It does not require the API or database for snapshot and answer CLI use. |
| `crates/server/migrations/` | Embedded SQL schema changes applied when the server starts. |

The router is assembled in [`crates/server/src/lib.rs`](../crates/server/src/lib.rs). The extraction crate exports document, evidence, screening, feed, discovery, candidate, and reported-value types from [`crates/extraction/src/lib.rs`](../crates/extraction/src/lib.rs).

## Document extraction flow

```mermaid
sequenceDiagram
    participant User
    participant UI as React UI or CLI
    participant API as Axum document route
    participant Core as extraction crate
    participant DB as SQLite

    User->>UI: Submit text or HTML snapshot
    UI->>API: POST /documents/extract
    API->>API: Validate source ID, format, size, and retention
    API->>Core: Inspect snapshot in blocking task
    Core->>Core: Screen HTML, normalize text, read local metadata
    Core->>Core: Hash source version and extract candidates
    Core-->>API: Inspection, screening, metadata, candidates
    API->>DB: Transactionally store attempt, document, and candidates
    API-->>UI: Attempt disposition and optional document detail
    UI-->>User: Show normalized text and highlighted evidence
```

`POST /documents/extract` accepts `html`, `html_body`, or `text` and limits the request body to 2 MiB. CPU-bound parsing and extraction run in a Tokio blocking task. An attempt is recorded even when content is skipped or uncertain. When an eligible document is retained, the server stores the document and candidates in a transaction. See [`routes/documents.rs`](../crates/server/src/routes/documents.rs).

### Normalization and screening

`InputFormat::Html` parses the HTML, screens it, and selects main content. Screening uses bounded fingerprints and explicit signals to identify conditions such as a soft 404, parked domain, consent-only page, empty body, or likely JavaScript shell. Outcomes are `Eligible`, `Skipped(reason)`, or `Uncertain(reason)`.

For eligible HTML, the normalizer prefers semantic `main` or `article` content. Where there is no semantic landmark, it can use the `legible` parser. It removes common boilerplate and hidden elements. If selected content is empty, it tries marked article/main regions and then a body fallback. `html_body` renders the body without main-content selection or the normal HTML screening path. Plain text has line endings normalized and surrounding whitespace trimmed. Local metadata extraction reads HTML meta tags and JSON-LD without resolving remote contexts; it records the selected field origin and disagreements.

The implementation is in [`normalize.rs`](../crates/extraction/src/normalize.rs), [`screening.rs`](../crates/extraction/src/screening.rs), and [`metadata.rs`](../crates/extraction/src/metadata.rs).

### Candidate extraction

The default `Extractor` compiles built-in patterns; candidate patterns are not currently supplied by a runtime rule file or the source registry. The registry governs acquisition permissions and retention. The baseline emits these typed values:

| Candidate kind | Current behavior |
| --- | --- |
| `date` | Recognizes full ISO dates and named month/day/year dates. Calendar parsing validates the date and emits an ISO value. A bare year is not a date candidate. |
| `quantity` | Recognizes a number with a supported currency or measurement/time unit, percentage, or other explicitly listed unit. |
| `quantity_range` | Recognizes explicit lower and upper numeric bounds with supported range wording or separators and a shared unit. |
| `relationship` | Recognizes a constrained set of surface patterns, returning subject, predicate, and object text. |

Numbers support signs, comma-grouped integers, decimals, and scale words such as thousand, million, billion, and trillion. The rule ID identifies the matching pattern—for example, `iso_date`, `number_with_unit`, `scaled_number_with_unit`, `range_with_unit`, or `explicit_relationship`. The extractor version identifies the implementation version. At most 2,000 candidates are emitted per document.

Relationship extraction is intentionally limited. The surface path checks complete sentence/clause patterns, rejects selected uncertainty cues, and filters some coordinated objects. An optional dependency-parse path can emit transitive-verb and copular relationships from externally supplied token annotations. It verifies the annotation's normalized-text hash, byte ranges, and dependency tree before using it. The server's default snapshot endpoint calls the surface extractor.

The rules and candidate values are defined in [`candidates.rs`](../crates/extraction/src/candidates.rs); optional dependency validation is in [`dependencies.rs`](../crates/extraction/src/dependencies.rs).

## Document identity and evidence

A `DocumentVersion` contains a source ID, raw payload digest, normalized-text digest, normalizer version, and exact normalized text. Its stable ID hashes a domain prefix plus length-prefixed values for the source ID, normalizer version, raw payload digest, and normalized-text digest. This means identical source/content/normalizer inputs reproduce an ID; a different source or normalization version produces a different version. If a retention deadline is attached, the document ID is further scoped to that deadline.

An evidence span identifies a document version and a half-open byte range `[start_byte, end_byte)`. The library rejects empty, out-of-bounds, or non-UTF-8-boundary ranges. It also checks that the bytes at that range equal the stored quote. Relationship candidates retain separate evidence spans for the subject, predicate, and object.

Candidate replay identity is based on document version, byte span, extractor version, and rule ID. On re-import, the server reuses a stored candidate ID only when its value, quote, and argument evidence still agree with the same identity.

## Reported-value analysis

The `paradis-answer` command and the crawl workflow can analyze already-retained normalized text against a question. This is separate from the browser's human-selected `/reviews` flow.

```mermaid
flowchart TD
    Inputs[Question and retained normalized documents] --> Extract[Extract dates, quantities, ranges, and relations]
    Extract --> Sections[Label Markdown-style body and reference sections]
    Sections --> Context[Build sentence context for each quantity]
    Context --> Score[Compute lexical BM25 relevance]
    Score --> Assess[Apply subject overlap, negation, hedge, and section rules]
    Assess --> Normalize[Normalize supported units with exact decimal strings]
    Normalize --> History[Mark superseded reports as historical]
    History --> Lineage[Resolve source dependence and independent attestations]
    Lineage --> Group[Group equivalent current values and preserve conflicts]
    Group --> Report[Emit evidence, explanations, scores, and unknowns]
    NLI[Optional local NLI model: raw diagnostic scores] -. does not set support status .-> Report
```

### Relevance and assessment

Question terms are lowercased alphanumeric tokens with a stopword list removed. The context for a quantity is its surrounding sentence. BM25 is calculated with `k1 = 1.2` and `b = 0.75`:

\[
\operatorname{BM25}(q,D)=\sum_{t\in q}\operatorname{IDF}(t)
\frac{f(t,D)(k_1+1)}{f(t,D)+k_1(1-b+b|D|/\operatorname{avgdl})}
\]

\[
\operatorname{IDF}(t)=\ln\left(1+\frac{N-\operatorname{df}(t)+0.5}{\operatorname{df}(t)+0.5}\right)
\]

`f(t,D)` is the term count in a context, `|D|` is its token length, `avgdl` is average context length, `N` is the number of contexts, and `df(t)` is the number of contexts containing the term. BM25 expresses lexical relevance; it is not a probability of support. Scores are recorded with the evidence. Final evidence is sorted by source and text offset, not ranked in the output by BM25 score.

The deterministic assessment then checks whether at least two question terms overlap a context (unless the tokenized question is empty), whether BM25 is nonzero, whether a nearby negation cue appears, and whether nearby language is hedged. Reference-section candidates are labeled `reference_only`. These checks are heuristics, not semantic entailment or factual verification.

Reference headings are recognized from Markdown-style heading lines such as `# References` and `## Bibliography`. Other heading renderings may not be classified as references by this rule.

### Exact unit comparison

For grouping, supported aliases are mapped to comparison units and decimal strings are shifted by powers of ten; values are not converted through binary floating point. Examples include `3,000 grams` to `3 kg`, `1.2 km` to `1,200 m`, and `1,500 milliseconds` to `1.5 s`. Ranges normalize both bounds. Literal extracted values and quotes remain in the report. Bare `$` remains distinct from `USD`, and recurrence such as “per week” remains part of the comparison unit. See [`quantity.rs`](../crates/extraction/src/quantity.rs).

### Source lineage, copies, corrections, and conflicts

The analyzer uses explicit operator attestations, copy/supersession links, source IDs, citations, text attribution, and content comparison to relate evidence. Near-duplicate content is tested with Jaccard similarity over five-token shingles; documents with fewer than 20 tokens do not use this near-duplicate threshold, while exact tokenized matches still compare equal. A Jaccard score of at least `0.9` is considered similar content.

When relations establish the same upstream reporting lineage, copies contribute as dependent reports. Two distinct positive operator attestations can count as independent if no dependence is established. Unknown lineage remains unknown and is not counted as independent support. Explicit supersession keeps older evidence as historical; distinct current values remain separate and are reported as conflicts rather than selecting a winner.

The optional `local-nli` feature loads operator-provided DeBERTa ONNX weights and a tokenizer. It can add raw contradiction/entailment/neutral scores and a raw top label. These scores do not change deterministic support status, do not establish source independence, and do not produce calibrated confidence. The weights are not bundled with the repository.

## Interactive evidence review

The Documents page lets a reviewer select a quote from a stored document version and optionally select the candidate method. The review route:

1. Loads a retained version and checks that the quote resolves at the supplied byte offset. Without an offset, a repeated quote is treated as ambiguous.
2. If a candidate method is supplied, checks that its version, rule ID, quote, and span identify one stored candidate, and verifies any relationship argument spans.
3. Records the reviewer's assessment (`supports`, `different_subject`, or `insufficient_context`).
4. Groups typed values using exact quantity comparison and declared reporting lineage/revision metadata.
5. Preserves conflicting values from one lineage and groups copies with matching payload or normalized-text hashes.

The server verifies the citation mechanically; the assessment is a separate reviewer judgment. Review storage and typed-lineage aggregation are implemented in [`routes/documents.rs`](../crates/server/src/routes/documents.rs) and [`routes/reporting.rs`](../crates/server/src/routes/reporting.rs).

## Acquisition and discovery

The HTTP API accepts saved snapshots and saved RSS/Atom XML. It also offers approved Hacker News API, RSS, and front-page captures. Feed entries retain item identifiers, field locators, timestamps, and links. A retention mode controls whether normalized fields are stored, titles only are stored, or content is withheld as metadata-only.

The Discovery page sends saved HTML or sitemap content to the server. The extraction library resolves relative links, deduplicates and classifies targets, applies the submitted source registry and target budget, and records inspected positions and decisions. Discovery is an offline inspection step; any later fetch is a separate operation.

The `paradis-crawl` CLI is an operator-configured live article crawl. Profiles define source origins, allowed paths, permitted acquisition modes, request budgets, crawl delay, and retention. The crawl is depth- and request-bounded, evaluates robots rules, checks configured destinations and resolved addresses, and stops on redirect/access restrictions. The report records each request and page disposition. Raw response bodies remain transient; only permitted normalized text and evidence are included in retained observations.

Feed and discovery route wiring is in [`crates/server/src/lib.rs`](../crates/server/src/lib.rs). Live request controls and the bounded crawler are under [`crates/server/src/live/`](../crates/server/src/live/).

## Persistence and retention

The SQLite schema is introduced through migrations. The main records are:

| Record | Purpose |
| --- | --- |
| `acquisition_attempts` | Source, format, disposition, reason, screening/metadata summaries, and linked document version. |
| `document_versions` | Exact normalized text, source ID, normalizer version, raw and normalized hashes, and optional retention deadline. |
| `candidates` | Typed value, extraction method, exact quote and byte range, and optional argument evidence. |
| `feed_imports`, `feed_document_locations` | Feed receipts and locators for stored feed fields. |
| `discovery_imports` | Saved-snapshot discovery receipt and decisions. |
| `reporting_revisions`, `document_reporting` | Declared lineage, revision, and supersession relation for documents. |
| `reviews` | Verified selections, assessments, tallies, lineage summary, and retention state. |
| `acquisition_cooldowns` | Per-origin cooldown state shared across server restarts. |

The server applies embedded migrations at startup. It purges expired documents at startup and every minute while running, redacts expired feed receipts, acquisition attempts, and reviews, and retains document IDs in an expiration table for audit behavior. See [`db.rs`](../crates/server/src/db.rs) and [`migrations/`](../crates/server/migrations/).

## Command-line entry points

| Command | Role |
| --- | --- |
| `paradis-snapshot` | Runs the same snapshot inspection and candidate extraction over local UTF-8 text or HTML files. Emits JSON Lines and does not need the server or database. |
| `paradis-answer` | Analyzes retained normalized text, saved crawl reports, manifests, or observations for reported values. Writes a machine-readable report without raw document bodies. |
| `paradis-crawl` | Runs a source-registry-bounded live crawl, then attaches reported-value analysis to the acquisition report. Uses the server's network controls and may share SQLite cooldowns. |

## Current limitations

- Candidate extraction is a code-defined deterministic baseline, not a configurable rule engine or general-purpose semantic extractor.
- The default typed candidate set is dates, scalar quantities, quantity ranges, and a limited set of relationships. It does not provide arbitrary entity, claim, or event schemas.
- Question-to-context matching uses lexical token overlap. Synonyms, implicit subjects, and complex coreference may not be recognized.
- A deterministic `direct_report` is an evidence candidate for review, not an assertion of truth.
- Independent-source counts require positive lineage evidence. Unknown lineage is not promoted to independence.
- NLI is optional and diagnostic until calibrated on held-out publishers.
