# Roadmap

> Current M1b work follows the [external engine comparison](document-engines.md).
> Native, adaptive and hybrid instructions, CLI flags and trial decisions below
> describe historical runs at revision `4fdece5`. Use that revision for replay.

**M1b is open.** The standalone PDF extraction CLI is ready for experiments.
See the [M1b checklist](../TODOS.md) for next steps and the
[architecture](architecture.md) for crate boundaries.

## M1b recovery of financial statement rows

**Blocked.** [Adaptive native row recovery](evaluation.md#native-row-recovery)
matched 26/26 sampled cells across three related reports after revision.
Image-only copies matched 4/26. Evaluate year headings and row alignment
on scans and check other publishers before changing the default.

## M1b selective table retries

**Blocked.** [Selective retries](evaluation.md#selective-table-retries)
placed 85/85 marked amounts on the accounting pages. The two fresh reports
exposed collapsed native grids with 0/16 correct row and year associations
on original pages. Recover native rows before expanding automation.

## M1b financial tables

**Blocked.** [Table reconstruction](evaluation.md#financial-table-reconstruction)
now links candidate cells to OCR blocks in adaptive mode. Validate values,
headers, units and false positives on independently labeled pages before
changing the default. The previous V2 results below are the baseline.

## M1b Benchmark V2

**Blocked.** [Paired regression scores](evaluation.md#benchmark-v2)
resolve the 21 order disagreements for adaptive Tesseract on seen pages.
All caption and footnote links matched the revised checks but still need
review. No numeric table positions, exact equations or chart points passed.
Keep native as default. Independently validate the scorer on fresh labels.
Use the table regions to isolate structure failures from recognition failures
before changing models. The historical Paddle comparison reuses predictions.

## M1b exit audit

**Decision at `464ceb5` — blocked.** Keep native as the default and M1c
planned. DOC-002 fails measured quality checks. DOC-001 and DOC-003 lack
required evidence. The [next evaluation rules](evaluation.md#next-m1b-evaluation)
apply prospectively. Resolve the [blockers in order](../TODOS.md#exit-blockers)
before another feature trial.

### Follow-up source check

The [PDF audit](evaluation.md#source-check-of-the-exit-audit) reproduces
the original rates but finds section-order and chart tick errors in the
draft labels, plus caption and small-marker matching issues. On the
adaptive run, all 21 lost pairs have plausible explanations in the
reference or geometry. The previously reported order disagreements
cannot be attributed to extractor mistakes on this evidence. Missing
structured tables, charts and equations still block M1c. Validate a
versioned replacement scorer against independent labels before tuning.

### Current evidence

The [native](results/m1b-exit-1-native.json) and [adaptive Tesseract](results/m1b-exit-1-adaptive.json)
CPU runs used the same 50 original m1b-1 pages and unchanged scorer.
These are regression measurements on previously seen pages. The labels
are visual AI drafts. Correctness includes flagged candidates. Accepted
coverage counts located units without a review flag, even when wrong.

| Frozen test | Required | Native | Adaptive | Adaptive accepted coverage |
| --- | --- | ---: | ---: | ---: |
| Prose character errors | ≤1% | 0/2,690 | 0/2,690 | 10/10 |
| Correctly ordered pairs | ≥98% | 15/140 | 119/140 | 127/140 |
| Exact table cells | ≥98% | 15/253 | 15/253 | 0/253 |
| Exact equations | ≥95% | 0/10 | 0/10 | 0/10 |
| Chart labels and points | All labels, ≤5% span error per axis | 0/5 labels, 0/20 points | 0/5 labels, 0/20 points | 0/20 |
| Diagram caption links | 100% | 0/5 | 0/5 | 0/5 |
| Footnote links | 100% | 0/5 | 0/5 | 0/5 |

Only prose clears both quality and ≥90% accepted coverage. Adaptive
coverage also clears the order threshold for locating pairs. Eight
accepted pairs disagree with the draft order and 13 are missing. All five diagram regions
were located. Five caption links and four footnote links were proposed,
all flagged, with zero strict matches. Inspect link text and boxes against
the source before attributing failures to extraction or reference errors.
Neither run tested a formula specialist. Their equation results describe
these configurations only.

**Order audit.** All eight disagreements occur on University Physics
physical pages 99 and 149. On both pages the extractor puts anchors 5–6
before 3–4. After removing whitespace, each of those four strings occurs
once in the PDFium text stream on each page in the extracted order.
Check visual section boundaries independently before changing the reader
or labels. On page 150, anchors 6 and 7 each score 0.693 IoU against
the 0.75 cutoff. These two misses invalidate 13 pairs. All eight anchor
strings occur once in that page's PDFium text stream. Keep scores frozen.

| Requirement | Decision | Evidence still needed |
| --- | --- | --- |
| DOC-001 | Blocked | Byte preservation and checkpoint integrity passed the recovery test. Independently reopen every accepted citation after reprocessing and check its page, highlighted evidence, region and version. |
| DOC-002 | Failed | Six categories miss quality targets. Neither run recovered the tested merged header. Accepted sign accuracy is unmeasured with zero eligible cells. Full-page omissions, units, series identity and equation-definition links need reviewed labels. |
| DOC-003 | Blocked | CPU extraction ran locally. Recovery, missing model, malformed output, tampered page and unavailable GPU checks passed. Complete the comparable offline CPU matrix with device and resource records. GPU execution and PaddleOCR-VL are untested and optional here. |

### How the other trials affect the decision

- The original [native](results/m1b-native.json), [Tesseract](results/m1b-adaptive.json)
  and [Paddle](results/m1b-paddle.json) scores replayed. Each had 15/140
  correct pairs and 15/253 exact cells. The historical Paddle run uses
  an earlier worker. It cannot stand in for a current comparison.
- The [development run](results/m1b-dev-3-sections.json) produced 135/135
  correct cells under review, 5/5 footnote links and 128/140 order pairs.
  [Revised order labels](results/m1b-dev-3-order-v1.json) gave 140/140.
  The [reserve pilot](results/m1b-reserve-1.json) reached 77/78 cells
  with selective routing and 0/3 exact equations. Different pages, missing
  development artifacts and draft labels prevent pooling these scores.
- [Crop and notation checks](results/m1b-dev-3-selected.json),
  [formula verification](results/m1b-verification-1.json), the
  [formula audit](results/m1b-formula-audit-1.json), [model matrix](results/m1b-paddle-matrix-1.json)
  and [routing pilot](results/m1b-routing-1.json) guide error analysis.
  Selected crops and formatting checks cannot establish strict page accuracy.
- [Bar extraction](evaluation.md#bar-formats-and-axes) recovered 240/240
  numbers after tuning, with 188/240 strict associations. [Table comparison](evaluation.md#chart-to-table-reconciliation)
  found 139 agreements and 143 unresolved readings. Neither BLS report
  yielded candidates. Agreement within a PDF cannot validate missed charts
  or substitute for independent labels.

### Audit checks and reproduction

Run `make check` and `python scripts/restore_m1b.py NEW_DIR --rescore`
in the extraction environment. The audit passed 19 Rust and 97 Python
tests, lint, formatting, the coordinate proof and CLI smoke checks.
See `exit-1/REPRODUCE.txt` in the restored
archive for fresh runs. The CPU reruns took 12.85 and 37.52 summed page
seconds with peak worker RSS of 62,896 and 114,832 KiB respectively.
Concurrent work, startup, child memory and reconciliation limit timing
comparisons. These are measurements only.

In a separate adaptive Calculus run, SIGTERM after page two left two
committed pages. Restart reused both, completed five, preserved source
bytes and verified every page hash. All five block lists matched a clean
run. The GPU probe returned `NVIDIA GPU unavailable`. This test covers
a short subset. The 500-page recovery trial belongs to M2.

## M1b automatic traces and links

The [50-page rerun](evaluation.md#automatic-traces-and-source-links)
recovered 5/5 footnote links and all five caption starts. Adaptive Tesseract
traced seven series without reference inputs. Strict caption and chart
scores remain zero. Series identity, inline errors and independent
validation still block M1c. Keep native as the default.

## M1b chart probe

[Assisted tracing](evaluation.md#assisted-chart-tracing) recovered 20/20
estimates within tolerance on five development charts. The caller supplied
x coordinates and selected the curves. Automatic series and label extraction
remain open for DOC-002. Keep M1c blocked.

## M1b formula and inline review

The [crop audit](evaluation.md#formula-crop-audit) found that seven of ten
detected equations met the overlap requirement. Neither model matched the
strict LaTeX labels. S took 12.76 seconds on ten draft crops and L took
246.03 seconds. Keep native as the default. DOC-001 still needs independent
anchor checks after reprocessing. DOC-002 remains open for inline errors,
chart values and definition links. The local CPU probe supports DOC-003
for this subset. The complete comparison and interruption checks remain
part of the release decision.

## M1b recovery rerun

Adaptive Tesseract recovered [135/135 cells and 128/140 ordered pairs](evaluation.md#outlined-numbers-and-column-order).
The remaining disagreements involve section boundaries. Independent review,
formula recognition, chart points and explicit links remain open.

## M1b fresh development sample

The [50-page development comparison](evaluation.md#fresh-openstax-development-benchmark)
uses new OpenStax pages and provisional labels. Adaptive Tesseract ordered
103/140 pairs correctly. Both modes recovered 121/135 cells with all grids
under review. Neither established chart, formula or link quality. M1b stays
open pending independent validation, higher coverage and specialist testing.

## M1b reading order trial

The [five-page trial](results/openstax-columns.json) found 35 of 40 anchors
after the adaptive routing fix. All 106 matched pairs were in order.
Five marginal box misses cost 34 pairs. See the [method](evaluation.md#physics-column-trial).
Use fresh pages with independent labels before deciding whether to advance.

## Prototype boundary

Option B runs through M5b. Review a book-only report against the frozen
LLM baseline before expanding scope. The report needs inspectable evidence
and basic verification and ranking. The graph UI and later discovery types
are independent of this first product decision.

## When to advance

Each row depends on the preceding row. Use the [evaluation procedure](evaluation.md)
to test the [requirements](mvp.md#acceptance-requirements) in the row.
Change the status to **Passed** only after recording the results below.
Keep **Blocked** for missing evidence and **Failed** for a missed criterion.
Reopen affected rows if a later change invalidates earlier evidence.

| Milestone | Status | Requirements | Required demonstration and measurement |
| --- | --- | --- | --- |
| M0 · Scope | Passed | Documentation | Check links, D1–D9, requirement coverage and consistency with the starter. |
| M1a · Source anchors | Passed | DOC-001 | Define minimal in-memory anchors in `paradis-core`. Test document and version identity, page indices and region bounds. |
| M1b · Extraction experiments | Blocked | DOC-001, DOC-002, DOC-003 | Build the `paradis-document` experiment. Compare the five external engines offline. Save inspectable artifacts and [benchmark results](evaluation.md#extraction-benchmark). |
| M1c · Strategy selection | Planned | DOC-001, DOC-002, DOC-003 | Select a qualifying CPU path and normalized format. Record quality, coverage, resource tradeoffs and GPU validation status. Block if no CPU strategy qualifies. |
| M1d · Evidence integrity | Planned | EVD-001 | Resolve a derived claim to two versioned passages. Reject dangling references, cross-book evidence and circular support. Allow descriptive feedback loops and exclude personal notes from premise inputs. Preserve the old citation after correction. |
| M2 · Production extraction | Planned | DOC-001, DOC-002, DOC-003 | Run the selected pipeline on a 500-page PDF offline. Verify original bytes, regions, normalized values, diagnostics and interruption recovery. Repeat quality checks on held-out pages. |
| M3 · Storage | Planned | NFR-001, DOC-001 | Replace SQLite and SQLx with DuckDB. Restart, retry, interrupt and restore a real database and artifacts. Resolve prior anchors after re-extraction. Verify zero lost or duplicate records and measure graph retrieval and concurrent writes. |
| M4 · Intelligence | Planned | NFR-002, NFR-003 | Extract attributed statements with passage references. Exercise provider success, malformed responses, cancellation and retries. Account for charges, reject over-budget calls and inspect logs for leaked test content. |
| M5a · Retrieval | Planned | DSC-001, NFR-002 | Benchmark lexical and structured candidates on D2, D4 and D5. Measure recall, scaling, truncation and cost. Freeze the comparable LLM baseline. |
| M5b · Option B prototype | Planned | DSC-001, EVD-001, VER-001, RNK-001 | Run the three paired searches and a real book without hints. Check citations, counterevidence, abstention and ranking in the report. Compare usefulness and cost with the baseline. Decide whether to expand. |
| M5c · Mechanisms and gaps | Planned | DSC-001, EVD-001 | Test D1, D3, D6 and D8 individually. Trace intermediate premises and distinguish missing evidence from incomplete search. |
| M5d · Analogies and hypotheses | Planned | DSC-001, EVD-001 | Test D7 and D9 against superficially similar passages and unsupported speculation. Require explicit limits and discriminating observations. |
| M6 · Verification | Planned | VER-001, RNK-001 | Repeat retrieval, verification and ranking across D1–D9, including the bonus example. Check duplicate suppression, justified abstention and the ten-result cap. Score the ranked list. |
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

### M1a · Source anchors

**Passed** for the in-memory portion of DOC-001 on 2026-12-25 UTC. Codex
reviewed the working tree based on `165ed0b` on Linux x86_64 with Rust
1.100.1. Run `cargo test --locked -p paradis-core` for the six synthetic
cases in [the core crate](../crates/core/src/lib.rs). All six passed with
zero failures, skips or unrun cases.

The tests distinguish sources, extraction versions and physical pages.
They verify expected bounds and round trips for cropped pages at all four
quarter turns, plus fractional coordinates within 1e-10 engine units.
All invalid page, crop and rectangle cases were rejected. The workspace
suite passed 16 tests including the ten starter tests. Formatting, Clippy
and `make verify` with cargo-deny 0.22.3 passed. Cargo still warns about
the unused workspace dependency `example`.

These fixtures exercise geometry and identity only. The caller supplies
the page count and extraction version. Actual PDF alignment, extraction
quality and performance remain to be measured in M1b and later stages.

### M1b · CPU extraction experiment

**Blocked** pending representative accuracy measurements for DOC-001,
DOC-002 and DOC-003. On 2026-12-25 UTC Codex tested the working tree based
on `165ed0b` on Linux x86_64, AMD EPYC 9V74, four CPU quota, 32 GiB RAM.
Use the [CLI instructions](../README.md#extract-a-pdf) and the four-page
[synthetic fixture](https://github.com/Chandra179/paradis/blob/4fdece5259ad0b17e0de674926a6c3efd48c0afc/crates/document/fixture.py) for each mode in its
own directory. Python 3.12, pdfplumber 0.11.11, PaddleOCR and PaddleX 3.8.0,
PaddlePaddle 3.3.1, mobile v5 detection and recognition, 144 dpi OCR.
The worker blocks Python network connections during extraction. No paid calls.

| CPU mode | Pages completed | Model load (s) | Total page processing (s) | Peak worker RSS (KiB) |
| --- | --- | --- | --- | --- |
| native | 4/4 | 0.00 | 0.011 | 31,664 |
| paddle | 4/4 | 7.06 | 11.323 | 929,380 |
| hybrid | 4/4 | 6.83 | 2.220 | 893,560 |
| structure | 4/4 | 22.74 | 79.957 | 2,956,516 |

Measurement only. Single runs shared CPU resources with other work. Native
and hybrid preserved the signed table cell `($8M)`. Both OCR modes recovered
the embedded sentence on page three. Native flagged the gap. The equation superscript became plain text in those three modes.
The structure retry retained the exponent, recovered the embedded sentence
and preserved the signed table cell in HTML. Chart labels alone do not establish the
series. No engine selected.

All 18 workspace tests passed. The CLI smoke test verified source bytes,
recovery from a simulated two-page checkpoint and rejection of a tampered
page, changed input, invalid PDF and missing models. Rust tests rejected
malformed worker output. An explicit GPU request failed as expected. GPU
execution and PaddleOCR-VL remain untested. The four synthetic pages do
not cover the proposed 50 annotated pages or a full book.

PP-StructureV3 required pinning tokenizers 0.22.2 for formula recognition
and supplying the local text-line orientation model. The chart-enabled trial
failed with incompatible PP-Chart2Table weights. Keep chart transcription
disabled until a compatible checkpoint is verified and rerun that benchmark.

### M1b · OpenStax CPU trials

**Blocked** for DOC-001 through DOC-003. Codex tested the working tree based
on `165ed0b` on 2026-12-25 UTC, Linux x86_64, four shared CPU cores and
32 GiB RAM. See the [sample and procedure](evaluation.md#openstax-exploratory-benchmark).
These are development probes. No acceptance cutoffs were calibrated on them.
Measurements include contention from overlapping runs.

**Full book.** Native mode processed 629/629 physical pages of OpenStax
*Principles of Finance* in 110.15 s elapsed, including 104.49 s of page
work, with peak worker RSS of 99,968 KiB. Source fingerprints matched.
627 pages yielded text. Pages 1 and 2 had none. Of 338 proposed tables
on 256 pages, 173 had only one column. Inspect these before treating them
as financial data. The worker returned 259 image regions and reported 137
omissions across 134 pages. Images on PDF pages 6 and 21 extend beyond
the visible page. Test intersection with the visible area before dropping
such regions. Vector warnings on 548 pages were too broad to route charts.

**Model coverage.** Used [PaddleOCR 3.8.0](https://github.com/PaddlePaddle/PaddleOCR/releases/tag/v3.8.0)
and PaddleX 3.8.0 with local models. Only native extraction ran on the
entire book. The following small tests have different inputs and timings.

| Probe | Result and limits |
| --- | --- |
| PP-DocLayout_plus-L and PP-DocBlockLayout | On Finance p. 81, Calculus p. 56 and Physics p. 54, the first identified the finance chart and table and calculus formula regions. The second produced one broad region per page. No box-overlap score yet. |
| Table classification, structure and cell detection | PP-LCNet classified two synthetic 3×3 tables with and without rules and the ruled Finance Table 3.2 crop correctly. SLANeXt_wired and wired RT-DETR-L each returned 9 and 14 cells on the ruled examples. SLANet_plus and wireless RT-DETR-L each returned 9 on the borderless example. Counts alone do not check cell boundaries or assignment. |
| PP-OCRv5 mobile and server | The 3.3.1 oneDNN path raised a PIR attribute conversion error. Non-accelerated runs were stopped for resource cost. With PaddlePaddle 3.2.2 and oneDNN, mobile read all 12 numeric cells on Finance p. 81 and ran on two other pages. Server read those values from a crop and transcribed a separate formula crop. No full-book OCR comparison. |
| PP-StructureV3 | Two real crops completed in 172.98 s including startup. Finance Table 3.2 retained all 14 cells as HTML. The first expression in Calculus Table 1.7 became just `+c`. Chart recognition remained disabled in the CLI. |
| FormulaNet_plus-L | On four manually cropped rows from Calculus p. 56 at 216 dpi, three expressions were equivalent after ignoring LaTeX spacing and delimiters. The fourth, f(x−c), gained a fraction with an empty denominator. |
| Hybrid | Two cropped pages and one full physics page completed in 223.24 s. The finance chart gained 22 OCR blocks including erroneous labels. The calculus table stayed on the native route and lost the expressions in its first column. |
| PaddleOCR-VL 1.8 | Direct 0.9B recognition with a table prompt reproduced all 14 cells in 89.55 s after loading. This used a manually supplied region. |

The VL 1.8 pipeline with PP-DocLayoutV4 also yielded the correct 14 HTML
cells on the finance crop, taking 105.38 s after startup. Neither VL trial
establishes page-wide table recall.

**Chart retry.** The official [safetensors checkpoint](https://huggingface.co/PaddlePaddle/PP-Chart2Table_safetensors)
used all supplied weights. PaddleX still logged a missing token embedding
key. The config ties embeddings to the output weights. Verify that loading
behavior before deployment. Direct chart inference matched the two printed
bar heights in the synthetic fixture (174.83 s) and sampled six points on
Finance Figure 3.2 (153.05 s). Comparing to the rendered line confirmed the
endpoints (0 pizzas, $30) and (50 pizzas, $5). Intermediate values are
estimates. The nearby Table 3.2 describes a different demand schedule.
It would be incorrect to use that table as ground truth for this chart.
These trials do not enable automatic chart transcription in the CLI.

**50-page comparison.** Both methods finished 50/50 pages. Poppler 25.03.0
provided the reference text. Counts are word-token occurrences matched on
the same page. Native took 7.73 s wall time. RapidOCR with PP-OCRv6 small
took 568.40 s summed across renders and inference, excluding startup.
Hardware was shared. These timings are illustrative.

| Book | Pages | Reference | Native matched / emitted | OCR matched / emitted |
| --- | ---: | ---: | ---: | ---: |
| Finance | 30 | 12,439 | 12,339 / 12,448 | 12,402 / 13,151 |
| Calculus | 10 | 2,308 | 2,308 / 2,308 | 2,302 / 3,249 |
| Physics | 10 | 3,182 | 3,182 / 3,182 | 3,176 / 3,832 |

The calculus result shows why this is not an accuracy score. A perfect
native match still omitted expressions absent from the reference layer.
Additional OCR tokens mix real figure content with errors. Before M1c,
annotate representative regions, evaluate automatic routing against those
annotations and rerun the competing pipelines under isolated conditions.
GPU, complete book OCR and a full 50-page comparison of the CLI hybrid and
structure modes remain unmeasured.

### M1b · Adaptive region extraction

**Blocked** pending representative annotations and the quality gates above.
On 2026-12-25 UTC, Codex tested option 4 in the same CPU environment.
The lightweight Tesseract 5.5.0 run preserved the ordered native text
strings on all 50 OpenStax sample pages. It spent 66.68 s in page processing.
16 pages requested no specialist. Of 32 OCR requests, 20 produced review
candidates and 12 produced no new result. The run deliberately omitted
Paddle models, leaving 73 formula requests and 10 layout requests unserved.
No OCR crops hit the cache. These counts measure routing and coverage only.

Both Tesseract and PP-OCRv5 mobile recovered the scanned fixture sentence.
The automated checks also cover lazy reuse, cached crop placement, cell
provenance, missing chart recognition and checkpoint validation.

On the three-input fixture, the first adaptive run found all eight empty
first-column cells in Calculus Table 1.7. FormulaNet interpreted table rules
as notation. Moving each crop edge inward by two PDF points yielded 8/8
matching expressions after ignoring whitespace and LaTeX delimiter sizing.
This is a tuned development example. Inline math in partially populated
right-column cells remains missing. The updated run also used layout
detection on Physics p. 54 and returned two unverified formula candidates.
Finance chart OCR produced labels without verified series data.

The updated run took 199.11 s elapsed, including 151.02 s of calculus page
work and 22.44 s of lazy loading across all pages (already in page times).
The routing rules also changed between runs. No speedup claim follows.
Benchmark formula batching and lighter models on held-out pages before
adding parallel workers or selecting a default.

### M1b · Formula batching and validation

**Blocked** pending held-out evaluation. On 2026-12-25 UTC Codex ran the
[formula probe](evaluation.md#openstax-exploratory-benchmark) on the same
eight development cells with PaddlePaddle 3.3.1 and four CPU threads.
Prediction times exclude startup. Other checks overlapped the large run.

| Model | Batch sizes in order | Seconds per eight cells | Matches |
| --- | --- | --- | --- |
| PP-FormulaNet_plus-S | 1, 4, 1 | 5.11, 5.07, 4.64 | 7/8 each |
| PP-FormulaNet_plus-L | 4 | 162.16 | 8/8 |

The small model read `cf(x)` as `c f^x(x)` every time. Keep the large
model and single-region inference until broader comparisons justify a
change. The new inline-content heuristic flagged both headers and all
eight right-column cells for review. It does not recover missing symbols.

`make check` passed locally in a clean Python 3.12 environment, including
19 Rust tests, six routing tests, the CLI smoke test and the exact-real
crop proof. Removing the horizontal offset in a temporary copy produced
a counterexample. This proof covers coordinate arithmetic only.

### M1b · Reference set m1b-1

On 2026-12-25 UTC Codex visually checked selected regions on 50 pages
outside the earlier development sample. The set uses 25 Financial Accounting,
20 University Physics Volume 1 and five Calculus Volume 1 pages. The
overlap check rejected Physics page 64 during preparation. Page 74 replaced
it. All 50 generated pages matched their original PDF renders at 108 dpi.

The [region packet](evaluation.md#reference-set-m1b-1) contains 253 table
cells, ten formulas, five charts, five diagrams, 40 column reading anchors,
ten prose excerpts and five footnote links. AI visual review used Poppler
text as a starting point for text and order anchors. The separate 2,194
draft lines have no scoring authority. Full-page review, independent human
verification and the extraction comparison remain open. **Blocked** for M1c.

### M1b · First automated region scores

**Blocked** for M1c. On 2026-12-25 UTC Codex evaluated revision `35d380c`
with the working-tree [scorer](evaluation.md#score-an-extraction) on m1b-1.
Native and adaptive with Tesseract 5.5.0 and no Paddle weights each
completed all 50 pages on CPU. Their frozen scores were identical. Page
processing summed to 7.04 s and 31.01 s respectively in one sequential
trial. Startup and scoring are excluded.

| Target | Observed in each run |
| --- | --- |
| Prose | 0 edits in 2,690 normalized characters across ten excerpts |
| Order | 15/140 correct pairs, 8 reversed, 117 missing |
| Tables | 15/253 exact cells, all flagged, 238 missing, no accepted sign sample |
| Equations | 0/10 structured formulas |
| Charts | 0/5 printed label sets and 0/20 points |
| Diagrams | 5/5 boxes localized, 0/5 explicit caption links |
| Footnotes | 4/5 exact texts in matching regions, 0/5 explicit marker links |

The lightweight adaptive run recorded 14 unavailable layout requests and
one unavailable formula request. OCR overlapped nine marked tables without
returning their structure. The only matching grid came from Accounting
page 712. Test the full specialist configuration before choosing a router.
Sixteen additional accounting grids (242 cells) were transcribed from
rendered pages by AI after extraction and kept separate. Full-page labels,
independent human review and the remaining CPU comparisons are outstanding.

### M1b · Adaptive PaddleOCR CPU comparison

**Blocked** for M1c. On 2026-12-25 UTC Codex ran the adaptive worker
from `fa26523` on all 50 frozen pages. Each configuration used the same
worker fingerprint and the same three PDF subsets. The scorer rechecked
the original renders, page mappings and extraction hashes. The linked
JSON summaries exclude book text and page-level predictions.

| Run | Page time | Exact formulas | Correct table cells | Correct order pairs |
| --- | ---: | ---: | ---: | ---: |
| [Native](results/m1b-native.json) | 7.04 s | 0/10 | 15/253 | 15/140 |
| [Adaptive with Tesseract only](results/m1b-adaptive.json) | 31.01 s | 0/10 | 15/253 | 15/140 |
| [Adaptive with PaddleOCR](results/m1b-paddle.json) | 3,360.59 s | 0/10 | 15/253 | 15/140 |

All three had zero edits in 2,690 marked prose characters and zero correct
chart points, caption links or footnote links. Every correct table cell
required review. The PaddleOCR run took 3,378.31 s including setup across
three CLI invocations. No pages were resumed and no crops hit the cache.
Peak worker RSS was 2,068,216 KiB. Single runs are exploratory.

- FormulaNet used 3,081.98 s (91.7% of page time) for 174 candidates across
  the pages. Only ten target expressions were scored. Calculus pages 42
  and 52 cleared the location threshold. Extra LaTeX grouping or different
  environments prevented exact matches. All five Physics targets had
  overlapping candidates below 0.75 IoU (0.54–0.70). Their notation looks
  plausible on inspection. Three calculus targets had no overlapping formula
  candidate. Preserve the frozen scores and audit box padding and notation
  separately on development fixtures.
- PP-OCRv5 mobile used 180.70 s for 45 requests. Layout detection used
  86.47 s for 14 pages. None of the accounting pages reached layout
  detection and the router never invoked PP-StructureV3. Chart transcription
  remained disabled, leaving 14 chart requests unavailable.

Keep native as the default. Next, test routing embedded table images to
layout detection on development pages and measure the added cost. A
standalone structure run and the remaining CPU comparisons are still open.

### M1b · Four-page routing check

**Blocked for M1c.** The [development measurements](results/openstax-four.json)
use the working tree based on `2c1da03`. The m1b-1 annotations were unavailable.
The earlier 50-page scores describe the earlier worker. These four pages
were selected for inspection and cannot establish held-out accuracy.

Build a single PDF with pypdf 7.4.2 using one-based PDF pages in this order
from the pinned OpenStax editions in `reference.py` and `benchmark.py`.
Use Financial Accounting 104, Finance 81, Calculus Volume 1 113 and University
Physics Volume 1 56. Use a fresh CLI output directory per configuration.
Provide an empty model directory for adaptive Tesseract, omit FormulaNet S
for adaptive large and install both sizes for selective. The wall times
include startup. Peak RSS covers the Python worker only. These are individual
CPU runs across two cloud sessions with no control for contention.

| Configuration | Wall time | Peak worker MiB | Table blocks | Equation blocks |
| --- | ---: | ---: | ---: | ---: |
| Native | 0.98 s | 36 | 3 | 0 |
| Adaptive Tesseract | 2.02 s | 80 | 3 | 0 |
| Adaptive Paddle selective | 207.49 s | 4,042 | 6 | 19 |
| Hybrid | 229.42 s | 1,290 | 3 | 0 |
| Full-page PaddleOCR | 241.45 s | 1,268 | 0 | 0 |
| Adaptive Paddle large | 245.04 s | 3,757 | 6 | 19 |
| Standalone PP-StructureV3 | 310.95 s | 5,064 | 3 | 1 |

Block counts include duplicates and review candidates. Full-page PaddleOCR
emitted 155 text blocks, all flagged for review.

- **DOC-001** All saved source copies match the input hash. Full citation
  correctness and stability after reprocessing remain unmeasured.
- **DOC-002** Both adaptive Paddle runs returned three specialist tables
  alongside the three native grids. On visual inspection a specialist
  replaced a comma with a semicolon in an owner label. The demand curve
  triggered a chart request, but numerical transcription was unavailable.
  On the calculus equation, S substituted empty parentheses for a subscript
  zero without triggering verification. Adaptive L preserved the zero.
  Standalone structure changed a velocity variable. On the physics page,
  13 of 18 S predictions triggered verification, costing 120 seconds.
  Reading order, signed values, links and category coverage need independent
  scoring. Keep all specialist output under review.
- **DOC-003** Local CPU models ran with the worker's offline hook. The
  development run did not isolate the machine from the network or test
  interrupted full-book recovery, GPU parity or PaddleOCR-VL end to end.
  Automated checks passed with 19 Rust and 25 Python tests.

Keep native as the default. Prioritize a reproducible private reference,
then measure duplicate suppression, missed regions and verification errors
on separate development data before running the held-out comparison.

### M1b · Selective verification and table consolidation

**Blocked for M1c.** The [selective rerun](results/openstax-retest.json)
used the same four-page PDF and model configuration. Three native grids
were preserved unchanged. All three specialist grids moved to review
alternatives, leaving three table blocks instead of six. One cell differed.
All three specialist calls still ran. Chart transcription remained unavailable.

The new subscript check escalated the empty parentheses in the calculus
subscript. L returned the correct zero and preserved the velocity variable.
Both predictions remain inspectable and the result requires review.
The 14 large-model checks took 357.65 s, including lazy loading. Wall time
was 629.18 s and peak worker RSS was 4,202,432 KiB. The earlier 207.49 s
trial ran in a different session. Other work ran during this measurement.
Repeat on an idle machine before attributing timing differences to the changes.

The [replacement packet](evaluation.md#replacement-review-packet) has
50 verified renders and pending labels. Preserve the original scores.
Next, reconcile independent labels and check overlap, then compare
verification policies against actual transcription errors. Keep native
as the default. Automated checks passed with 19 Rust and 31 Python tests.

### M1b · Series labels and source scoring

**Keep M1b open.** The [source audit](evaluation.md#series-identification-and-source-checks)
checks caption lines and displayed equations against rendered development
pages. It also checks named traces without supplying stroke choices to
the extractor. The additional labels are development drafts. Independent
review and broader chart coverage remain outstanding.

Prioritize the conflict between layout detections and inline outlines.
The small model can read more selected gaps when the vector crop survives.
Compare crop selection on separate pages and retain raw predictions for
review. Keep native as the default.

### M1b · Inline crops and section boundaries

The [latest rerun](evaluation.md#inline-crop-selection-and-corrected-section-order)
prefers complete inline outlines when the layout prediction falls inside
them. It also recovers the four missing calculus annotations. The 12
reading-order corrections agree with the PDF text stream and visible
section breaks. These examples remain development data. Check held-out
pages with different fonts, plot styles and overlapping formulas before
changing defaults or moving to M1c.

### M1b · Restored benchmark evidence

The [archive](evaluation.md#m1b-evidence-archive) reproduces all three frozen
aggregates with the scorer from `3b00078`. Two candidate and three dev-3
Accounting pages overlap m1b-1. None of the ten reserve pages overlap these
three sets. Check them against other experiments and obtain independent
labels before treating any as held out.

Keep native as the default. The next comparison should test independent
pages for unsafe table skips, incorrect inline symbols, section boundaries
and chart labels. Repeat the seven CPU configurations on the same inputs
and report verification misses separately. Keep M1b open.

### M1b · Ten-page reserve pilot

The [three CPU runs](results/m1b-reserve-1.json) use one visual AI draft per
page. These ten pages now belong to development. No human review has been
recorded. Keep native as the default and M1b open.

| Mode | Page time | Correct cells | Correct order pairs | Exact equations | Exact caption links |
| --- | ---: | ---: | ---: | ---: | ---: |
| Native | 2.17 s | 70/78 | 6/56 | 0/3 | 0/1 |
| Adaptive Tesseract | 4.67 s | 70/78 | 56/56 | 0/3 | 0/1 |
| Adaptive Paddle with selective verification | 1,289.43 s | 77/78 | 56/56 | 0/3 | 0/1 |

All three matched the selected prose. All matched cells require review.
Native missed 47 order pairs and reversed three. Both adaptive modes linked
the correct diagram but omitted the inline time expressions from its caption.
Paddle localized all three equations. Physics p. 776 matched after notation
normalization. On p. 777 the first subscript 1 was read as a parallel symbol.
The Accounting p. 697 result was truncated.

The 26 large-model checks used 890.49 s, about 69% of Paddle page time.
None of the three scored equations triggered a large-model check.

### M1b · Selective formula replay

The [replay](evaluation.md#selective-formula-replay) caught both previously
unchecked errors and reduced large-model calls from 26 to 21. Strict matches
remained 0/3. The larger model recovered the interest calculation but confused
both dollar signs with section signs. Keep native extraction as the default
and all specialist equations under review. Next, obtain blind readings of
all 41 crops and test currency, scripts and simple expressions on fresh pages
before drawing conclusions about accuracy or end-to-end speed.

### M1b · Source context and formula boundaries

The [source audit](evaluation.md#formula-source-audit) found six incomplete
reserve regions and two fresh regions missing the tangent operator.
Selective verification improved presentation matches from 21 to 24 of 41.
Both models lost the dollar sign in two fresh inline calculations that native
text preserved. Next, compare automatic boundary expansion against the
original crops on new pages. Check missing units, operators and prose leakage.
Keep M1b open pending independent review. Native remains the default.

### M1b · PaddleOCR selection and tuning

The [CPU matrix](evaluation.md#paddleocr-model-and-parameter-matrix) found
a task-specific difference. PP-OCRv5 Mobile matched seven currency examples
at 216 DPI. FormulaNet S, M and L missed the dollar sign in both shared
examples. A lower threshold recovered one low-confidence calculation but
nearly doubled proposal volume. Retain native text, the current model defaults
and review status. Test Mobile on independently selected financial pages
with missing native text before changing routing. Compare Medium with the
current verifier on longer equations and check disagreements visually.

### M1b · Content-aware routing

The [paired pilot](evaluation.md#content-routing-pilot) found both currency
products with Mobile. Native text already contained them. Medium checked
twice as many formulas in less verifier time, with no measured gain in
math token matches. Keep this route experimental. Before changing defaults,
independently label symbol errors versus LaTeX formatting differences,
test malformed fractions that bypass verification and repeat on new pages.

### M1b · Chart labels and formula comparison

The [CDC pilot](evaluation.md#cdc-charts-and-math-formatting) exposed footnote
digits merged into bar values. Font-size separation helped on these two
reports. Keep it diagnostic until automatic series, sign, unit and footnote
association are validated on independent pages. The math replay isolated
formatting differences without changing the frozen scores. Keep M1b open.

### M1b · Automatic vector bar associations

The [six-report trial](evaluation.md#automatic-vector-bars) recovered complete
associations on 17 development plots and none of four subsequent plots.
The [follow-up](evaluation.md#bar-formats-and-axes) recovered all printed
numbers after tuning. Subgroup headings and caption meaning remain open.
Keep native as default. Test single-series plots, category-colored bars,
separate scales and missing legend keys on fresh publishers. Verify
footnote targets and reject sign or unit changes before accepting evidence.

### M1b · Chart and table consistency

[Published table checks](evaluation.md#chart-to-table-reconciliation)
remain review-only. Prioritize explicit subgroup labels, multirow headers
and rate denominators. Require independent checks on additional publishers
before treating matched numbers as reliable evidence.
