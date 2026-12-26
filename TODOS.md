# M1b · Adaptive PDF extraction

M1b stays open until the [extraction benchmark](docs/evaluation.md#extraction-benchmark)
has enough evidence for DOC-001 through DOC-003. Keep native extraction
as the default while evaluating adaptive routing.

## Exit blockers

The [exit audit](docs/roadmap.md#m1b-exit-audit) blocks M1c. Work through
these items in order. Keep native as the default.

- [x] **Audit exit-1 against the original PDFs.** [Recount both runs](docs/evaluation.md#source-check-of-the-exit-audit)
  and preserve the original labels and scores.
- [x] **Build and rerun [Benchmark V2](docs/evaluation.md#benchmark-v2).**
  Preserve V1 and compare the same predictions. Separate numeric token
  matches from grid placement and arithmetic from transcription.
- [x] **Compare [table reconstruction](docs/evaluation.md#financial-table-reconstruction).**
  Test OCR geometry and Paddle table structure on the same ten crops,
  then rerun adaptive extraction without supplied regions.
- [x] **[Validate and retry table OCR](docs/evaluation.md#selective-table-retries).**
  Rerun V2, check both physics decoys and test two new financial reports.
- [x] **DOC-002 · [Recover collapsed native grids](docs/evaluation.md#native-row-recovery).** Detect multiline body
  cells, recover rows from word positions and require correct year, unit
  and row identity. Use the archived Federal Reserve failures for regression.
- [ ] **DOC-002 · Reconstruct year columns on image-only pages.**
  Investigate the 22 missed report associations. Check whether each word
  was recognized, linked to its row and placed under its printed year.
  Validate wrapped labels and use new sources for generalization checks.
- [ ] **DOC-002 · Verify V2 independently.** Check the revised order,
  tiny markers, caption identity, signed cells and axis labels against
  new examples including nearby decoys. Check unseen tables from another
  publisher, including financial statements with scale factors, negative
  values, merged headings and empty cells. Count spurious grids on pages
  with charts, equations and prose. Keep physics pages 123 and 151
  as regression cases. Keep all candidates under review.
- [ ] **DOC-001 and DOC-002 · Prepare independent evidence.** Obtain fresh,
  prediction-free human annotations for all seven categories under the
  [frozen rules](docs/evaluation.md#next-m1b-evaluation). Verify citation
  regions after reprocessing, signed values, header paths, units, chart
  points and definition links. Record full-page omissions.
- [ ] **DOC-003 · Complete the offline CPU comparison.** Run all seven
  configurations against identical pinned inputs. Record diagnostics,
  resources and recovery for any qualifying path. Keep GPU results separate.
- [ ] **Reassess M1b.** Update the audit after the fixes and independent
  review. Advance only when the evidence supports every requirement.

## Experiment history and backlog

The entries below preserve individual trials. Defer additional publishers,
specialist variants, GPU tuning, parallelism and new chart formats unless
a measured exit failure requires them. Keep the full-book trial in M2.

- [x] **Recover the frozen runs.** [Restore the archive](README.md#restore-m1b-benchmarks)
  and reproduce the three m1b-1 aggregates. Flag the five reused Accounting pages.
- [ ] **Recover missing development evidence.** Check the original dev-3 labels
  against the pinned hash and archive the remaining runs if recovered. Save
  new shareable inputs, raw predictions, scores and review ZIPs with each trial.
- [x] **Prepare the region reference set.** Pin the 50 evaluation pages,
  seven categories, visual targets and [scoring policy](docs/evaluation.md#reference-set-m1b-1).
- [x] **Automate region scoring.** [Score verified runs](docs/evaluation.md#score-an-extraction)
  with separate recognition, review and accepted coverage counts.
- [x] **Prepare 50 candidate pages.** Build and verify the [review packet](docs/evaluation.md#replacement-review-packet).
- [x] **Rebuild the development benchmark.** Verify [50 development pages](docs/results/m1b-dev-3.json)
  and [rescore both CPU baselines](docs/evaluation.md#fresh-openstax-development-benchmark)
  from the private M1b-dev-3.zip archive. Keep frozen m1b-1 results separate.
- [x] **Evaluate the ten reserve pages.** [Check three CPU runs](docs/evaluation.md#ten-page-reserve-pilot)
  against visual AI drafts. Exclude these pages from future held-out sets.
- [ ] **Obtain independent review.** Check the draft labels, especially the
  PDFium-derived text, chart series and signs. Collect separate human labels
  using the prediction-free packet. Select fresh evaluation pages. Exclude all development
  pages and record the reviewed labels and provenance.
- [ ] **Complete the page review.** Check remaining text, reading order and
  unlabeled regions against the PDF. Record independent human corrections
  separately. Keep automatic drafts and the 16 supplemental tables outside
  the frozen m1b-1 score.
- [x] **Run adaptive PaddleOCR** on all 50 original m1b-1 pages and [publish the results](docs/results/m1b-paddle.json).
- [x] **Run a CPU development comparison.** Record the [four-page results](docs/results/openstax-four.json)
  for native, mobile OCR, hybrid, both adaptive OCR providers, selective
  formula verification and standalone PP-StructureV3.
- [x] **Check embedded routing.** Verify the [raster grid](docs/evaluation.md#embedded-image-development-check)
  and confirm adaptive Paddle calls PP-StructureV3 on the OpenStax tables.
- [x] **Consolidate repeated table output.** Retain [review alternatives](docs/evaluation.md#adaptive-table-alternatives)
  and warn on conflicting cells.
- [x] **Reduce unnecessary table inference.** [Skip complete native word grids](docs/evaluation.md#native-grid-routing-trial)
  while preserving review. The [paired trial](docs/results/m1b-dev-3-tables.json) reduced calls
  from eight to six with identical blocks. Test incomplete grids, raster content, merged
  headings, vector marks and signs.
- [x] **Recover outlined numbers.** One adaptive Tesseract batch recovered
  [14/14 missing values](docs/results/m1b-dev-3-recovery.json) on Calculus p. 645.
- [x] **Guard against invisible text.** Require glyph contrast before skipping
  structure inference. Test invisible words, decimal points and signs.
- [ ] **Verify table safety.** Check plausible but incorrect native words,
  overprinted text and low contrast on independent pages.
- [x] **Test real columns.** [Five physics pages](docs/results/openstax-columns.json)
  are development examples. The new sample uses five different pages.
- [x] **Recover missing reading-order pairs.** Locate all 140 pairs and
  [audit section headings](docs/evaluation.md#outlined-numbers-and-column-order).
- [x] **Resolve 12 disputed pairs.** [Record corrected section order](docs/results/m1b-dev-3-order-v1.json)
  on Physics pp. 658, 659 and 662 using visual boundaries and PDF stream order.
- [ ] **Independently review section order.** Confirm the corrections and check
  additional pages with spanning tables, captions and footnotes.
- [x] **Audit formula misses.** [Separate crop overlap and notation](docs/evaluation.md#formula-crop-audit)
  on all ten development equations. Preserve the strict scorer.
- [x] **Compare FormulaNet S and L.** [Measure prediction time and mismatches](docs/results/m1b-dev-3-formulas.json)
  and replay selective verification on the same draft crops.
- [x] **Replay selective verification.** [Compare 41 formula regions](docs/evaluation.md#selective-formula-replay)
  and retain the original scores. Nine skipped checks returned identical text.
- [x] **Compare crops with full source expressions.** [Audit 41 regions and eight fresh examples](docs/evaluation.md#formula-source-audit)
  with AI drafts and test eight manual crop expansions.
- [x] **Compare PaddleOCR configurations.** [Separate layout and recognition](docs/evaluation.md#paddleocr-model-and-parameter-matrix)
  on the same inputs. Compare thresholds, NMS, horizontal padding, DPI,
  three FormulaNet sizes and two text recognizers.
- [x] **Pilot content routing.** [Compare two CPU routes](docs/evaluation.md#content-routing-pilot)
  on Accounting 550 and Physics 781 and 784. Exclude them from future holdouts.
- [x] **Replay math formatting differences.** [Check the routing pilot](docs/evaluation.md#cdc-charts-and-math-formatting)
  and flag a missing fraction backslash for verification.
- [ ] **Validate math differences.** Independently review the
  10 pilot targets. Test grouping variants against negative controls for
  missing signs, changed variables and units. Measure malformed fraction
  recovery on fresh pages with the verifier enabled.
- [ ] **Validate financial routing on new pages.** Compare native text with
  PP-OCRv5 on amounts, negatives, percentages, decimal separators and currencies.
  Include scans without a usable text layer. Keep both readings on disagreement.
- [ ] **Test automatic crop expansion.** Detect missing units and operators using
  nearby source text or ink. Measure extra prose and incorrect joins on new pages.
  Preserve native currency expressions and flag conflicting readings.
- [ ] **Audit selective verification independently.** Check the reserve pilot against
  blind human readings of all 41 crops, including currency signs. Count truncation and subscript
  errors missed by verification, changes in correctness and CPU time.
- [ ] **Compare formula models.** Test more lightweight models and a small
  model with selective large-model verification. Count wrong expressions that
  bypass verification, including the known error on `cf(x)` and empty
  parentheses in a subscript.
- [x] **Locate inline math.** [Probe outlined gaps](docs/results/m1b-dev-3-inline.json)
  in partially populated cells. Preserve native text and link review candidates.
- [x] **Improve inline crops.** [Repeat 17 source gaps](docs/results/m1b-dev-3-inline-scaled.json)
  with padded inputs and retry malformed predictions at original size.
- [x] **Check inline case and logarithms.** [Compare 17 visual drafts](docs/evaluation.md#series-identification-and-source-checks)
  with raw and outline-checked predictions, with and without layout detection.
- [x] **Separate formula scoring discrepancies.** Measure original overlap,
  ink overlap and notation matches on automatic ten-page layout output.
- [x] **Prefer complete inline crops.** [Compare 17 gaps with layout enabled](docs/results/m1b-dev-3-selected.json)
  and keep the layout fallback when outline recognition yields no output.
- [ ] **Verify inline math.** Independently label missed and incorrect symbols,
  especially limits, subscripts and accents. Check punctuation and conflicting regions on new pages.
- [x] **Test assisted chart tracing.** [Measure 20 estimates and 108 tick positions](docs/evaluation.md#assisted-chart-tracing)
  using supplied x coordinates and manually chosen strokes.
- [x] **Automate line chart tracing.** [Extract seven series](docs/evaluation.md#automatic-traces-and-source-links)
  on five embedded charts with axis labels, units and numeric ticks.
- [x] **Recover source links.** Link all five footnotes and all five caption
  starts in the [50-page CPU rerun](docs/results/m1b-dev-3-linked.json).
- [x] **Check partial caption drafts.** [Rescore complete first lines](docs/results/m1b-dev-3-source.json)
  with PDFium bounds while preserving the original draft scores.
- [ ] **Review captions independently.** Validate multiline associations.
  Check multiple figures, rotated pages and ambiguous markers.
- [x] **Identify plotted series.** Match four time labels to solid and dashed
  strokes. Test separate legend keys and ambiguous leaders synthetically.
- [x] **Recover calculus annotations.** [Check all nine chart annotations](docs/evaluation.md#inline-crop-selection-and-corrected-section-order)
  including the function, fraction, area and axis symbol.
- [x] **Benchmark digital bar charts.** [Check eight CDC charts](docs/evaluation.md#cdc-charts-and-math-formatting)
  against published data. Exclude reports 507 and 508 from future holdouts.
- [x] **Pilot automatic bar associations.** [Replay 23 bar charts](docs/evaluation.md#automatic-vector-bars)
  across six reports. Preserve marker candidates and raw readings. Exclude
  CDC briefs 510–513 from future holdouts.
- [x] **Replay missed formats.** [Compare both passes](docs/evaluation.md#bar-formats-and-axes)
  and exclude brief 514 from future holdouts.
- [x] **Compare charts with published tables.** [Replay 11 PDFs](docs/evaluation.md#chart-to-table-reconciliation)
  with separate results for unmatched labels and unsupported layouts.
  Exclude CDC 515–516 and the two BLS reports from future holdouts.
- [ ] **Resolve table headers.** Test multirow units and crude versus adjusted
  estimates with explicit subgroup labels. Investigate missing BLS bar candidates.
- [ ] **Verify bar context.** Attach subgroup headings to Yes/No categories.
  Verify caption meaning against published tables. Check single-series and category-colored
  charts, long legend keys and dual axes on new publishers. Validate
  marker-to-note links and audit page inventory omissions.
- [ ] **Validate automatic chart associations.** Test series order, units and
  superscript footnotes on unseen reports. Add scatter, pie and histogram examples.
- [ ] **Expand chart coverage.**
  Test separate legends on real pages, crossings,
  missing ticks, nonlinear scales and uncolored lines on independent pages.
- [ ] **Check tables and charts.** Compare ruled and borderless tables, units,
  signs, series labels and values against the rendered PDF. Separate printed
  values from estimates. Keep unverified chart results under review.
- [ ] **Compare routing and performance.** Repeat all CPU modes on the
  same labeled pages. Measure missed regions separately from recognition errors.
  Compare batching and bounded parallel workers on an idle machine. Repeat
  on NVIDIA hardware when available and report any untested paths.
- [x] **Record the decision.** Run `make check`, add results and unresolved
  failures to the [roadmap](docs/roadmap.md), and assess each exit criterion
  before starting M1c.
