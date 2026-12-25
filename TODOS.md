# M1b · Adaptive PDF extraction

M1b stays open until the [extraction benchmark](docs/evaluation.md#extraction-benchmark)
has enough evidence for DOC-001 through DOC-003. Keep native extraction
as the default while evaluating adaptive routing.

- [x] **Prepare the region reference set.** Pin the 50 evaluation pages,
  seven categories, visual targets and [scoring policy](docs/evaluation.md#reference-set-m1b-1).
- [x] **Automate region scoring.** [Score verified runs](docs/evaluation.md#score-an-extraction)
  with separate recognition, review and accepted coverage counts.
- [ ] **Complete the page review.** Check remaining text, reading order and
  unlabeled regions against the PDF. Record independent human corrections
  separately. Keep automatic drafts and the 16 supplemental tables outside
  the frozen m1b-1 score.
- [x] **Run adaptive PaddleOCR** on all 50 pages and [publish the results](docs/results/m1b-paddle.json).
- [ ] **Audit formula misses.** Check box padding and equivalent LaTeX
  encodings on development examples. Keep the m1b-1 scoring rules frozen.
- [ ] **Compare formula models.** Test more lightweight models and a small
  model with selective large-model verification. Count wrong expressions that
  bypass verification, including the known error on `cf(x)`.
- [ ] **Recover inline math.** Extract missing symbols from partially populated
  cells. Preserve native text and link each candidate to its source region.
- [ ] **Check tables and charts.** Test layout detection on embedded table
  images using development pages before the next comparison. Compare ruled and borderless tables, units,
  signs, series labels and values against the rendered PDF. Separate printed
  values from estimates. Keep unverified chart results under review.
- [ ] **Compare routing and performance.** Run all supported CPU modes on the
  same inputs. Measure missed regions separately from recognition errors.
  Compare batching and bounded parallel workers on an idle machine. Repeat
  on NVIDIA hardware when available and report any untested paths.
- [ ] **Record the decision.** Run `make check`, add results and unresolved
  failures to the [roadmap](docs/roadmap.md), and assess each exit criterion
  before starting M1c.
