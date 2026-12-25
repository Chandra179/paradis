# M1b · Adaptive PDF extraction

M1b stays open until the [extraction benchmark](docs/evaluation.md#extraction-benchmark)
has enough evidence for DOC-001 through DOC-003. Keep native extraction
as the default while evaluating adaptive routing.

- [x] **Prepare the region reference set.** Pin the 50 evaluation pages,
  seven categories, visual targets and [scoring policy](docs/evaluation.md#reference-set-m1b-1).
- [x] **Automate region scoring.** [Score verified runs](docs/evaluation.md#score-an-extraction)
  with separate recognition, review and accepted coverage counts.
- [x] **Prepare 50 candidate pages.** Build and verify the [private review packet](docs/evaluation.md#replacement-review-packet).
- [ ] **Restore a repeatable benchmark.** The private m1b-1 annotations are
  unavailable in this workspace. Prepare a separately versioned reference
  with independently reviewed labels, page hashes, held-out pages and
  documented private storage. Keep the original results unchanged. Exclude
  all development examples from the held-out split.
- [ ] **Complete the page review.** Check remaining text, reading order and
  unlabeled regions against the PDF. Record independent human corrections
  separately. Keep automatic drafts and the 16 supplemental tables outside
  the frozen m1b-1 score.
- [x] **Run adaptive PaddleOCR** on all 50 pages and [publish the results](docs/results/m1b-paddle.json).
- [x] **Run a CPU development comparison.** Record the [four-page results](docs/results/openstax-four.json)
  for native, mobile OCR, hybrid, both adaptive OCR providers, selective
  formula verification and standalone PP-StructureV3.
- [x] **Check embedded routing.** Verify the [raster grid](docs/evaluation.md#embedded-image-development-check)
  and confirm adaptive Paddle calls PP-StructureV3 on the OpenStax tables.
- [x] **Consolidate repeated table output.** Retain [review alternatives](docs/evaluation.md#adaptive-table-alternatives)
  and warn on conflicting cells.
- [ ] **Reduce unnecessary inference.** Test incomplete native grids,
  raster tables, merged headings and signs before skipping a specialist.
- [x] **Test real columns.** [Five physics pages](docs/results/openstax-columns.json)
  now count as development examples. Replace them before held-out testing.
- [ ] **Verify reading order.** Measure missing anchors and pair accuracy
  on real columns with spanning headings, tables, captions and footnotes.
- [ ] **Audit formula misses.** Check box padding and equivalent LaTeX
  encodings on development examples. Keep the m1b-1 scoring rules frozen.
- [ ] **Compare formula models.** Test more lightweight models and a small
  model with selective large-model verification. Count wrong expressions that
  bypass verification, including the known error on `cf(x)` and empty
  parentheses in a subscript.
- [ ] **Recover inline math.** Extract missing symbols from partially populated
  cells. Preserve native text and link each candidate to its source region.
- [ ] **Check tables and charts.** Compare ruled and borderless tables, units,
  signs, series labels and values against the rendered PDF. Separate printed
  values from estimates. Keep unverified chart results under review.
- [ ] **Compare routing and performance.** Repeat all CPU modes on the
  same labeled pages. Measure missed regions separately from recognition errors.
  Compare batching and bounded parallel workers on an idle machine. Repeat
  on NVIDIA hardware when available and report any untested paths.
- [ ] **Record the decision.** Run `make check`, add results and unresolved
  failures to the [roadmap](docs/roadmap.md), and assess each exit criterion
  before starting M1c.
