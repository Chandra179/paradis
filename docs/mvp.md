# First release requirements

This is the planned experience for a single reader. See the [vision](vision.md)
for exclusions and the [roadmap](roadmap.md) for delivery status.

## Reader workflow

1. **Upload one digital PDF.** The reference workload is a 500-page book,
   including technical, mathematical and financial nonfiction. Preserve the
   original PDF, reading order, passages, captions, footnotes, financial
   tables, charts, diagrams and equations. Show extraction gaps. A reader
   should be able to check a figure or table cell in its original context.
2. **Discover without a prompt.** Analyze the book on its own first. Show
   progress, coverage and cost. Allow pause and resume within a configurable
   spending limit. Surface early findings and label revisions as analysis
   continues.
3. **Explore progressively.** Start with up to ten distinct findings.
   Prioritize surprising connections with reasonable support. Explain the
   ranking, group duplicates and vary topics and discovery types. Keep
   evidence strength separate from interestingness. Make traceable speculative
   leads available for deeper exploration. Allow fewer results, even zero.
   Distinguish “checked, no finding” from “not analyzed”.
4. **Inspect a discovery.** The first UI is a Cytoscape.js graph explorer.
   Start with one finding and its evidence. Expand neighbors, filter
   relationships and select nodes or edges to see their justification.
   Open the original PDF at the highlighted passage or visual region. Use
   labels and shapes as well as color to distinguish evidence, inference,
   hypotheses, contradictions, external interpretations and gaps.
5. **Investigate together.** Ask follow-up questions, challenge an edge,
   request counterexamples or propose another explanation. Show assumptions,
   supporting and conflicting passages, alternatives, unknowns and what
   would change the assessment. Keep personal annotations separate. Only an
   explicit request turns a note into a question to investigate.
6. **Enrich on demand.** Keep the book-only analysis available. Optional
   enrichment suggests concepts and attempts to verify primary sources.
   Show the exact external passage, how each concept maps to the book,
   where the analogy fails and which requirements lack evidence. Let the
   reader request deeper research into criticisms or competing theories.
7. **Revisit decisions.** Keep rejected hypotheses searchable with their
   evidence, rationale and conditions for reopening. Suggest reconsideration
   when a material change addresses a specific reason for rejection. Show
   what changed and what remains unresolved. Preserve prior assessments,
   including challenges to previously supported findings.

## Discovery types

These nine types guide initial experiments and evaluation. A book may yield
none of a particular type. The vocabulary can grow as readers find new patterns.

| ID | Type | Example question |
| --- | --- | --- |
| D1 | Candidate causal mechanism | How might a bonus policy contribute to inventory losses? |
| D2 | Recurring behavior | Did several executives repeat the same mistake? |
| D3 | Hidden dependency | Which overlooked person connects otherwise separate events? |
| D4 | Contradiction | Do earlier warnings conflict with the author's conclusion? |
| D5 | Quantitative pattern | Do reported recovery intervals appear to shorten? |
| D6 | Feedback loop | Could a response to falling sales reinforce the decline? |
| D7 | Structural analogy | Do inventory and debt accumulate under similar constraints? |
| D8 | Missing evidence | Which claims lack records needed to check them? |
| D9 | Hypothesis | What further observation would distinguish two explanations? |

**Mathematical literacy only.** Preserve notation, variables, definitions,
units and worked examples. Link related concepts and identify patterns in
reported numbers. Independent mathematical derivation, proof checking,
symbolic manipulation and recalculation of financial models are out of scope.
Internal statistical and graph algorithms remain options for analysis.

## Acceptance requirements

The IDs below link the reader workflow to milestone checks. D1–D9 identify
the discovery types covered by DSC-001.

| ID | Observable behavior |
| --- | --- |
| DOC-001 | Reopen the byte-identical PDF and locate each cited span or visual region, including after reprocessing. |
| DOC-002 | Preserve table structure and units, distinguish chart estimates, retain diagrams and link equations to definitions. Flag uncertain extraction. |
| EVD-001 | Inspect the inputs, origin and assumptions of each inference, including multiple premises. Never use a conclusion to justify itself. |
| DSC-001 | Initiate all nine discovery searches without a reader prompt and report completed, failed and skipped work separately. |
| VER-001 | Check citations and their meaning, seek counterexamples and label causal hypotheses as tentative. Withhold untraceable findings. |
| RNK-001 | Explain the ordering of up to ten distinct recommendations. Keep weaker traceable leads accessible without filling a quota. |
| UI-001 | Select a Cytoscape.js edge, inspect its justification, jump to the highlighted PDF region and return to the investigation. |
| INV-001 | Challenge a connection conversationally and compare the response with the original finding. |
| ANN-001 | Save and retrieve private notes without affecting evidence, ranking or reassessment. Investigate only on explicit request. |
| HYP-001 | Preserve reviewed and rejected hypotheses, reasons and revision history. Explain any proposed reopening against the original gap. |
| EXT-001 | Keep enrichment optional. Verify source identity, passage and applicability separately and identify failed matches. |
| NFR-001 | Keep valid references and completed work across restarts, retries, incremental reruns and backup restoration. |
| NFR-002 | Display progress and estimated versus billed cost. Enforce the configured budget before paid calls, including retries. |
| NFR-003 | Keep book content, private notes and credentials out of logs. Use only authorized inputs and configured providers. |

## MVP acceptance checks

Use the [fictional bonus example](vision.md#what-a-useful-discovery-looks-like) as
a repeatable test case. Prepare a PDF with the relevant passages and a
second version that omits the crucial link between bonuses and production
decisions. Analyze each version separately. Keep the expected findings out
of the prompt so the test measures discovery without hints.

| Reader action | Expected result |
| --- | --- |
| Open the first analysis without asking a question | The reader can find the proposed incentive mechanism and see why it was suggested. The link to the eventual write-off remains uncertain. |
| Select the link between targets and factory schedules | The graph opens the passages on pages 17 and 83 and identifies which part of the link is inferred. |
| Ask what else could explain the loss | The response cites the technological change on page 251 and explains what the book leaves unresolved. |
| Analyze the version with the crucial passage removed | Paradis either withholds the finding or exposes the missing premise as a gap. It never cites the omitted passage or borrows evidence from another run. |
| Reject the hypothesis and write a personal note | The rejection and its rationale survive a restart. The note alone leaves the evidence, ranking and review status unchanged. |
| Request an external explanation with only a publication title available | The reference stays unverified. The reader can still inspect the original book-only finding. |
| Reach the spending limit during investigation | Paid work stops. Completed findings remain accessible and unfinished checks remain visible. Resuming reuses completed work. |

Also test a financial table with negative values in parentheses, a chart
without printed values and an equation with subscripts. Check each against
the highlighted PDF region. A reader must be able to distinguish a copied
number from a visual estimate and identify any symbol the parser could
not read confidently.
