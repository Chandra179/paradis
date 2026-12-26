# Evaluation and milestone gates

> Current M1b work follows the [external engine comparison](document-engines.md).
> Native, adaptive and hybrid instructions, CLI flags and trial decisions below
> describe historical runs at revision `4fdece5`. Use that revision for replay.

## How we'll measure success

Give Paradis and a general-purpose LLM the same book and comparable budgets.
Blindly compare shuffled findings for usefulness, surprise, citation accuracy
and unsupported connections. Include books or passages where abstaining is
correct. Record which types were attempted, missed or skipped. Report the
number shown alongside precision at ten so sparse results stay visible.

For example, if a run returns three findings and the reader values two,
report **2 useful out of 3 shown** and **precision@10 of 0.2**. The first
measure captures how much of the reader's time was well spent. The second
shows how many useful results filled the ten available places. Record
valid abstentions separately so a short list alone never counts as a failure.

Track time to first useful insight, cost per useful discovery and how often
the reader can follow a claim back to its exact source. Measure extraction
accuracy, runtime, memory and graph responsiveness on recorded hardware.
The key question is whether readers find valuable connections they would
otherwise miss and can independently check them.

## Milestone procedure

The [roadmap](roadmap.md) is the release checklist. This is a manual review
process. The [existing CI workflow](../.github/workflows/ci.yml) checks the
workspace, document extraction fixtures, coordinate proof, documentation,
dependency policy and container build. Product benchmarks and reader
judgments require separate evidence.

1. **Before implementation**, select the requirement IDs and the positive,
   negative and failure cases. Specify expected outcomes and what to measure.
   For a quantitative gate, record the metric, direction, minimum sample,
   baseline, tolerance and pass threshold before evaluating held-out data.
2. **Run the relevant checks** on the proposed revision. Include the actual
   command or manual steps, input version, observed output and counts. Confirm
   the intended tests ran. A green command with zero relevant tests is
   insufficient. Repeat affected checks after fixes.
3. **Decide.** Every required case must pass. A fabricated citation, cross-book
   leak, circular justification, lost record, unauthorized disclosure or paid
   call beyond the cap fails its relevant gate regardless of average scores.
   Missing fixtures, unrun required tests or undefined required thresholds
   block advancement. Record skipped checks separately with reasons.
4. **Record the result** in the roadmap or link a reproducible CI report there.
   Inspect the evidence before changing status. Keep the next milestone
   planned until the current one passes. Re-run affected earlier checks
   whenever parsing, prompts, models, storage or rankings change.

A first benchmark can establish a baseline without a speed target. Label it
**measurement only**. Freeze that result before judging later optimizations.
Do not invent numerical targets or tune a cutoff on the final test set.
Move repeatable checks into CI with the feature they exercise. Use recorded
or synthetic provider responses for routine CI and separately authorized
live comparisons for quality and billing.

## Local checks

From the repository root with the [prerequisites](../README.md#prerequisites)
installed, run the applicable commands. Run `make web-install` first on a
fresh checkout. Check each command's exit status.

```bash
make check
make web-lint web-typecheck web-build
```

Use `make verify` for dependency changes. Test migrations with an isolated
database. Never run destructive recovery tests on a reader's library.

## Prototype gates

**Required invariants.** Resolve 100% of presented references to the right
snapshot and retain 100% of prior citations after correction and restore.
Accept zero fabricated, dangling, cross-book or circular justifications.
Require zero annotation leaks and zero candidate, token or spending limit
violations. Check supported arithmetic against exact expected results on
all applicable fixtures. Abstaining on a required positive case fails it.

**Provisional targets.** Calibrate on development books, then freeze sample
sizes and thresholds before held-out evaluation. Start with at least 90%
candidate recall for each active type and 90% D4 precision. These are
proposals, not measured results. Predeclare D2 and D5 quality thresholds and
the minimum worthwhile reader benefit for the M5b comparison.
Freeze book-wide caps before M5a. An empty denominator
supplies no evidence of passing.

### M5a retrieval benchmark

Label relevant unordered statement pairs independently of retrieval. Include
distant chapters, paraphrases, common terms, aliases and misleading matches.
Compare lexical, lexical plus structured, and optionally embedding-assisted
retrieval under equal limits. Keep tuning books separate. Divide unique gold
pairs retrieved after truncation by all labeled positive pairs per type.
Report counts, missed pairs and low-vocabulary-overlap recall separately.
For multi-passage findings also count complete sets of required links.

Scale from 1,000 to 5,000 and 10,000 statements, including a frequent-key
stress case. Enforce at most 20 candidates per statement and the total book
cap. Record index build time, postings and edges visited, unique comparisons,
actual LLM calls, tokens, latency, memory and cost. Inspect query plans for
full scans per statement or all-pairs joins even when output is capped.
Measure how much recall is lost at each limit.

### Discovery checks by type

Use the [prototype fixtures](mvp.md#mvp-acceptance-checks) and later the
[full workflow](mvp.md#later-workflow-checks). For each active type record
true positives, false positives, misses, abstentions and skips. Calculate
precision as correct findings divided by findings shown and recall as known
findings recovered divided by known findings. Review unexpected valid finds
separately. Distinguish retrieval misses from reasoning and ranking errors.

| Gate | Type | Additional check |
| --- | --- | --- |
| M5b | D2 | Count distinct corroborated events and false recurrences from retellings. |
| M5b | D4 | Check comparability of entity, metric, basis, period and scope. Count false contradictions. |
| M5b | D5 | Verify signs, headers, units, dates and trend direction. Report arithmetic errors separately. |
| M5c | D1 | Check each proposed causal step, competing explanations and unjustified claims of proof. |
| M5c | D3 | Remove a necessary bridge and count dependencies still asserted without support. |
| M5c | D6 | Validate direction and evidence for each edge independently of the feedback loop. |
| M5c | D8 | Restore a withheld record and count false gaps. Incomplete search must remain explicit. |
| M5d | D7 | Review the mapped relationships and where the analogy breaks. Include shared-word decoys. |
| M5d | D9 | Rate grounding, plausibility, alternatives and whether an observation could distinguish them. |

## Extraction benchmark

Use a proposed 50 manually annotated pages for the initial comparison.
Assign each page one primary category to keep the total auditable. Label
all relevant regions, reading order, printed text and expected values.

| Primary content | Pages | Compare against the PDF |
| --- | ---: | --- |
| Prose | 10 | Character edits divided by reference characters |
| Multiple columns | 5 | Correctly ordered reference block pairs |
| Financial tables | 10 | Cell values, row and column headers, units, signs and merged cells |
| Equations | 10 | Exact transcription after fixed whitespace normalization, including subscripts |
| Charts | 5 | Series labels, printed values and error of estimates by series |
| Diagrams | 5 | Region overlap and caption links |
| Mixed layouts and footnotes | 5 | Reading order and footnote links |

Compare adaptive routing with both OCR providers, native extraction,
page-level hybrid and PP-StructureV3 with chart parsing where available
on the same inputs. Include PaddleOCR-VL where hardware permits. Test without
network access after installing models. Record engine, model, runtime,
hardware, device, rendering settings and fixture versions. Require a complete
CPU trial. Repeat supported modes on NVIDIA when available. Compare changes
in text, numbers, regions and review flags against CPU results. Report any
unavailable combination as untested with a reason. An unavailable GPU does
not block the CPU path. Require the same quality gates before enabling a GPU
path for readers.

Score routing separately from recognition. For each labeled region record
whether the correct specialist was requested, whether it ran and whether
its result was correct. Count duplicate and unnecessary requests. Compare
cold wall time, page time, lazy loads, cache hits, unavailable tasks and
peak memory including child processes. Run [the automated checks](../README.md#backend-checks) before comparing real PDFs.

**Frozen M1b quality targets** are ≤1% prose character error, ≥98% correct
reading-order pairs, ≥98% exact table cells and ≥95% exact formulas. Count
omissions as errors. Require 100% correct financial signs for accepted values
and 100% correct page references and valid source regions for accepted
citations. Check that each highlighted region contains its intended evidence.
Report accepted, flagged, missed and spurious items per category. Divide
accepted reference matches by all reference items for coverage. Apply the
[frozen evaluation rules](#next-m1b-evaluation) before scoring held-out pages. Empty samples cannot pass.

**Measurement only** for the first run includes cold model load time,
installed model size, warm time per page, throughput, peak RAM and VRAM
where applicable. Include subprocess resources. Label 500-page projections
separately from measured full-book times. Compare eligible strategies on
coverage and accuracy first, then runtime and memory. Record why the selected
strategy won and which content still requires review.

### Native row recovery

**Review only.** The [adaptive worker](https://github.com/Chandra179/paradis/blob/4fdece5259ad0b17e0de674926a6c3efd48c0afc/crates/document/native_rows.py)
checks for a single merged multiline body below a ruled band of distinct
year headers. It groups native words by vertical position and assigns
values using the horizontal bounds of those headers. Each year must
have at least three numeric observations. A crossing value, conflicting
amounts in one cell or missing label can prevent replacement. The original
grid remains in the routing decision. The CLI's native mode is unchanged.

**Federal Reserve results.** [Placement scores](results/m1b-native-rows-1-scores.json)
use the [same matching rules](#selective-table-retries) on physical pages
6 and 7 of the 2024 and 2023 reports and two more pages of the
[2022 report](https://www.federalreserve.gov/aboutthefed/files/combinedfinstmt2022.pdf).
Each target requires a unique row, year and exact amount. The
reports share a layout and some fiscal years. Labels were transcribed
by AI and need independent human review.

| Source | Original native grid | Adaptive with native words | Adaptive on image-only copies |
| --- | ---: | ---: | ---: |
| 2024 and 2023 | 0/16 | 16/16 | 4/16 |
| 2022 after revision | 0/10 | 10/10 | 0/10 |

The first 2022 run matched 4/10. A dollar sign followed by a dash made
the parser reject the operations table. It now preserves the dash as
printed and marks it for review. The revised 2022 scores include two
parenthesized losses. That report is now development evidence. The
image-only results show the limits of a method that relies on PDF words.
OCR found 20/26 amount tokens. Five of six image-only grids lacked the
year header despite the year tokens appearing in page text. The
[50-page rerun](results/m1b-native-rows-1.json) preserved all category
scores under both measurement versions, including 85/85 numeric positions
on the accounting pages. No report cell was automatically accepted.

**Audit.** The [replay](https://github.com/Chandra179/paradis/blob/4fdece5259ad0b17e0de674926a6c3efd48c0afc/crates/document/rows_trial.py) checks input and
page hashes, rebuilds the text of every proposed cell from its recorded
sources, reads sampled row names, years and amounts back from the saved
PDF coordinates using PDFium, and checks the year, printed dollar symbol and millions scale
for both value columns on each recovered report page. Currency symbols
are column observations. A dollar symbol alone does not identify a currency
code. The worker does not multiply values by the scale or infer zeroes.
Physical text lines remain separate, including section headings and
wrapped labels. The sample does not validate every row in these statements.

### Selective table retries

**M1b remains open.** [Benchmark V2](results/m1b-retry-1.json) reran on
the same 50 development pages as [geometry-1](#financial-table-reconstruction).
The ten marked tables all come from one accounting book. All recovered
cells still require review.

| Marked accounting tables | geometry-1 | retry-1 |
| --- | ---: | ---: |
| Correct dimensions | 10/10 | 10/10 |
| Exact cells | 238/253 | 243/253 |
| Exact nonblank cells | 176/191 | 181/191 |
| Signed numeric values at correct positions | 81/85 | 85/85 |
| Merged headings | 1/1 | 1/1 |
| Automatically accepted cells | 0 | 0 |

**Method.** Adaptive Tesseract checks embedded images without an overlapping
grid or chart. It rejects tick sequences or axis captions with insufficient
row labels or equations. A missing right column, malformed amount, unusually
sparse column or potentially joined headings can trigger a retry. The worker
renders an antialiased page once on demand at 216 dpi and resegments the
crop as a single text block (PSM 6). The limit is three retry requests per
page. A populated grid can also trigger a lazy PP-OCRv5 mobile cross-check
if both local mobile models are installed. The empty-right-column path
uses Tesseract only.

Replacement requires more well-formed numeric cells, compatible row count,
preserved financial values in order, unchanged heading text ignoring
whitespace and the same merged heading. This permits a column split.
A higher value count cannot establish a correct split. Earlier words,
prior grids, alternative grids, conflicts and selected source IDs remain
inspectable in page JSON. A missing amount is never calculated from totals.

**Observed effects.** Eight Tesseract retries yielded six candidate grids.
The extra parenthesis on page 108 disappeared. Page 110 recovered
5,200, 5,100 and 0, plus a space in the Company A heading. Two additional
unscored grids recovered quantity columns on pages 637 and 640. No geometry
grids appeared on the two known physics chart pages, 123 and 151. These
checks do not measure full-page precision. The six other V2 categories
were unchanged. A separate four-page run recorded four Paddle cross-checks
and retained the Tesseract candidates. Both engines proposed incompatible
changes on page 455. The check mark still reads as `|V|`.

**Fresh reports.** We recorded 16 reference amounts from physical pages
6 and 7 of the Federal Reserve Banks' [2024](https://www.federalreserve.gov/aboutthefed/files/combinedfinstmt2024.pdf)
and [2023](https://www.federalreserve.gov/aboutthefed/files/combinedfinstmt2023.pdf)
Combined Financial Statements before testing. The reports share a layout
and one fiscal year. These AI-transcribed labels need human review.
[Diagnostics](results/m1b-retry-1-diagnostics.json) compare the previous
and current adaptive workers on the original and rasterized pages. The
restored `retry-1-reports.pdf` shows each
reference row and excerpts from the resulting native cells.

| Source | Exact tokens before → after | Exact row and year before → after |
| --- | ---: | ---: |
| Original pages | 16 → 16 | 0 → 0 |
| Image-only copies | 13 → 13 | 4 → 4 |

[Scoring](https://github.com/Chandra179/paradis/blob/4fdece5259ad0b17e0de674926a6c3efd48c0afc/crates/document/retry_trial.py) counts exact whitespace tokens
with multiplicity. Placement needs one exact amount under the correct
year with the correct row name in the same grid. The native parser merged
multiple rows into one multiline cell. An existing table suppresses image
reconstruction, so these pages bypassed retries. Next, validate native
grid structure and recover collapsed rows from word coordinates. Use fresh
independent examples before changing the default.

### Financial table reconstruction

**Development evidence only.** The [50-page rerun](results/m1b-geometry-1.json)
uses the original three OpenStax subsets and unchanged V2 rules. All ten
labeled tables are from *Principles of Financial Accounting*. We inspected
these pages during development. No held-out or independently annotated
table set has passed. Native remains the default.

| Full pages | Correct dimensions | Exact cells | Exact nonblank cells | Signed amounts in position |
| --- | ---: | ---: | ---: | ---: |
| Previous adaptive Tesseract | 1/10 | 15/253 | 14/191 | 0/85 |
| Adaptive Tesseract with geometry | 10/10 | 238/253 | 176/191 | 81/85 |
| Archived Paddle OCR replay with geometry | 10/10 | 237/253 | 175/191 | 85/85 |

The first two rows compare full extraction runs. The last row applies
today's reconstruction to saved OCR blocks on ten pages, including an
existing table on page 712. It cannot measure current Paddle routing or
runtime. All 253 adaptive cells require review. Of 238 matches, 62 were
blank. No missing amount is filled from totals. Six other V2 categories
were unchanged, including 0/10 exact equations and 0/20 chart points.

**Controlled comparison.** We supplied identical labeled regions at
216 dpi to PaddleOCR 3.8 TableRecognitionPipelineV2 and the
[geometry comparison](https://github.com/Chandra179/paradis/blob/4fdece5259ad0b17e0de674926a6c3efd48c0afc/crates/document/geometry_trial.py). Layout
detection was disabled. Both used the same PP-OCRv5 mobile detections
and recognition results. The pipeline used table classification,
SLANeXt wired, SLANet plus for wireless tables and the two RT-DETR-L
cell detectors. The [scores](results/m1b-geometry-1-comparison.json)
compare their outputs under the existing V2 grid parser. They include
HTML parsing and formatting effects. Supplying regions removes the
page detection problem.

| Supplied crops | Correct dimensions | Exact cells | Exact nonblank cells | Signed amounts in position |
| --- | ---: | ---: | ---: | ---: |
| Paddle table pipeline | 6/10 | 102/253 | 91/191 | 42/85 |
| Geometry on its OCR boxes | 9/10 | 224/253 | 163/191 | 85/85 |

Geometry skips the nonnumeric page 712 crop. Its full-page results
retain the existing grid. The exported-grid recount in `audit.py`
reproduces these counts. Allowing a space after a dollar sign changes
the pipeline's numeric result to 43/85. Numeric matches tolerate equivalent
minus signs and ignore dollar signs. They cannot establish currency, unit,
scale, column identity or exact transcription.

**What changed.** [Geometry](https://github.com/Chandra179/paradis/blob/4fdece5259ad0b17e0de674926a6c3efd48c0afc/crates/document/table_geometry.py) clusters
OCR words by baseline, uses long vertical rules or recurring right edges,
and keeps separate columns for aligned equation operators. It proposes
a single merged heading above child headers. Both full-page variants
matched the only annotated span, “Other Accounts” on page 455. This is
insufficient to validate general merged cells. The Tesseract worker can
retry up to three image regions per page with PSM 6 when repeated labels
leave the right side empty. It retains only new amount fragments to the
right that lead to a grid proposal. The original page blocks remain available.

**Residual errors.** Page 108 has a spurious closing parenthesis in
`2,125)`. Three amounts are absent on page 110. On page 307 Tesseract
read a plus sign in the heading as “a” despite correct numeric values.
On page 455 a check mark became `|V|`. Inspect `tables.html` in the
restored archive for each crop and mismatch. A rule-only row previously
shifted the totals. A chart on physics page 123 produced a false grid.
The worker now ignores rule-only rows and requires a majority of body
rows with distinct amount cells. This can suppress sparse tables.
The page 123 proposal disappeared. **A false grid remains** on physics
page 151, where the worker grouped horizontal tick labels from a position
versus time chart. The run added 19 geometry grids, nine at labeled
targets, nine elsewhere on accounting pages and one on that chart.
All 476 cell-to-word links resolved to text blocks. The
restored `geometry-1-review.pdf` includes
the ten marked grids and every additional proposal. Two unmarked grids
on pages 637 and 640 lost the quantity column. The ten labels do
not measure full-page precision. Next, annotate unseen
pages including chart decoys, sparse ledgers, currencies and scale factors
before promoting any cell or selecting an OCR engine.

### Benchmark V2

**Development comparison only.** The [paired scores](results/m1b-benchmark-v2.json)
use the same raw predictions under two measurement rules. On extraction
revision `39419e8` we reran native and adaptive Tesseract on the 50 m1b-1
pages. The third column of V2 results reuses an older adaptive Paddle
worker. It cannot establish a current model ranking. All three V1 category
summaries match the previous reports. No extraction rules or weights changed.

| Correct / marked units | Native V2 | Tesseract V1 | Tesseract V2 | Archived Paddle V2 |
| --- | ---: | ---: | ---: | ---: |
| Normalized prose excerpts | 10/10 | 10/10 | 10/10 | 10/10 |
| Ordered pairs | 15/140 | 119/140 | 140/140 | 15/140 |
| Caption identities | 0/5 | 0/5 | 5/5 | 0/5 |
| Footnote links | 0/5 | 0/5 | 5/5 | 0/5 |
| Exact grid positions | 15/253 | 15/253 | 15/253 | 15/253 |
| Signed numeric occurrences in table text | 0/85 | Unmeasured | 66/85 | 85/85 |
| Numeric values at correct cell positions | 0/85 | Unmeasured | 0/85 | 0/85 |
| Exact equations | 0/10 | 0/10 | 0/10 | 0/10 |
| Chart points | 0/20 | 0/20 | 0/20 | 0/20 |

**Versioning and provenance.** The [V2 scorer](https://github.com/Chandra179/paradis/blob/4fdece5259ad0b17e0de674926a6c3efd48c0afc/crates/document/benchmark_v2.py)
first runs V1's hash, page render, configuration and source checks. It
applies the [source audit](#source-check-of-the-exit-audit) as a separate
patch pinned to the original label digest. The two section orders and
corrected vertical scale appear in `summary.json`. Original labels and
published V1 scores stay intact. Each row of `pages.json` identifies the
original PDF and physical page, subset hash, zero-based page index,
extraction version, page hash, reference box and contributing block IDs.
These checks establish file identity. Human verification of citation
meaning is still required.

**How to read V2.** Report total reference units, misses, accepted and
reviewed candidates separately. Quality divides all correct units by all
marked units. Conditional accuracy divides by found units. Coverage divides
unflagged units by all marked units. Wrong accepted units are explicit.
Empty denominators produce null rates. For Tesseract all ten links and
all 15 found cells remain flagged, so accepted coverage is zero for those
categories. Do not promote candidates based on a diagnostic match.

- Detection requires the expected block kind at ≥0.50 intersection over
  union. Localization keeps the ≥0.75 threshold with a narrow text exception.
  For columns, detection means at least one anchor, localization all eight.
  Geometry is evaluated before transcription. The exception requires a
  unique nearby line with exact normalized text, IoU ≥0.60, horizontal
  edges within 0.003 page width and center within 20% of reference line
  height. Two recovered anchors explain 13 pairs. Section ordering explains
  eight more. Only 35/40 Tesseract anchor texts match exactly.
- Caption identity requires the figure number, expected prefix ending at
  a word boundary and caption location. A prefix cannot establish full
  transcription. Footnotes require matching marker and note start plus
  either strict marker overlap or a contained box covering ≥20% of the
  marker region. The single-line exception also applies to notes. These
  rules were designed after inspecting the same pages and need unseen
  validation. [Decoy tests](https://github.com/Chandra179/paradis/blob/4fdece5259ad0b17e0de674926a6c3efd48c0afc/crates/document/test_benchmark_v2.py)
  exercise wrong numbers, nearby lines and incorrect associations.
- Number recognition compares multisets of signed decimal values in
  text blocks more than half inside each labeled table. Whole numeric
  tokens allow currency signs, thousands grouping and accounting parentheses.
  Each occurrence can count once. Extra tokens include dates and identifiers.
  Tesseract matched 66 of 73 output tokens and Paddle 85 of 90. Equal
  numbers may coincide. This check cannot establish units, headings or
  correct placement. Exact grid scoring separates 62 blanks from 191
  nonblank positions and tracks shape, extra cells and merged headers.
  No accepted numeric cells means sign accuracy remains unmeasured.
- Formula metrics distinguish transcription, normalized notation and a
  limited arithmetic test for equalities of integer fractions and differences.
  Paddle detected seven equation regions, localized two and matched the
  one supported rational chain on Calculus p. 42. General algebraic
  equivalence and definition links remain unmeasured. No formula specialist
  ran in the two fresh configurations.
- A chart point needs both errors within 5% of the corresponding reference
  axis span. Labels are scored separately. Physics p. 123 uses −6 through
  +6. None of these runs returned qualifying chart blocks. The old labels
  cannot independently establish series identity or full-page omissions.

The [prospective rules](#next-m1b-evaluation) still govern advancement.
Keep V2 as a regression tool pending independent, prediction-free validation.

### Source check of the exit audit

**Verdict — the frozen arithmetic reproduces, but parts of the reference
and matching rules misrepresent what the PDF contains.** Keep the frozen
series intact for regression. The alternatives below are retrospective AI
observations on selected targets. They cannot qualify a strategy.

Open `source-check-1/review.html` after [restoring the archive](../README.md#restore-m1b-benchmarks).
It pairs rendered regions from all 50 original physical pages with the
reference, with additional views of the markers and the full column pages.
[Independent recount code](https://github.com/Chandra179/paradis/blob/4fdece5259ad0b17e0de674926a6c3efd48c0afc/crates/document/exit_audit.py) uses the pinned
editions and exit-1 page hashes. It checks the two runs without importing
the original scorer. It verifies the fixture assumptions, all 15 ratios
and their status per run. The original scores remain [here](roadmap.md#m1b-exit-audit).
The recount is specific to these runs and stops if expected formats change.
Human review and a full-page inventory of unmarked content remain open.

| Adaptive measurement | Frozen | What the source shows |
| --- | ---: | --- |
| Prose edits | 0/2,690 | All ten normalized excerpts occur in the source and match the extracted three-line blocks. This only covers marked excerpts. |
| Reading order | 119/140 | Section order explains eight disagreements. Two exact lines on p. 150 explain 13 excluded pairs. |
| Diagram links | 0/5 | All five have the correct figure number and reference prefix at the expected location. |
| Footnote links | 0/5 | All five linked numbers and locations agree under a containment check. |
| Cells | 15/253 | Only Accounting p. 712 has a matched grid. Of 191 nonblank positions, 14 matched. All 15 matches require review. |
| Equations | 0/10 | No qualifying equation blocks. The ten draft expressions appear consistent with the rendered notation, allowing typography and sentence punctuation. |
| Charts | 0/5 labels, 0/20 points | No qualifying chart blocks. A printed tick is missing from the reference on Physics p. 123. |

**Order.** Each page has eight anchors and 8 × 7 / 2 = 28 possible pairs.
The frozen validator enforces the entire left column before the right.
Physics pp. 99 and 149 each end the review above “Conceptual Questions”.
The upper right continues the review. Read anchors 1, 2, 5, 6, 3, 4, 7, 8
on both pages. Each switch accounts for 2 × 2 pairs. This yields 127/140
without changing the overlap rule. On p. 150, anchors 6 and 7 match unique
text lines with overlap about 0.693 each. Each coordinate differs by less
than 0.003 of the corresponding page dimension. Six remaining anchors yield
15 pairs, losing 28 − 15 = 13. Counting those two lines separately yields
140/140 for order only. Five anchor strings still differ, including four
spaces before periods and the flattened negative exponent on p. 149.
These three pages explain the discrepancy without changing the extractor.

**Links.** Intersection over union divides shared area by the combined
area counted once. The caption regions clear 0.75. The scorer demands
equality between a full caption and a prefix that excludes the figure ID.
Checking the ID and a prefix ending at a word boundary finds 5/5.
A complete transcription can still be wrong, as with the missing vector
symbol on Physics p. 65. The Accounting superscripts 1, 3, 4, 9 and 16
lie inside the reference marker boxes, but ink boxes have only 0.24–0.49
overlap with the larger boxes. Page 41 also misses the note threshold
at 0.734. Checking the marker alone is insufficient. The diagnostic also
requires one matching link and a corresponding note start in the region.

**Tables and signs.** The 253 positions include 62 intentional blanks.
Nine target grids have no matching table block. OCR candidates and embedded
figures provide no row or column assignments. A missing grid loses every
cell, so 5.93% is a structural cell score, not digit accuracy. The reference
marks five negative cells. None was accepted. Sign correctness is undefined.
The current sign check also treats any digit-bearing label as numeric and
checks polarity separately from magnitude. Require typed values and audit
signs alongside exact amounts before promotion.

**Calculation checks.** The archived `arithmetic.py` recomputes both sides
of the trial balance on Accounting p. 285 at $30,040 each. On p. 455 the six
journal column totals agree and each side sums to $7,627. Page 637 gives
$100,500 − $9,400 = $91,100. Calculus p. 42 gives (9 − 0)/(78 − 0) = 3/26.
Strict formula matching strips whitespace and terminal punctuation from
predictions. It cannot establish mathematical equivalence. These runs used
no formula specialist, so this trial cannot measure FormulaNet accuracy.

**Charts.** The scorer takes the larger of the absolute x and y errors
divided by their respective printed spans. At 5%, the p. 123 vertical
tolerance should be 0.05 × (6 − (−6)) = 0.6 m/s. Omitting +6 makes it
0.5 m/s. A faithful tick list would also fail exact label comparison.
A [controlled test](https://github.com/Chandra179/paradis/blob/4fdece5259ad0b17e0de674926a6c3efd48c0afc/crates/document/test_exit_audit.py) injected a
0.55 m/s error into one of the three chart points. The original ticks
yielded two passing points, the printed ticks three. This is a synthetic
check. The real runs still lacked a chart block. The next reference
should preserve displayed strings separately from numeric tick values
and distinguish axis symbols from annotations.

### Next M1b evaluation

Freeze these rules for the next independently labeled set. Keep the
original [m1b-1 policy](#reference-set-m1b-1) and historical scores intact.
Use the [exit audit](roadmap.md#m1b-exit-audit) as the regression baseline.

1. Use at least the 50 pages and category counts above. Exclude every
   previously scored or tuned page, matching edition and physical page,
   including the five reused Accounting pages. Have a human review complete
   pages without predictions. Resolve disputed labels and pin inputs, labels,
   page maps, normalization, scorer and thresholds before inference. Use
   disjoint development data for fixes. Reserve the independent final
   comparison for M1c.
2. Retain ≥90% accepted coverage **in every category**, IoU ≥0.75, prose
   CER ≤1%, pair and cell accuracy ≥98%, exact formula accuracy ≥95% and
   100% exact printed chart labels, caption and footnote links. Use all
   labeled items as denominators. Omissions fail. Report spurious items and
   flagged candidates separately. Empty required samples block the decision.
3. For the next set require ≥95% of at least 20 preselected chart points
   on ≥5 charts to match the correct series within 5% of each axis span.
   Score one-to-one at predetermined positions using automatic series
   selection. Preserve printed versus estimated status on every accepted
   chart value. The 95% rule allows one miss in 20 within the existing
   tolerance policy. The old scorer reports counts only for this measure.
4. Include at least five examples each of signed financial cells, merged
   header paths, units and explicit equation-definition links. Require
   every labeled header path, unit and definition link to resolve correctly.
   Check every accepted financial sign and citation against the PDF, including
   after reprocessing. Require 100% correctness with at least five accepted
   signs and one accepted citation per category. These small samples test
   failure cases and cannot establish population error rates.
5. Compare the seven [CPU configurations](#score-an-extraction) on the
   same inputs against native. Require explicit diagnostics and no lost
   or changed committed pages in recovery. Record unsupported combinations.
   Any missing required measurement blocks advancement. Require one
   configuration to meet all applicable quality and coverage checks together.
   Keep speed and memory observational. Verify the additional checks manually
   with archived item counts until the scorer implements them.

### M1b evidence archive

[Restore the archive](../README.md#restore-m1b-benchmarks) into a new directory.
The separate M1b archive contains PDFs and ZIPs with pieces capped at
48 MiB. The [checksums](../benchmarks/m1b/SHA256SUMS) cover the joined originals.

| Restored location | Contents |
| --- | --- |
| Root | Four original textbooks, California WARN report, exploratory sample PDF and original Extraction, M1b-reference-pack, M1b-scores and M1b-comparison ZIPs |
| `reports/` | Fourteen exports including HTML reviews, Markdown, frozen labels and drafts |
| `runs/` | Original extraction outputs, exploratory probes, source subsets and diagnostics. Historical test logs, failures and detailed scores are under `checks/`. |
| `candidate-2/` | Rebuilt review packet with 50 verified PNGs and blank annotations |
| `dev-3-input/` | Rebuilt development subset and manifest. All 50 rendered page hashes match. |
| `native-rows-1/` | Financial report source comparisons, initial 2022 failure, new PDF, paired subsets and 50-page V2 replay |
| `retry-1/` | Selective OCR trials, paired report inputs, model checks, review PDF and V2 replay |
| `geometry-1/` | Fifty-page rerun, ten raw Paddle crop predictions, grid comparisons, source review HTML and model hashes |
| `benchmark-v2/` | Paired scores, per-page trace records, fresh CPU predictions, review HTML and replay commands |
| `exit-1/` | CPU regression runs, raw predictions, recovery probe, diagnostics, scores and reproduction commands |
| `reserve-1/` | Ten-page pilot, AI drafts, prediction-free review ZIP, three CPU runs, logs, page scores and HTML comparison |

The [published results](results/m1b-dev-3-scores.json) remain in `docs/results/`.
The original development ZIPs for dev-3, recovery, formulas, charts, linked,
series and sections, plus the five-page column trial archive, were unavailable
when this snapshot was made. The commands below for these runs require those
original artifacts. Do not substitute rebuilt inputs for missing labels or predictions.

For each new shareable trial, preserve the source or its existing digest, page map,
configuration, raw predictions, timings, scores, logs and review exports. Record
the code revision and label digest. Add the ZIP checksum and test restoration
before reporting a result. Keep private books, credentials, personal notes,
reviewer identities and unreleased evaluation labels out of Git.

**Access for free at openstax.org.** OpenStax, Rice University.
[Principles of Finance](https://openstax.org/details/books/principles-finance)
by Julie Dahlquist and Rainford Knight (©2026),
[Financial Accounting](https://openstax.org/details/books/principles-financial-accounting)
by Mitchell Franklin, Patty Graybeal and Dixon Cooper (©2019),
[Calculus Volume 1](https://openstax.org/details/books/calculus-volume-1)
by Gilbert Strang and Edwin Herman (©2016), and
[University Physics Volume 1](https://openstax.org/details/books/university-physics-volume-1)
by William Moebs, Samuel Ling and Jeff Sanny (©2026).
The unchanged textbooks and their selected, rendered, transcribed or annotated
excerpts are for noncommercial use under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
Retain attribution in every digital view and check original pages for third-party
credits and exceptions. The [California report](#embedded-image-development-check)
is a separate source. These materials are excluded from the code license.

### Replacement review packet

The [candidate manifest](results/m1b-candidate-2.json) records 50 assignments
across seven categories. Use the four pinned OpenStax PDFs, Python 3.12,
pypdfium2 5.16.0 and Pillow 13.0.0. Keep reviewer copies separate. Supply a
new output directory on creation. To recheck a saved packet, run only the
second command.

```bash
python crates/document/review_packet.py ../bench ../review-50
python crates/document/review_packet.py ../bench ../review-50 --verify-only
```

Each PNG is a 144 dpi render of the indicated one-based PDF page.
The verifier checks the source and PNG hashes and the assignment mapping.
It does not validate the transcriptions. Use separate copies of
`annotations.json` for independent reviews. Resolve unsuitable regions,
reviewer disagreements and page overlap before freezing any release.
The candidate excludes the listed development subsets and four-page
comparison. Finance has had exploratory extraction. Accounting PDF pages
264 and 318 also appear in the recovered m1b-1 labels. Do not claim held-out accuracy.
The current scorer and comparison runner still require the original
m1b-1 reference. No draft can replace it implicitly.

### Adaptive table alternatives

For development, combine native and specialist blocks only when plain
rectangular grids have at least two rows and columns, identical shape and
blank positions, at least 0.90 box IoU and agreement on at least 80% of
populated cells after trimming outer whitespace. These provisional thresholds
control output duplication only. The native grid stays under review. Inspect
`decisions[].alternatives` for the original specialist content, both boxes
and zero-based disagreement coordinates. A disagreement triggers a warning.
Different occupancy, merged cells or unsupported markup retain separate
candidates. Specialist inference still runs and still costs time.

### Embedded image development check

The [California WARN report](https://raw.githubusercontent.com/jsvine/pdfplumber/stable/examples/pdfs/ca-warn-report.pdf)
used here has SHA-256
`f52f80bd057313c8abec2e854c65c4d96658e72744c836e81d3048d8a5861046`.
On page one, render the first pdfplumber table with two PDF points of
padding on all sides at 216 dpi. Embed that raster at its original scale
in a blank 792 × 612 point PDF with a selectable heading above it.
The heading exercises mixed native and raster routing.

Native extraction found no grid on the derived page. Adaptive Tesseract
returned a 37 × 7 review candidate. Comparing by row and column against
the original PDF's native grid gave 185/259 exact matches. Removing
spaces inside the reference dates raised this to 257/259. Visual checks
confirmed two OCR errors. Row 7 including the header lost the last digit
of 41, and row 19 gained a trailing equals sign in the company name.
This single fully ruled grid measures transfer from selectable text to
a raster copy. It provides no evidence for merged cells or borderless
tables and is excluded from the frozen scores.

### Reference set m1b-1

The archived `M1b-reference.json` contains visual targets on 50 physical
pages. The [validator](https://github.com/Chandra179/paradis/blob/4fdece5259ad0b17e0de674926a6c3efd48c0afc/crates/document/reference.py) pins its SHA-256,
book editions, category counts and thresholds. Use the original OpenStax
PDFs from the [exploratory benchmark](#openstax-exploratory-benchmark)
for calculus and physics plus [Financial Accounting](https://assets.openstax.org/oscms-prodcms/media/documents/principles-financial-accounting_-_WEB.pdf).
Work in a separate directory. Use Python 3.12
with the extraction environment and pypdf 7.4.2.

```bash
python crates/document/reference.py ../M1b-reference.json --books ../bench --prepare ../m1b-inputs
```

Omit `--prepare` to validate only. Each generated PDF contains one book's
pages in physical order. Look up the zero-based extraction index in
`manifest.json` under `inputs[book].original_pdf_pages` to recover the
one-based source page. Preparation checks every subset page against its
original at 108 dpi. Never provide the labels or draft text to extractors.

**Frozen region policy.** Require ≥90% accepted coverage in each category
and ≥0.75 intersection over union for each matched target. Match once per
target and count missing items as errors. For prose use the marked lines,
for columns all ordered pairs of the eight anchors, and for tables the
rectangular grid including intentional blanks. Evaluate merged headings
separately. Formula labels omit terminal sentence punctuation. Compare
printed chart text exactly after whitespace normalization. For each
estimated point allow 5% of the printed span on each axis. Require every
caption and footnote link to resolve correctly. Apply the accuracy and
citation targets above. These choices are fixed for this release before
prediction. Report full-page omissions separately after annotation.

### Score an extraction

Run from the repo root after preparing the subsets above. Use one new
output root per configuration. Each book must have its own directory.
For the Tesseract-only baseline, use `--mode adaptive --ocr tesseract`
with `--models` pointing to an empty directory in place of `--mode native`.

```bash
set -e
runs=../m1b-native
for pdf in ../m1b-inputs/*.pdf
do
    name=$(basename "$pdf" .pdf)
    target/debug/paradis extract "$pdf" --mode native --output "$runs/$name"
done
python crates/document/score.py ../M1b-reference.json ../m1b-inputs "$runs" --books ../bench > "$runs/score.json"
```

To reproduce the [PaddleOCR trial](roadmap.md#m1b--adaptive-paddleocr-cpu-comparison),
install the [Paddle dependencies](../README.md#extract-a-pdf), run
`python crates/document/setup_models.py ../models --structure` and export
`OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1` before the loop.
Use a fresh output root and `--mode adaptive --ocr paddle --models ../models`.
The worker requests four CPU threads. Run the scorer again with
`--aggregate` to export counts, timings and configuration without page
records. Task times include lazy loads. Peak RSS covers the worker only.

For a fresh seven-way comparison, install both model sets into one
directory. Use a new output path. The runner prepares the verified subsets
once and writes a private score and a shareable aggregate for each run.

```bash
cargo build --locked -p paradis-document
python crates/document/setup_models.py ../models --structure
python crates/document/setup_models.py ../models --formula-small
python crates/document/compare.py ../M1b-reference.json ../bench ../models ../comparison
```

The runs are native, Tesseract adaptive, full-page PaddleOCR, hybrid,
standalone PP-StructureV3,
adaptive Paddle with FormulaNet L, and adaptive Paddle with S plus selective
L verification. Only the last run exposes S to the adaptive worker.
Compare `formula` and `verify_formula` timings together. The latter records
the small prediction and exact agreement when both models return content.
The private `formula_audit` shows signed predicted-minus-reference edge
offsets in normalized page coordinates and a presentation-only comparison.
It ignores sizing commands, common spacing commands, terminal punctuation
and braces around single alphanumeric script tokens. It cannot establish
algebraic equivalence. A below-threshold candidate remains a miss.

Check distribution rights for detailed reports containing book text.
The scorer rejects changed pages, incomplete runs, inconsistent worker
settings and mismatched source renders. A successful process means the
report was generated. Inspect `tests` for pass, fail and unmeasured results.
No score here authorizes M1c.

Match by block kind and geometry before comparing content. For text,
combine fragments with more than half their area inside the target in
emitted order when their enclosing box fits at least as well as the best
single block. Each block can serve one anchor. Missing anchors invalidate
every affected pair. Collapse whitespace for prose and remove whitespace
and terminal sentence punctuation for LaTeX. Table comparisons use row
and column positions. An absent cell cannot match a printed blank.
HTML grids with row spans are unsupported and reported as misses.

Correctness includes review candidates. Accepted coverage counts matched
units with no review flag, independently of correctness. The units are
excerpts, order pairs, cells, formulas, chart points and explicit links.
A diagram box or footnote text alone earns no link credit. A structured
link requires a target box and matching caption prefix or footnote marker.
Chart points are compared in series order. Route records indicate spatial
overlap only. Whole-page layout requests can touch several objects.
For a missed formula with positive overlap, `below_threshold` preserves
the nearest candidate for inspection without awarding credit. The report
leaves citation correctness and unlabeled regions unmeasured.

## Measurements by stage

| Stage | Test design and report |
| --- | --- |
| M1a | Round-trip valid anchors, including rotated and cropped pages. Reject invalid page indices, non-finite, inverted, empty and out-of-bounds boxes. Distinguish identical coordinates in different documents and versions. |
| M1b | Run the extraction benchmark. Simulate missing models, unavailable GPU, malformed subprocess output and interruption. Verify explicit diagnostics and intact completed pages. |
| M1c | Apply frozen criteria to held-out annotations. Verify that the normalized format preserves raw values, source locations, method and uncertainty. Document the decision in the roadmap. |
| M1d | Build an in-memory claim with two premises. Resolve both to the correct document version and page. Change one premise and verify the old claim still resolves. Reject self-support and multi-hop support cycles while permitting descriptive cycles. Reject notes as premises. Count invalid references correctly rejected. |
| M2 | Repeat the chosen strategy offline on a 500-page book. Compare interrupted and clean runs for omitted or duplicate pages, byte-identical source and correct citations. Recheck signed cells, units, chart estimates and subscripts. Report actual time and memory. |
| M3 | Use identical graph fixtures from 1,000 nodes and 5,000 edges to 100,000 nodes and 1 million edges. Compare known paths, cycles and evidence ancestry. Record load time, memory and p95 lookup latency. Verify offline extension loading, index refresh, crash recovery and backup integrity. |
| M4 | Record input, output, cached and billable reasoning tokens, calls, retries and price units. Reconcile estimated and actual charges, including external tools. Simulate exhausting each cap before retry. Check attribution, premise links and uncertainty against labeled passages. |
| M5a–M6 | Apply the type checks above as each search becomes active. Include an unrelated passage sharing keywords. Record valid citation count, passage support, unsupported links, counterevidence found out of known examples, duplicates, ranking stability and abstentions by type. |
| M7 | Exercise 25, 100, 500 and 1,000 visible nodes with labels. Record node and edge counts, initial layout time, p95 selection latency, pan and zoom frame rate, and memory on the named browser and hardware. |
| M8–M9 | Compare saved assessments before and after annotations, repeated evidence and a genuine correction. Include a fabricated citation, a real but irrelevant theory and a metadata-only source. Count false acceptances, false rejections and inappropriate reopenings. |
| M10 | Run the full workflow on held-out books one at a time. Record time to first useful finding, useful findings per book, cost per useful finding and blinded preferences. Report zero useful findings explicitly when the ratio is undefined. |

Use licensed or synthetic fixtures. Keep private PDFs, credentials and raw
provider responses out of reports. Separate tuning and held-out books. For
performance comparisons, hold hardware and data fixed, distinguish cold and
warm caches and report repeats and variability.

## Reader review

Agree on sample size, acceptable error rates, spending limits and the minimum
improvement worth pursuing before M5b and again before M10. These values are still open. For each
book, give both systems the same access to evidence and disable external
enrichment for the internal comparison. Test enrichment separately.

Hide the system names. Have the reader mark each result useful or not useful,
rate surprise separately and check whether every cited passage supports its
assigned role. A useful finding changes understanding or suggests a concrete
investigation and has a checkable basis. Speculation must identify the gap.
Record disagreements and review false positives as well as missed discoveries.

## Result record

Copy this block into the roadmap evidence log for each feature gate.

```text
Milestone / requirement IDs / revision / date / reviewer
Checks and reproduction steps / CI or report link
Fixture version / hardware / model and prompt versions / budget
Predeclared pass criteria / baseline / measurement-only metrics
Actual counts (passed, failed, skipped, unrun) / measurements / comparison
Decision (Passed, Failed, Blocked) / limitations / fix and rerun reference
```

## Documentation check

Run `make check-docs` to validate links, headings, discovery groups and
roadmap coverage. Review the prose for contradictions separately.

## OpenStax exploratory benchmark

Use a private working directory outside the repository. The public OpenStax
editions are [Principles of Finance](https://openstax.org/details/books/principles-finance),
[Calculus Volume 1](https://openstax.org/details/books/calculus-volume-1) and
[University Physics Volume 1](https://openstax.org/details/books/university-physics-volume-1).
The [archive](#m1b-evidence-archive) includes these editions. The
[benchmark script](https://github.com/Chandra179/paradis/blob/4fdece5259ad0b17e0de674926a6c3efd48c0afc/crates/document/benchmark.py) checks the edition
fingerprints and selects 30, 10 and 10 physical pages respectively.
The combined sample is only for extraction. Do not use the combined PDF
for book-level discovery.

Build the [CLI](../README.md#extract-a-pdf) first. Start from the repo root
with the extraction environment active. Use Poppler's pdftotext and install
pypdf 7.4.2, RapidOCR 3.10.1 and ONNX Runtime 1.32.0 in the evaluation
environment. The separate CPU comparison uses RapidOCR's packaged PP-OCRv6
small detection and recognition weights at 108 dpi with angle classification
off. It is independent of the CLI's PaddleOCR v5 mobile mode.

```bash
repo="$PWD"
bench="$repo/crates/document/benchmark.py"
cli="$repo/target/debug/paradis"
mkdir -p ../openstax-eval
cd ../openstax-eval
for title in principles-finance calculus-volume-1 university-physics-volume-1
do
    curl -fSL "https://assets.openstax.org/oscms-prodcms/media/documents/${title}_-_WEB.pdf" -o "$title.pdf"
done
python "$bench" prepare
"$cli" extract principles-finance.pdf --output full
"$cli" extract sample.pdf --output sample-native
python "$bench" ocr
python "$bench" compare
```

Run in a fresh directory. Each page is compared to its own Poppler text
using the multiset intersection of case-folded word tokens. Divide the sum
of matches by the number of reference tokens for each book. Count native
text lines once, excluding structured tables that repeat the same lines.
This measures agreement with embedded text. It favors native extraction,
ignores word order and most punctuation, and can miss a wrong financial
sign or a missing formula. It cannot replace manual annotation or decide
M1c. Evaluate figure values, signed cells, formula structure and reading
order separately against the rendered page.

For optional CPU region tests, install the [OCR dependencies](../README.md#extract-a-pdf)
and run the commands below from the same evaluation directory. Setup downloads
several GiB. The probes use the same 144 dpi render of Finance PDF page 81.
Compare the extracted cells with Table 3.2 and the chart with Figure 3.2.
These regions were supplied manually and measure recognition only.

```bash
python "$repo/crates/document/setup_models.py" ../models --probes
python "$bench" table --models ../models
python "$bench" chart --models ../models
```

For the adaptive comparison, install Tesseract with English data and run
the following from the same directory. This fixture selects a finance chart,
a calculus table and a full physics page. Check Table 1.7 against Calculus
PDF page 56, including signs, parentheses and the text in the right column.
These are development examples. Reserve separate pages for acceptance.

```bash
python "$bench" regions
python "$repo/crates/document/setup_models.py" ../models --structure
"$cli" extract regions.pdf --mode adaptive --models ../models --output adaptive
"$cli" extract regions.pdf --mode hybrid --models ../models --output hybrid
"$cli" extract sample.pdf --mode adaptive --models empty-models --output lightweight
```

Compare formula recognition on the same eight Table 1.7 regions using the
local models. Each JSON line reports model startup separately from the
timed predictions. Repeat with reversed batch order on an idle machine
before drawing speed conclusions. This development probe ignores only
whitespace and LaTeX delimiter sizing.

```bash
python "$repo/crates/document/setup_models.py" ../models --formula-small
python "$repo/crates/document/formula_bench.py" ../models/PP-FormulaNet_plus-S --batch 1 4 1
python "$repo/crates/document/formula_bench.py" ../models/PP-FormulaNet_plus-L --batch 4
```

### Physics column trial

The [development results](results/openstax-columns.json) use PDF pages
452, 453, 454, 457 and 459 from University Physics Volume 1 in the
candidate packet. These five pages are now development data. Replace
them for a held-out evaluation. The original m1b-1 results remain unchanged.

An AI reviewer marked four single-line anchors per column from the images before
examining predictions. These AI annotations await independent review.
The private archive contains the labels, five-page PDF, runs and scores.
To rescore, extract the archive to a private directory and run
`PYTHONPATH=crates/document python /path/to/orders.py native before adaptive`
from the repository root. The script uses the existing region scorer and
checks each extracted page against its document manifest.

| Mode | Anchors / 40 | Pairs found / 140 | Correct / 140 | Page time |
| --- | ---: | ---: | ---: | ---: |
| Native | 15 | 17 | 14 | 0.80 s |
| Adaptive Tesseract at 0a29653 | 15 | 17 | 14 | 4.65 s |
| Adaptive Tesseract with column fix | 35 | 106 | 106 | 6.66 s |

Each timing sums five fresh CPU page times from one run with no Paddle
models. Repeat under controlled load before drawing speed conclusions.
Full-height margin decorations detected as grids previously blocked
column processing. Adaptive mode now checks horizontal overlap, searches
near the center for a gutter and preserves spaces when splitting lines.
The counts of each whitespace-delimited native word matched the native
baseline on every page. This check cannot establish transcription accuracy.

The five remaining anchor misses had IoU between 0.722 and 0.748 against
the draft boxes. The 0.75 cutoff stayed fixed. Missing anchors count
against the overall 106/140 score (75.7%). Independently check the box
boundaries and test pages with actual spanning tables and footnotes next.

### Fresh OpenStax development benchmark

[m1b-dev-3](results/m1b-dev-3.json) covers 50 physical pages across
Principles of Financial Accounting, University Physics Volume 1 and Calculus
Volume 1. All 50 are development data. The selection excludes the earlier
candidate packet and known development pages. Accounting PDF pages 637, 640 and 712
also occur in m1b-1. Ten pages reserved at that time now form the separate
[reserve pilot](#ten-page-reserve-pilot).

The private archive `M1b-dev-3.zip` contains `labels.json`, the source subset,
per-page predictions, scores and timings. It was unavailable for the
[archive](#m1b-evidence-archive).
From the repository root, set PACKET to the extracted directory. Rescore
without downloading any books or running OCR.

```bash
python crates/document/fresh.py "$PACKET/labels.json" "$PACKET/final"
python crates/document/table_trial.py "$PACKET" "$PACKET/labels.json"
```

For a fresh extraction, install the check dependencies and English Tesseract,
then set BOOKS to the directory containing the three original PDFs named by
the manifest, each with a .pdf suffix. Use an unused output path.

```bash
cargo build --locked -p paradis-document
python crates/document/fresh.py --books "$BOOKS" "$PACKET/labels.json" ../dev-3-new
```

The runner verifies the private label digest, editions, 144 dpi RGB page
hashes and page order. PDF container hashes can change on rebuild. Each
run must match its own input and page hashes. Use the pinned PDFium version.
The extractor runs each mode once with OMP_THREAD_LIMIT=1 and no Paddle
weights. Page time excludes initial startup. Other CPU work overlapped these
trials, so use times only as observations.

| Target | Native | Adaptive Tesseract |
| --- | ---: | ---: |
| Exact prose lines | 10/10 | 10/10 |
| Correct order pairs | 26/140 | 103/140 |
| Exact table cells | 121/135 | 121/135 |
| Exact formulas | 0/10 | 0/10 |
| Chart points | 0/20 | 0/20 |
| Caption links | 0/5 | 0/5 |
| Footnote links | 0/5 | 0/5 |
| Page time | 7.23 s | 19.10 s |

See [scores and coverage](results/m1b-dev-3-scores.json). All table cells
remain under review. Fourteen blank numeric cells on Calculus p. 645 account
for every table mismatch. Both runs recovered all five footnote texts and
localized five diagrams. Neither produced the required links.

The AI draft used renders for grids, equations, figures and chart estimates.
PDFium supplied prose lines, column anchors and footnotes, checked against
rendered crops. This favors selectable text. Chart points sample one series
per plot, using the time-zero series on Physics pp. 768 and 774. The
`visual-ai` field records draft status. Human review remains outstanding.
Four accounting pages were also used for routing development. Keep these
results separate from m1b-1 and retain its original thresholds and scores.

### Native grid routing trial

Adaptive Paddle still runs layout detection. It can skip PP-StructureV3
only when a detected table matches the edges of an emitted native grid
within three PDF points. The grid must have at least two rows and columns,
consistent cell boundaries, plain words in every cell, no overlapping
image and no unexplained marks inside cells. Signs, numbers, merged cells,
blank cells and multiline text stay on the specialist path. The decision
records the retained native region and a skipped status. The grid still
requires review. Skipping removes the opportunity for a second transcription
to catch a plausible but incorrect native word.

The private trial uses Accounting PDF pages 654, 826, 860 and 637 in that
order. Rebuild the baseline binary at b8b0d7d and the updated binary separately.
Use the same local Paddle model directory, including FormulaNet S, and the
same Python environment for each. Run sequentially with OMP_THREAD_LIMIT,
OMP_NUM_THREADS, MKL_NUM_THREADS and OPENBLAS_NUM_THREADS set to 1 and
OMP_WAIT_POLICY set to PASSIVE. Use fresh directories serial-before and
serial-after alongside a copy of probe.pdf.

```bash
"$BINARY" extract "$TRIAL/probe.pdf" --mode adaptive --ocr paddle --models "$MODELS" --output "$TRIAL/serial-$STAGE"
python crates/document/table_trial.py "$TRIAL" "$PACKET/labels.json"
```

Run the first command for each STAGE (before, after), then run the second
once. The comparison checks render hashes, engine and model equality,
different workers, complete outputs, measured calls and emitted blocks.

The [paired trial](results/m1b-dev-3-tables.json) detected identical table
regions. PP-StructureV3 calls fell from eight to six. Both runs kept four
layout calls and three OCR calls. Total page time fell from 266.90 to
201.03 seconds, including lazy model loads. The two skipped grids on
pp. 654 and 826 had no cell disagreements in the baseline. Both runs
emitted identical blocks and matched 50/50 labeled cells, all under review.
The three raster regions on p. 637 still returned no new table. This
single CPU comparison measures a small development subset. It cannot
establish general speedup or accuracy on other documents.

### Outlined numbers and column order

The [recovery rerun](results/m1b-dev-3-recovery.json) uses the same
m1b-dev-3 pages, label digest and scoring rules as the [first run](results/m1b-dev-3-scores.json).
These are CPU development measurements with no Paddle models and no reused
pages. Times include page processing only. Single runs vary with host load.

| Metric | Native rerun | Adaptive Tesseract before | Adaptive Tesseract rerun |
| --- | ---: | ---: | ---: |
| Exact table cells | 121/135 | 121/135 | 135/135 |
| Reading-order pairs located | 35/140 | 114/140 | 140/140 |
| Reading-order pairs correct | 26/140 | 103/140 | 128/140 |
| Page time | 7.15 s | 19.10 s | 22.71 s |

Calculus p. 645 uses outlined digits. Adaptive Tesseract packs a grid's
blank body cells into one OCR request when the header is selectable and
each body cell contains vector marks. It requires a single unsigned
integer per cell, matching glyph counts and confidence of at least 0.85
throughout. Failure leaves the native grid and ordinary routing intact.
The review decision preserves the native grid, source cell boxes and
individual predictions. The recovered 14 values matched the draft.
All 135 cells still require review. Verify signs against the page because
a missing or touching mark can change a number.

Column boxes now follow visible ink when clear boundaries exist. Median
character height prevents a superscript from acting as a section heading.
The [earlier five-page sample](results/openstax-columns-recovery.json)
improved from 106 to 140 correct pairs under its existing labels.

The new sample's 12 remaining disagreements all cross headings on Physics
pp. 658, 659 and 662. The draft orders every left anchor before every
right anchor. The page layout and exercise numbering indicate that both
columns of the preceding section finish before the next heading. The
[post-hoc audit](results/m1b-dev-3-order-audit.json) uses visually marked
heading positions and checks that every anchor still matches the same
block. It gives adaptive Tesseract 140/140. This interpretation needs
independent review. Keep 128/140 as the original-label score.

To rescore the private M1b-recovery.zip archive, set PACKET to the
extracted directory and run from the repository root.

```bash
python crates/document/fresh.py "$PACKET/labels.json" "$PACKET/ink"
python crates/document/order_audit.py "$PACKET/labels.json" "$PACKET/ink"
PYTHONPATH=crates/document python "$PACKET/orders.py" fixedink
```

### Formula crop audit

The [ten-page development trial](results/m1b-dev-3-formulas.json) used
the existing m1b-dev-3 equation labels. PP-DocLayout_plus-L proposed 113
formula regions in 69.39 s. The best overlap on each page was selected
using the draft label, so this trial cannot measure false positives or
end-to-end latency. All ten targets overlapped. Seven met the unchanged
0.75 IoU threshold. Physics p. 751 and Calculus pp. 635 and 639 missed.
Expanding every selected box by one or two points brought the count to
nine in either case. This geometry check did not rerun recognition or
change extraction.

| Input and model | Prediction seconds | Strict matches | Presentation matches | Additional notation rules applied |
| --- | ---: | ---: | ---: | ---: |
| Draft crops, FormulaNet S | 12.76 | 0/10 | 3/10 | 10/10 |
| Draft crops, FormulaNet L | 246.03 | 0/10 | 5/10 | 8/10 |
| Detected crops, FormulaNet S | 12.84 | 0/10 | 3/10 | 10/10 |

The table compares text alone. Requiring localization as well gives
0, 3 and 7 matches respectively for the detected crops. The last column
uses rules written after seeing these predictions. They cover selected
named operators, single-letter accents, bold glyphs under arrows and hats,
display style, a starred exponent and the word “and”. Different formatting
can carry meaning. Neither diagnostic establishes mathematical equivalence.
L still differed on a roman cosine and additional grouping braces.
The original scorer and labels are unchanged.

Replaying the verifier on S draft crops without layout confidence selected
zero checks. All seven presentation mismatches passed through. This sample
does not establish the verifier's ability to catch wrong symbols. Timings
exclude model construction, include first predictions and use one serial
CPU run with four configured threads. Repeat on independent pages.

Use the pinned Paddle environment with both formula models and the layout
model. From the repository root, with the private M1b-formulas.zip
unpacked at `$p`, reproduce the summaries with these commands.

```sh
python crates/document/formula_trial.py "$p/labels.json" "$p/ink" ../models "$p/math" --rescore
python crates/document/inline_trial.py "$p/labels.json" "$p/ink" "$p/checked"
```

To repeat inference, omit `--rescore` and use a new output directory.
For the separate inline trial use a model directory containing only
PP-FormulaNet_plus-S, with Tesseract English installed.

```sh
python crates/document/inline_trial.py "$p/labels.json" "$p/ink" ../probe --prepare
OMP_THREAD_LIMIT=1 target/debug/paradis extract ../probe/eq.pdf --mode adaptive --ocr tesseract --models ../small-only --output ../probe/inline
python crates/document/inline_trial.py "$p/labels.json" "$p/ink" ../probe
```

The [inline probe](results/m1b-dev-3-inline.json) produced 17 review
candidates in 26.97 page seconds (28.52 s wall). The router keeps selectable
text, records the parent cell and sends at most three additional gap crops
per page to S. With layout enabled, overlapping formula detections take
precedence. This probe disabled layout and L to isolate the fallback.
Visual inspection found errors including a wrong upper summation limit,
a changed subscript, an extra accent and a malformed logarithm. These
regions lack independent labels. Candidate counts cannot measure accuracy.

Separately, the native-grid shortcut now checks contrast inside each
nonblank selectable glyph box. Both previously skipped accounting grids
passed this check on their saved regions. A generated invisible word
failed it. Overprinted text can still pass, and faint text can trigger
extra inference. Keep the tables under review.

### Assisted chart tracing

The [five-page probe](results/m1b-dev-3-charts.json) asks how accurately
we can read a colored line at a given x coordinate. It uses the draft chart
pages, their reference x coordinates and a manually chosen stroke. Physics
p. 768 uses the solid line and p. 774 the dashed line. The other plots
use a single solid curve. No reference y values or axis scales enter tracing.

Each page has one native figure. At 144 dpi the probe finds long axes,
checks for regularly spaced grid lines or ticks and reads tick crops with
Tesseract. A majority of non-origin ticks must support a common scale.
It retries inconsistent labels separately and leaves missing values blank.
The probe samples colored strokes by connected component width, which can
fail on annotations, intersections, other resolutions or broken lines.

All 20 estimates fell within 5% of the axis span. The largest difference
was 2.44%. Numeric OCR matched 103 of 108 draft tick positions. Four
missing positions represent two shared origins, and one is an x tick on
Calculus p. 636. Numeric equality ignores formatting. Axis names, units,
annotations and series identities still require review. No chart had all
printed labels extracted. The 3.27 s total covers geometry, OCR and tracing
after rendering. The automatic CLI benchmark remains unchanged.

Unpack M1b-charts.zip into a private directory and set `p` to that directory.
Run from the repository root with Tesseract English available.

```sh
OMP_THREAD_LIMIT=1 python crates/document/chart_trial.py "$p/labels.json" "$p/ink" "$p/new"
```

The private predictions contain the source region, pixel geometry, tick
readings and estimated points. Keep estimates separate from printed values.

### Automatic traces and source links

The [50-page CPU rerun](results/m1b-dev-3-linked.json) used the pinned
development packet. Native took 7.05 page seconds and adaptive Tesseract
29.06. Adaptive preserved 10/10 prose targets, 135/135 table cells and
128/140 ordered pairs. Five footnotes linked to the correct raised number
with matching PDFium glyph bounds. Ambiguous markers remain unresolved.
The marker lookup requires an unrotated page with compatible coordinates.

A caption link records the first full numbered caption line below a unique
overlapping figure. All five localized diagrams have the expected caption
prefix. Four line boxes miss the draft overlap threshold. The fifth has
extra text beyond the draft prefix. Strict matches remain 0/5.

Adaptive Tesseract now checks embedded figures for linear axes and a
colored trace. It samples every two horizontal pixels and emits separate
solid and dashed series as JSON in the chart block. Null samples indicate
missing or ambiguous values. The worker never receives page labels, stroke
choices or reference coordinates. Five charts produced seven series.
All ten axis labels matched, including printed units. Numeric OCR matched
103/108 ticks. Stroke types do not establish series names or legend links.

The [separate audit](results/m1b-dev-3-linked-audit.json) uses the previously
reviewed stroke for each reference and checks the nearest sample at each x.
All 20 estimates met the 5% tolerance. The unchanged strict scorer expects
one ordered list of target points and all printed annotations. It gives
0/20 for these dense series. Review crossings, short segments, color noise
and scale assumptions on independent pages before accepting values.

The [ten-page inline probe](results/m1b-dev-3-inline-scaled.json) used
FormulaNet S alone with adaptive Tesseract. Double-size crops with a
four-pixel border preserve the original coordinates. Suspicious expressions
get a second pass at original size. Inspection of the same 17 gaps found
a corrected upper limit and a removed spurious accent. Incorrect case and
ambiguous logarithm notation remain. These gaps have no independent
labels. The 50-page baselines use no formula model and score 0/10 on the
separate display-equation targets.

Unpack M1b-linked.zip privately and set `p` to the extracted directory.
Run the following from the repository root to rescore.

```sh
python crates/document/fresh.py "$p/labels.json" "$p/linkedfinal"
python crates/document/linked_audit.py "$p/labels.json" "$p/linkedfinal"
python crates/document/inline_trial.py "$p/labels.json" "$p/linkedfinal" "$p/inlinefinal"
```

### Series identification and source checks

The [50-page comparison](results/m1b-dev-3-series.json) keeps the original
drafts and scoring rules. Native used 6.92 page seconds and adaptive
Tesseract 36.30 in a serial rerun. The [source audit](results/m1b-dev-3-source.json)
reports separate development diagnostics. These pages informed the changes.
They cannot establish accuracy on unseen books.

On gridded plots, the worker groups dark glyphs into candidate labels and
reads up to eight crops. It follows a nearby leader to its far end and
requires exactly one trace within ten pixels. It also recognizes horizontal
solid and dashed color keys immediately left of text. That second path has
synthetic tests only. Duplicate names and conflicting assignments are left
unassigned. All chart blocks require review.

The two physics plots with multiple curves produced four correct time
labels and stroke associations. The period on the third plot is an
annotation. The two calculus plots lack their four annotations. In total,
5/9 annotations, 10/10 axis names and 103/108 numeric ticks matched.
The evaluation requires the named trace and correct stroke for the two
multi-series targets. The other three require a unique series. At the
nearest sampled x, 20/20 estimates fell within 5% of the axis span, with
a maximum error of 2.44%. The fixed-list score remains 0/20.

For each diagram the draft caption prefix occurs once in the source text.
PDFium supplies the rest of that line and the union of its non-space
character boxes. Four drafts stop early. The existing exact link test
with the same 0.75 overlap threshold passes 5/5 with these source lines,
compared with 0/5 on the original drafts. This checks first lines only.

For the ten equation pages we ran two additional adaptive Tesseract
extractions with FormulaNet S. One also uses PP-DocLayout_plus-L. To
diagnose whitespace sensitivity we trim each reference and prediction
independently to pixels darker than 175 at 216 dpi. We require one matching
equation at 0.75 overlap after trimming. The notation check uses the existing
limited aliases for accents, named operators, grouping and presentation.
It does not evaluate algebraic equivalence.

Layout plus S localized 7/10 original regions. Strict LaTeX matched 0/10.
The notation check passed all seven localized regions. Trimming blank
margins raised the combined count to 9/10. The Calculus p. 635 draft
clips the lower integral limit and picks up ink from the preceding line.
For a separate visual check, we selected a vertical band for each complete
equation in a wider rendering, then trimmed it to visible ink. All ten
predictions matched these bounds and notation. The bands are recorded
in `source_audit.py` and were chosen after inspecting the misses.

The separate [inline run](results/m1b-dev-3-inline-outline.json) checks
ambiguous case and operator spacing against PDF vector outlines. The
decision records the original prediction when a correction is proposed.
Seventeen visual AI drafts use the earlier probe's regions. They measure
recognition on selected gaps only. Exact comparison includes punctuation.
The notation diagnostic also ignores trailing punctuation.

On the 17 gaps, outline checks raised exact matches from 13 to 16. They
corrected a subscript, a standalone variable and a logarithm. One extra
period remains. All 17 passed the ink and notation check. With layout
enabled only four met the original region threshold and matched exactly.
Trimming both sides to ink localized 15 and matched notation for 13.
Several layout crops override better vector gaps. On these ten pages the
gap probe took 26.31 page seconds and the layout probe 201.83. Other work
ran during the probes. Treat the timings as descriptive only.

Unpack M1b-series.zip privately and set `p` to its directory. Run from
the repository root to reproduce all three summaries without inference.

```sh
python crates/document/fresh.py "$p/labels.json" "$p/series"
python crates/document/source_audit.py "$p/labels.json" "$p/series" "$p/verifiedmath" "$p/inline-labels.json"
```

### Inline crop selection and corrected section order

The [50-page serial CPU rerun](results/m1b-dev-3-sections.json) took
9.96 page seconds for native and 36.39 for adaptive Tesseract. Adaptive
retained 10/10 prose samples, 135/135 table cells and 5/5 footnote links.
The original benchmark scores still use the unchanged draft targets.

The [order correction](results/m1b-dev-3-order-v1.json) records every
reversed pair as two zero-based indices into the original page anchors.
We visually checked the three section breaks. On Physics p. 658 the
summary ends before Conceptual Questions. On p. 659 question 12 precedes
the Problems section starting at 13. On p. 662 problem 58 precedes
Additional Problems starting at 59. These boundaries reverse three, six
and three pairs respectively. No change was needed on pp. 660–661.

All 40 anchors occur exactly once in the PDFium text stream after removing
whitespace. Their stream positions give the same order as the visual
sections. The scorer rejects ambiguous matches or disagreement between
these two sources before checking predictions. Block assignments must
remain identical. The resulting adaptive score is 140/140 versus 128/140
on the draft. This is a reference correction. Human review is pending.

For charts without grid lines the worker groups small colored components
apart from the curve. It reads simple function labels and stacked fractions,
checks dark text for numeric annotations and follows vertical leaders below
the ticks to individual symbols. The parser treats an OCR capital I followed
by n as a natural logarithm only in a supported function expression with
the same argument on both sides. Results remain review candidates. The
two calculus plots recovered their four draft annotations. The strict
fixed-list chart test still cannot score dense traces.

For inline math the worker prefers a bounded vector crop when it covers
at least 90% of a single matching layout detection and the detection covers
at least 40% of the crop. Minor edge overlaps alone no longer veto a gap.
The decision retains the layout region and score. The worker skips that
layout request only when the preferred crop produced output. A failed or
empty crop leaves the layout fallback available. Broad detections and
multiple matching detections retain priority.

The [layout experiment](results/m1b-dev-3-selected.json) used the same
ten equation pages as the [inline-only probe](results/m1b-dev-3-inline-selected.json).
The router replaced 13 layout crops and kept the same 116 formula calls.
With layout enabled, exact matches on the 17 selected gaps rose from 4
to 16. The remaining difference is an extra period. The separate ink
and notation count rose from 13 to 17. These match the inline-only run.
All nine draft annotations matched, and all 20 chart estimates remained
within tolerance. The original exact display formula score stayed at
0/10 and the separate visual ink and notation check stayed at 10/10.

Layout plus FormulaNet S took 160.30 page seconds. The inline-only probe
took 25.99 seconds and omits display detection. The previous trial ran
under concurrent load, so timing differences cannot establish a speedup.

To rescore, unpack M1b-sections.zip privately, set `p` to the extracted
directory and run these commands from the repository root.

```sh
python crates/document/fresh.py "$p/labels.json" "$p/sections"
python crates/document/order_audit.py "$p/labels.json" "$p/sections"
python crates/document/source_audit.py "$p/labels.json" "$p/sections" "$p/selected" "$p/inline-labels.json"
```

### Ten-page reserve pilot

The [pilot scores](results/m1b-reserve-1.json) cover one target per page.
The ten book and PDF page pairs are distinct from the frozen, candidate,
dev-3, exploratory and four-page inputs. Each original page and its subset
copy matched at 144 dpi. A visual AI draft was recorded from the source
before extraction. These are now development pages. No independent human
has confirmed the targets. Keep the original frozen scores separate.

Use the [archive restore command](../README.md#restore-m1b-benchmarks)
with `--rescore`. To recheck only this pilot after restoring into `../m1b`,
run the following from the repository root in the extraction environment.

```bash
python crates/document/reserve.py ../m1b/reserve-1 ../m1b
diff docs/results/m1b-reserve-1.json ../m1b/reserve-1/summary.json
```

For new predictions, copy only `input.pdf` and `labels.json` to a fresh
directory and run `bash ../m1b/reserve-1/run.sh NEW_DIRECTORY MODEL_DIRECTORY`
with the built CLI. The extractor reads only the PDF. Score that directory
with `reserve.py` and retain the new results separately. Give independent
reviewers only `blind-review.zip`, which contains the page images, tasks and
blank annotations. Record disagreements separately from the pinned draft.

The [frozen scoring policy](#reference-set-m1b-1) applies to these regions.
Reading order uses four questions per column in one section on each page.
The journal uses its ruled body as one row and scores the merged heading
separately. Ratings use printed dashes. Plain-text caption math uses 1/8 for
the stacked fraction. Physics p. 777 preserves the printed second term
`y(x,t)` in solution step 2. No chart, footnote or negative financial value
was selected. The results cannot establish full-page coverage or sign safety.

All three CPU runs used the same PDF, one pass and a one-thread OpenMP
limit. Paddle requested four threads and reported using one. Compare these
page times only within this pilot. All times exclude initial process startup.

The first two runs recovered 70/78 table cells. In the adaptive Paddle run
the journal on Accounting p. 705 contributed seven more exact cells. Both
600 amounts and the merged heading matched. An extra colon changed the
account text. All 78 cells remained under review. On p. 767 the native
ratings grid scored 52/52 and an overlapping specialist grid scored 31/52.
The scorer uses the highest IoU and reports competing grids separately
under `table_candidates`. It never selects a grid by its transcription score.

On p. 697 the small formula model stopped after the interest rate digit
and a dangling backslash. The fraction and result were missing. The model
received the right region, but the verification rule did not escalate the
incomplete prediction. It remained a review candidate.

### Selective formula replay

The [development replay](results/m1b-verification-1.json) keeps the ten reserve
pages, layout boxes and small-model predictions fixed. We tuned the rule on
these errors. Only three of 41 regions have pre-existing visual AI drafts.
There is no independent accuracy estimate.

The rule checks a dangling backslash, suspicious scripts and a repeated
equals sign before a fraction even at high layout confidence. Layout confidence
measures detection. For scores from 0.5 up to 0.8, short scalar expressions
can skip verification. Lower scores always trigger a check. The verifier
retains both readings for review when they disagree.

| Measure | Original | Replay |
| --- | ---: | ---: |
| Large-model calls | 26 | 21 |
| Sum of verifier seconds | 890.495 | 777.541 |
| Strict matches | 0/3 | 0/3 |
| Matches after presentation normalization | 1/3 | 2/3 |
| Presentation mismatches bypassing verification | 2 | 0 |

All nine removed checks had byte-identical predictions. We reused 17 prior
checks and ran four new PP-FormulaNet_plus-L checks on 216 dpi RGB crops
with a one-thread OpenMP limit. The model hash matched the pilot. New
timings omit model initialization. The 12.7% reduction in verifier time
combines two runs and does not measure end-to-end speed.

On Accounting p. 697 the larger model recovered the fraction and 150 but
read both dollar signs as `\S`. On Physics p. 777 it corrected the parallel
symbol to subscript 1. Physics p. 776 still matched only after presentation
normalization. The other two new checks addressed a doubled equals sign
and a malformed subscript outside the three scored regions.

[Restore with --rescore](../README.md#restore-m1b-benchmarks) to verify every
decision from the saved predictions. The verification-1 folder includes
`review.html`, crops, `records.json`, raw `extra.jsonl` and logs. For fresh
CPU predictions use a new output directory and the original pilot models.

```bash
OMP_THREAD_LIMIT=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
  PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True python crates/document/verification_trial.py \
  ../m1b ../verification-new --models MODEL_DIRECTORY
```

### Formula source audit

[Results](results/m1b-formula-audit-1.json) cover OpenStax PDF page numbers.
Reserve readings are retrospective visual AI drafts with access to earlier
predictions. Fresh crop labels preceded inference. We then inspected adjacent
text and recorded missing terms separately. These are development diagnostics.
No independent human labels or whole-page recall estimates are available.

| Compared with full source | Strict | Presentation |
| --- | ---: | ---: |
| Reserve small model | 10/41 | 17/41 |
| Original selection | 9/41 | 21/41 |
| Revised selection | 9/41 | 24/41 |
| Revised selection excluding six incomplete crops | 9/35 | 24/35 |
| Fresh Physics selection | 0/6 | 4/6 |
| Fresh Accounting manual selection | 0/2 | 0/2 |

Use the existing strict and presentation scorers. Presentation comparison
preserves operators and grouping. Array wrappers or named function formatting
can still cause mismatches. Seven reserve presentation mismatches bypassed
verification. One dropped the division in the wave speed on Physics p. 771.
The crops on p. 713 omitted Pa and two metre units. Three others cut into
a variable, a subscripted term or a sine expression on pp. 776–777.

PP-DocLayout_plus-L found 33 formula regions on Physics pp. 778–780. We
selected six to test subscripts and simple expressions. The revised rule
requested one check. All six matched the visible crops after normalization.
Two p. 779 boxes excluded the preceding tangent operator. Both FormulaNet
models reproduced the incomplete expressions. No formula regions were
returned on Accounting pp. 696, 699, 701–703. We manually cropped two inline
calculations on pp. 696 and 701. Both models corrupted both dollar signs.
Native PDF text retained $400 × 1.5% and $12,000 × 2%. The manual calls
used no layout score and measure recognition only.

We ran both models on all eight fresh examples for comparison. The selective
choice was replayed from those predictions. Concurrent CPU timings are
unsuitable for speed comparisons. Manually expanding eight incomplete boxes
raised small-model presentation matches from 0/8 to 4/8. Three additional
retries recovered the functions using operatorname notation. One metre unit
remained malformed. No automatic expansion rule was deployed.

[Restore with --rescore](../README.md#restore-m1b-benchmarks) to check the
published scores, fresh PDF crops and prediction hashes. The formula-audit-1
archive includes the raw predictions, crop coordinates at 216 dpi, labels,
a review page and a blind packet with 49 original and context image pairs.
Keep human readings separate from the AI drafts. Exclude these pages from
future held-out evaluation.

### PaddleOCR model and parameter matrix

This CPU development experiment separates locating a formula from reading an
already complete crop. It uses OpenStax PDF page numbers. The visual references
are AI drafts. The sample was selected from earlier errors and does not
estimate accuracy on a new book.

**Model configuration.** We checked the PaddleOCR 3.8.0 documentation for
[layout detection](https://github.com/PaddlePaddle/PaddleOCR/blob/v3.8.0/docs/version3.x/module_usage/layout_detection.en.md),
[formula recognition](https://github.com/PaddlePaddle/PaddleOCR/blob/v3.8.0/docs/version3.x/module_usage/formula_recognition.en.md)
and [text recognition](https://github.com/PaddlePaddle/PaddleOCR/blob/v3.8.0/docs/version3.x/module_usage/text_recognition.en.md)
against the installed wrappers and exported inference configurations. Both
DocLayout models resize to 800 × 800. FormulaNet plus-S and plus-M use 384 × 384
inputs, plus-L uses 768 × 768. The sequence limits are 1,024 tokens for S and
2,560 for M and L. M is the default in the formula wrapper. Paradis explicitly
uses S and selectively checks with L. Rendering at higher DPI changes the
source raster before these transforms. It cannot increase model input size.

**Layout.** Accounting p. 696 and Physics pp. 777 and 779 provide 15 targets.
We used the earlier boxes with the manual source corrections. We excluded
9-13, which combines 9-10 and 9-12, and 9-14, a fragment of 9-11. This design
favors the original plus-L detector. We count one-to-one matches at IoU ≥ 0.75.
A second diagnostic counts regions with at least 99% of their dark pixels
covered by the union of formula boxes. It permits line splits. We count
dark pixels below grayscale 128 on the 216 DPI raster. Ink outside the
reference is a warning about potential extra content. Neither the number
of unmatched predictions nor the ink count establishes precision.

We ran at 144, 216, 300 and 400 DPI with a 0.25 detection floor, repeating
216 DPI with layout NMS on. We replayed score cutoffs of 0.25, 0.50 and 0.75
and expanded horizontal bounds by 0%, 5% or 15% per side. Replays reuse
predictions and timings. Width changes are geometric simulations. V4 was
also scored with its inline formula label excluded. The plus-L oneDNN probe
failed on the first page with an unsupported PaddlePaddle 3.3.1 PIR array
attribute. Compare detectors with oneDNN off. FormulaNet requested oneDNN
and text recognizers disabled it. This machine had no NVIDIA device.

**Recognition.** All three FormulaNet sizes received the same ten 216 DPI
images from the [source audit](#formula-source-audit), including eight
manually widened regions and two currency expressions. S also received the
three other resolutions. We kept strict LaTeX, presentation and function-alias
scores separate. Mobile and Server PP-OCRv5 text recognizers received the
same two currency crops at all four resolutions. Compare plain text after
removing whitespace and terminal punctuation. Preserve internal separators,
currency signs, multiplication signs and percentages.

**Additional accounting checks.** On pp. 706, 707, 713, 718 and 727 we used
the first matching native dollar-times-percent expression to locate the crop
and supply its reference. These checks only measure recognition on selectable
lines. They cannot estimate detection recall or performance on scans.
We ran Paddle batches of 1, 5, 5 and 1 in that order on each set of five,
plus Tesseract with English single-line mode. The first pass includes cold
inference. Model construction, rendering and other workers' time are excluded
from each predict timer. The CPU workers overlapped. Repeat on an idle host
before using these observations for capacity planning.

**Findings.** At 216 DPI plus-L matched 12/15 target boxes at both 0.50
and 0.25. Lowering the cutoff raised coverage of at least 99% of source ink
from 12 to 14 targets while increasing proposals from 24 to 43. The 0.352
proposal on Accounting p. 696 included the entire calculation. PP-OCRv5
Mobile read `$400 × 1.5%` from that actual detector crop. The detector had
no proposal there at 144 DPI, one at 300 and two overlapping proposals at
400. All four returned the correct text. These are observations of the
same expression. A global threshold change would add work across all pages.

With the 0.50 cutoff at 216 DPI, adding 5% to each side gave no additional
matches and added outside ink in seven matched boxes. NMS did not change
the hit count. V4 found displays and split multiline equations into rows.
It matched one whole region and covered the ink of three. The V4 export
advertises an inline class. No such label appeared in this sample even at
0.25. The adapter now accepts that class from compatible models. No default
model, threshold or extraction mode changed.

FormulaNet S matched 0, 4, 3 and 2 of the ten presentation targets in
increasing DPI order. On the original two accounting crops at 216 DPI,
none of the three formula models recovered both dollar signs. The Mobile
text model matched both readings. Server changed the thousands separator
in one. Both text models matched all five additional native readings at
both resolutions and batch sizes. Tesseract preserved the amounts but
transcribed the multiplication signs as the letter x. These examples do
not cover negative amounts, international notation or damaged scans.

| FormulaNet at 216 DPI | Strict | Presentation | Alias diagnostic | Sum of prediction times |
| --- | ---: | ---: | ---: | ---: |
| Small | 1/10 | 4/10 | 7/10 | 29.86 s |
| Medium | 2/10 | 6/10 | 6/10 | 194.04 s |
| Large | 1/10 | 6/10 | 6/10 | 692.75 s |

Medium and Large tied on presentation but differed on individual readings.
Two Medium results enclosed fractions in extra braces. The alias diagnostic
accepts some named function variants that helped Small. None of these
comparisons tests algebraic equivalence. Do not infer a reliable model ranking
from these ten crops. Medium ran in two shards. Times are sums of individual
calls under different levels of CPU contention.

See the [matrix summary](results/m1b-paddle-matrix-1.json). Use the
[archive restore command](../README.md#restore-m1b-benchmarks) with
`--rescore` to verify the saved predictions and page hashes. The
`paddle-matrix-1` directory contains the review HTML, raw outputs, scores,
source crops, model checksums, package versions and fresh inference commands.
Weights are external. Exclude the five additional Accounting pages from
future held-out evaluations.

### Content routing pilot

The opt-in adaptive Paddle route keeps the standard layout threshold and
216 DPI rendering. It looks for single-line selectable currency amounts
multiplied by percentages, sends those boxes to PP-OCRv5 Mobile and records
the native text and any disagreement. Other formula candidates start with
FormulaNet Small. Medium replaces Large for the usual uncertainty checks
and also checks fractions, roots, sums, integrals, environments, chained
equalities or predictions of at least 48 non-whitespace characters. This
tests a combined policy. It cannot isolate the effect of model size alone.
PP-StructureV3 can still load Large during table processing.

Before inference, 12 AI drafts were marked on OpenStax Accounting PDF page
550 and Physics PDF pages 781 and 784. Exclude these three pages from future
holdouts. They cover selected expressions, including two multiline displays
scored as single regions. The pilot measures neither full-page recall nor
human-verified accuracy. Both runs use the same input, shared weights and
CPU thread limits. Each starts a new process. The baseline used commit
`6169ed2`. The second run used the new worker. One run per route in a shared
environment is insufficient for speed claims.

Use the same 0.75 minimum IoU and one-to-one geometry matching for both.
Count math matches with the existing presentation tokenizer. Compare currency
after removing whitespace and rendering escaped dollar, percent and times
symbols. Count native text separately, requiring a matching substring on an
overlapping line. A near miss earns no credit. All model outputs require review.

[Recorded results](results/m1b-routing-1.json) from one overlapping pair of
CPU runs with one OpenMP thread each on a shared four-core quota follow.

| Measure | Standard adaptive | Content |
| --- | ---: | ---: |
| Native currency matches | 2/2 | 2/2 |
| Currency regions located and matched by a specialist | 0/2 | 2/2 |
| Math regions located | 10/10 | 10/10 |
| Math presentation token matches | 1/10 | 0/10 |
| Verifier calls across all candidates | 7 Large | 14 Medium |
| Verifier seconds including load | 352.0 | 189.4 |
| Wall seconds | 582.1 | 457.0 |
| CPU seconds | 589.4 | 467.8 |
| Peak process RSS in MiB | 4135 | 3946 |

The separate Mobile raster check found both currency strings within OCR lines
on page 550. It also emitted a spurious nearby `C.S` fragment. This is a
rendered digital page, so real scans remain untested here. The two specialist
checks took 1.5 seconds. Table inference took 106.8 and 132.6 seconds.

Inspect `routing-1/review.html` after [restoring the archive](../README.md#restore-m1b-benchmarks).
The post-hoc AI notes do not change the scores. For example, Medium restored
the velocity symbol and the slash in kg/m, but extra braces around a fraction
cost a match. Both routes missed the same malformed inline density formula
during verification. The 12 target counts exclude other extracted content.
Review the full pages and decisions in the ZIP for additional predictions.

### CDC charts and math formatting

The [coverage pilot](results/m1b-coverage-1.json) adds both complete public
domain CDC/NCHS Data Briefs [507](https://www.cdc.gov/nchs/data/databriefs/db507.pdf)
and [508](https://www.cdc.gov/nchs/data/databriefs/db508.pdf). Treat all 18
pages as development inputs. The restored `coverage-1` folder contains the
PDFs, references, raw CPU outputs, reproduction commands and `review.html`.

The adaptive Tesseract runs without Paddle models emitted no structured chart
blocks. A separate PP-DocLayout_plus-L CPU pass localized all eight plots
at 0.75 IoU. Boxes were drafted during development. This is a diagnostic.
Seven plots contain grouped, stacked, horizontal or dual-axis bars. Within
the supplied boxes, ordinary PDF word extraction matched 54/72 decimal
labels in order. Separating words by font size matched 72/72 there and
72/72 using detected boxes. For example, a raised 1 attached to 4.99
became 14.99 on report 507 page 4. Preserve the marker for review.
Blindly dropping smaller glyphs could lose a sign or exponent.

Chart types, ordering and stack depths were supplied. The appendix check
confirms numeric occurrences on the listed pages, including duplicates.
Group and series assignments still require independent review. For the
two-line plot on report 508 page 4, the diagnostic uses the supplied region,
linear 0–50 percent scale and initial series order. It samples colored PDF
segments at detected ticks. All eight estimates were within 0.05 percentage
points of the source table. These are estimates, separate from printed
values. The pilot does not measure automatic chart understanding.

The same replay compares the ten routing-1 math predictions per route
without changing frozen scores. A second comparison allows selected outer
groups on fractions and roots, braces on single command scripts and slash
sizing. Standard retained one original match and gained two formatting
matches. Content gained two formatting matches. Both routes left one
malformed prediction and other unresolved differences, including arrays
and unit notation. No score implies algebraic equivalence. The worker now
flags a bare `frac{` for verification when a verifier is available.
No fresh recognition run was used to claim an accuracy gain.

### Automatic vector bars

[Bar trial 1](results/m1b-bars-1.json) ran the adaptive CLI with Tesseract
and an empty Paddle model directory on every page of six CDC/NCHS Data
Briefs. Restore `bars-1` with the [archive command](../README.md#restore-m1b-benchmarks).
Each `runNNN/source.pdf` is the complete original. Inspect `review.html`
alongside `scores.json`. All six reports now count as development material.

The CLI sees only the PDF. It groups filled RGB rectangles by size, gap
and baseline, checks for stacked segments and associates labels by position.
Legend colors must match uniquely in both directions. Native text is
deduplicated and split by size. Unresolved numbers get one tighter spacing
pass. Each reading retains point coordinates, raw text when matched, raised
numeric prefixes or dagger markers when recognized, and review issues.
The marker itself does not establish the meaning of the footnote.

| Input | Bar charts proposed | Number matches | With category, series and unit | Complete charts |
| --- | ---: | ---: | ---: | ---: |
| Development 507, 508, 510–512 | 18/19 | 186/194 | 180/194 | 17/19 |
| Subsequent 513 | 1/4 | 4/24 | 2/24 | 0/4 |

Number matches compare multisets on a page, counting duplicates once per
occurrence. The stricter check requires a unique category and series key,
correct unit and exact printed string. All bars must pass with no extras
for a complete chart. We checked AI draft values against appendix page
occurrences. The appendix sometimes uses a different ordering or precision.
Birth totals are expressed in millions. Label assignments and units require
independent review. No table values or chart metadata were supplied to
the extractor. This is a bar-only test, one target per chart page.
The final 513 report was run after fixing the extractor version. The
reference was drafted from the report after inference, before scoring.
It is a generalization check within a single publisher.

The dual-axis plot in 507 had six numbers without usable associations.
Report 510 page 1 was missed. On 513, three plots with no separate series
keys were missed and the last plot lacked one legend assignment. Five
readings triggered the tighter pass. There were 63 differences between
raw and candidate readings, including unavailable raw words. All vector
bar candidates require review. No model weights were trained.

### Bar formats and axes

The [first pass](results/m1b-bar-types-1-first.json) and
[tuned pass](results/m1b-bar-types-1.json) used adaptive extraction with
Tesseract and no Paddle models. Restore `bar-types-1` and open
`first/review.html` and `review.html` for the two sets of page crops,
candidate readings and references. Both runs include every PDF and CLI
output. The extractor sees only the PDF. The original six reports retain
their draft targets. The additional [CDC brief 514](https://www.cdc.gov/nchs/data/databriefs/db514.pdf)
had draft targets recorded before scoring and became development data
after the first pass.

| Reports | Charts proposed | Numbers | Strict | Axis check | Complete strict | Complete axis |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original six, previous pilot | 19/23 | 190/218 | 182/218 | — | 17/23 | — |
| Original six, both new passes | 23/23 | 218/218 | 184/218 | 216/218 | 18/23 | 22/23 |
| 514 first pass | 4/4 | 19/22 | 0/22 | 1/22 | 0/4 | 0/4 |
| 514 after tuning | 4/4 | 22/22 | 4/22 | 22/22 | 1/4 | 4/4 |

Strict scoring retains the previous exact category, series, unit and value
test. The additional axis check requires a unique category and exact unit
and value for a single series with a caption. It does not score the caption
against an analyst's shorthand. For 507 page 1 it checks year, printed axis
name and value on each scale. Grouped plots still require the legend.
Two labels on 513 page 3 include the full poverty-level qualifier where
the reference abbreviates it. Two matches on 513 page 4 rely on legend
order and are flagged for review.

The first pass on 514 pulled in neighboring prose, missed a short bar and
a neutral total, confused category colors with groups, read 26.7 as 26
and missed a side legend. The second pass stops at column gaps, includes
short bars on a shared baseline, checks within-group colors, joins aligned
decimal suffixes and looks for side keys. No model weights changed.
Neither pass proposed charts on the 40 other pages. Both are limited to
one publisher and one target plot per chart page. The tuned output has
79 differences from raw readings including missing raw strings. For example,
“Yes” on pages 2 and 3 refers to different subgroup headings. Matching that
word alone leaves context unresolved. Appendix checks verify occurrences,
not row relationships. Footnote links and caption meaning still require
independent review. Keep every candidate review-only.

### Chart-to-table reconciliation

[Replay results](results/m1b-reconcile-1.json) cover seven archived CDC
runs, two additional CDC reports and two BLS releases. Restore the archive
and open `reconcile-1/review.html`. The four new CLI runs used adaptive
extraction with Tesseract on CPU. The archive includes original PDFs, logs,
per-row JSON and reproduction commands. The seven previous runs remain
in `bar-types-1`. No table labels or benchmark targets enter extraction.

| Inputs | Pages | Bar candidates | Linked tables | Agree | Unresolved | Conflicts | All rows agree |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Previous CDC | 67 | 27 | 23 | 120 | 120 | 0 | 12 |
| CDC 515 and 516 | 19 | 5 | 5 | 19 | 23 | 0 | 0 |
| BLS CPI and employment | 82 | 0 | 0 | — | — | — | — |

The matcher requires a unique figure number and matching full caption
under case, whitespace and dash normalization. It reads selectable text
under “Data table for Figure N” on one page and supports single estimates
with standard errors and some matrices with year headers. It selects cells
by labels before comparing units and signed decimal values. A single series
uses the caption for context and preserves any table subgroup. Reused cells,
ambiguous labels and unknown units stay unresolved. Matches include the
printed table line and its bounds in top-left PDF points. Disagreements
never overwrite a chart reading. Synthetic tests exercise wrong signs,
units, categories, repeated labels and changed checkpoint data.

Of the earlier readings, 51 lacked supported table layouts, 30 had
caption differences, 27 lacked confirmed units and 12 had unresolved labels.
The additional CDC reports had ten unresolved labels, seven missing values
and six readings with missing chart context. Neither BLS report yielded
a supported bar candidate. Their charts never reached reconciliation.
These are consistency counts within the same document. They do not measure
independently verified accuracy, missing charts or missing table rows.
