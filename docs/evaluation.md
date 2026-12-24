# Evaluation and milestone gates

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
starter build, tests, lint, dependency policy and container build. It cannot
yet enforce the product benchmarks or reader judgments below.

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
cargo fmt --all --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --workspace --locked
make web-lint web-typecheck web-build
```

Use `make verify` for dependency changes. Test migrations with an isolated
database. Never run destructive recovery tests on a reader's library.

## Measurements by stage

| Stage | Test design and report |
| --- | --- |
| M1 | Build an in-memory claim with two premises. Resolve both to the correct document version and page. Change one premise and verify the old claim still resolves. Count invalid references correctly rejected. |
| M2 | Start with a proposed 50 annotated pages across prose, multi-column layouts, financial tables, charts, equations and diagrams. Measure character error rate, reading order, exact signed cell values with headers, table structure, chart error by series, formula fidelity, region overlap, pages per second and peak memory. Report failures by content type. |
| M3 | Use identical graph fixtures from 1,000 nodes and 5,000 edges to 100,000 nodes and 1 million edges. Compare known paths, cycles and evidence ancestry. Record load time, memory and p95 lookup latency. Verify offline extension loading, index refresh, crash recovery and backup integrity. |
| M4 | Record input, output, cached and billable reasoning tokens, calls, retries and price units. Reconcile estimated and actual charges, including external tools. Simulate exhausting the cap before retry. |
| M5–M6 | Use the [paired scenarios](mvp.md#mvp-acceptance-checks). Include an unrelated passage sharing keywords. Record valid citation count, passage support, unsupported links, counterevidence found out of known examples, duplicates, ranking stability and abstentions by type. |
| M7 | Exercise 25, 100, 500 and 1,000 visible nodes with labels. Record node and edge counts, initial layout time, p95 selection latency, pan and zoom frame rate, and memory on the named browser and hardware. |
| M8–M9 | Compare saved assessments before and after annotations, repeated evidence and a genuine correction. Include a fabricated citation, a real but irrelevant theory and a metadata-only source. Count false acceptances, false rejections and inappropriate reopenings. |
| M10 | Run the full workflow on held-out books one at a time. Record time to first useful finding, useful findings per book, cost per useful finding and blinded preferences. Report zero useful findings explicitly when the ratio is undefined. |

Use licensed or synthetic fixtures. Keep private PDFs, credentials and raw
provider responses out of reports. Separate tuning and held-out books. For
performance comparisons, hold hardware and data fixed, distinguish cold and
warm caches and report repeats and variability.

## Reader review

Agree on sample size, acceptable error rates, spending limits and the minimum
improvement worth pursuing before M10. These values are still open. For each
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

Run this from the repository root with Python 3. It checks local Markdown
links and headings, discovery IDs and coverage of requirements in the roadmap.
Review the prose for contradictions separately.

```bash
python3 - <<'PY'
import re
from pathlib import Path

docs = {name: Path("docs", name + ".md").read_text()
        for name in ("vision", "mvp", "architecture", "roadmap", "evaluation")}
for path in [Path("README.md"), *(Path("docs", n + ".md") for n in docs)]:
    text = path.read_text()
    assert all(line == line.rstrip() for line in text.splitlines()), path
    for ref in re.findall(r"\]\(([^)]+)\)", text):
        if "://" in ref:
            continue
        name, _, fragment = ref.partition("#")
        target = path.parent / name if name else path
        assert target.is_file(), (path, ref)
        if fragment:
            headings = re.findall(r"^#+ (.+)$", target.read_text(), re.M)
            assert fragment in {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-")
                                for h in headings}, (path, ref)
ids = re.findall(r"^\| ([A-Z]+-\d{3}) ", docs["mvp"], re.M)
assert ids and len(ids) == len(set(ids))
assert set(ids) == set(re.findall(r"\b[A-Z]+-\d{3}\b", docs["roadmap"]))
assert re.findall(r"^\| D(\d+) ", docs["mvp"], re.M) == list("123456789")
print("Checked six documents,", len(ids), "requirements and nine discovery types")
PY
git diff --check
```
