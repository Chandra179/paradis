# M1b · External document engines

## Exit blockers

- [x] [Research the five engines](docs/document-engines.md), isolate adapters and attempt CPU runs.
- [x] Retire the embedded worker and custom extraction algorithms.
- [x] Run the review-only text profile on the digital reference set and financial scans.
- [x] Provision and [compare the five full engines](docs/document-engines.md#shared-accuracy-fixture) on the shared fixture.
- [x] [Compare equation detection and LaTeX recognition](docs/unimer.md) on a UniMER-Test sample.
- [ ] Verify model licenses and pin
  offline caches. Record model hashes, CPU resources and actual capabilities.
- [ ] Run the same subsets and financial scans for each. Report unsupported
  features, omissions, incorrect values and spurious output.
- [ ] Review independent pages without predictions and apply the
  [evaluation rules](docs/evaluation.md#next-m1b-evaluation).
- [ ] Publish comparable scores and nominate an eligible default.

## M1c · Selection

- [ ] Validate citations after reprocessing, table years, units and signs,
  bar and line chart values, time series, equations and links on held-out data.
- [ ] Verify offline recovery, interruption and unavailable-device diagnostics.
- [ ] Select a qualifying production engine. Record any unmet requirements.

## M1d and M2

- [ ] Verify evidence integrity before production integration.
- [ ] Run the selected engine on a complete 500-page book and measure quality,
  resource use, recovery and traceability.

See the [roadmap](docs/roadmap.md) for storage, retrieval and discovery.
