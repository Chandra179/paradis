# Roadmap

**Next milestone: M1, stable evidence references.** M0 covers documentation
only. The current executable is still the Lux starter. See the
[architecture](architecture.md) for the proposed boundaries.

## When to advance

Each row depends on the preceding row. Use the [evaluation procedure](evaluation.md)
to test the [requirements](mvp.md#acceptance-requirements) in the row.
Change the status to **Passed** only after recording the results below.
Keep **Blocked** for missing evidence and **Failed** for a missed criterion.
Reopen affected rows if a later change invalidates earlier evidence.

| Milestone | Status | Requirements | Required demonstration and measurement |
| --- | --- | --- | --- |
| M0 · Scope | Passed | Documentation | Check links, D1–D9, requirement coverage and consistency with the starter. |
| M1 · Core | Planned | EVD-001 | Resolve a derived claim to two versioned passages. Reject dangling references, cross-book evidence and circular support. Preserve the old citation after correction. |
| M2 · Document | Planned | DOC-001, DOC-002 | Extract representative pages and compare native text with OCR. Check exact PDF bytes, highlighted regions, signed cells, units, chart estimates and subscripts. Record errors and resources. |
| M3 · Storage | Planned | NFR-001, DOC-001 | Replace SQLite and SQLx with DuckDB. Restart, retry, interrupt and restore a real database and artifacts. Verify zero lost or duplicate records and measure graph retrieval and concurrent writes. |
| M4 · Intelligence | Planned | NFR-002, NFR-003 | Exercise provider success, malformed responses, cancellation and retries. Account for charges, reject over-budget calls and inspect logs for leaked test content. |
| M5 · Discovery | Planned | DSC-001, EVD-001 | Run D1–D9 on individual books without hints. Record per-type coverage, misses, costs and the initial LLM baseline. Every candidate presented must resolve to source evidence. |
| M6 · Verification | Planned | VER-001, RNK-001 | Run the paired bonus examples and negative controls. Check counterevidence, duplicate suppression, justified abstention and the ten-result cap. Score the ranked list. |
| M7 · Explorer | Planned | UI-001 | Follow a graph edge to the exact source region and return. Expand and filter without losing focus. Measure interaction latency and layout stability. |
| M8 · Investigation | Planned | INV-001, ANN-001 | Challenge a finding, compare versions and reopen saved notes. Replay with and without a note and confirm identical analytical inputs and unchanged ranking. |
| M9 · Enrichment and revision | Planned | EXT-001, HYP-001 | Test accurate, misapplied and inaccessible sources. Reopen only for a relevant change or explicit request. Preserve prior assessments and the book-only result. |
| M10 · Evaluation | Planned | All MVP requirements | Repeat end-to-end acceptance checks, including the 500-page workload. Compare blinded reader ratings, unsupported findings, time and cost against the frozen baseline. |

## Evidence log

Append a result for each attempt using the [record format](evaluation.md#result-record).
Keep earlier failures visible and link the successful rerun. A milestone with
no supporting result stays open.

### M0 · Documentation review

Passed on the documentation working tree based on `6850bb8`. The
[documentation check](evaluation.md#documentation-check) covers six files,
14 requirement IDs and nine discovery types. Manual review confirmed the
[README](../README.md) separates today's SQLite starter from the planned
DuckDB-only application. No feature benchmark applies to M0.

The [local checks](evaluation.md#local-checks) also passed on the starter
with Rust 1.100.1 and Node 22.24.0. All ten unit tests ran (six example,
four configuration). Cargo warned about the unused workspace dependency
`example`. These tests provide no coverage of M1–M10.
