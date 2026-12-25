# Why Paradis exists

A reader reaches page 479 and suddenly understands why a detail on page 17
mattered. Much of the time, that connection goes unnoticed. Paradis should
surface connections the reader would never have thought to ask about and
make them easy to check.

The first audience is an individual reading factual nonfiction. A discovery
can be new to that reader even if the idea is familiar to a specialist.
We make no claim to scientific novelty.

## First prototype

Start by checking what survives extraction. A reader should be able to
compare a reported loss, an equation or a chart with its original PDF region
before trusting a discovery built on it. After model setup, extraction runs
offline on a CPU. Optional GPU acceleration must preserve that same ability
to inspect the evidence.

Can Paradis surprise a reader with a finding they can check in one digital
PDF? Start with recurring patterns (D2), contradictions (D4) and quantitative
patterns (D5). Show the relevant passages together, explain the comparison
and identify uncertainty. Compare the results with a general-purpose model
on the same book and budget before expanding to the other six types.

## What a useful discovery looks like

Imagine a business history describes bonuses tied to production on page 17,
manufacturing driven by quarterly targets on page 83, inventory piling up on
page 214 and obsolete stock at liquidation on page 479.

Suppose pages 83 and 214 each document a different factory accelerating
production just before quarter-end despite rising inventory. The prototype
can show the repeated behavior, the two sites and dates, and any exceptions.
If both passages retell one incident, there is only one example.

Later, with causal mechanisms and hypothesis generation, Paradis might ask **Did the bonus policy encourage overproduction?** The
reader can inspect each passage, see where the argument assumes the unsold
stock came from those factories, and compare a competing explanation on
page 251 about a technological change. A record linking production batches to
the write-off would help distinguish the two. Until then the mechanism remains
plausible and unverified. This example is fictional.

## Principles

- **Discover, then collaborate.** The system initiates the search. The
  reader can challenge a link, propose another explanation or set it aside.
  Preserve the path from evidence to interpretation as understanding changes.
- **Prefer surprise with support.** A surprising analogy backed by specific
  passages deserves attention. A weaker lead is still worth exploring if the
  reader can inspect each assumption. Give the two different labels.
- **Make disagreement useful.** Seek contradictions, missing premises and
  competing explanations. An honest empty result can save a reader time.
- **Keep the book understandable on its own.** External theories can offer
  another interpretation. Always retain the internal account and its limits.

## Scope boundaries

- One reader and one book per investigation. Cross-book and cross-disciplinary
  discovery, fiction, multi-user collaboration and additional input formats
  are outside the first release.
- Commercialization is a separate pursuit. Lending workflows, automated
  decisions and rule execution do not belong in this product scope.
- Defer manual graph construction, an infinite canvas and 3D views. Keep
  external research bounded by the reader's request and budget.
- Defer custom model training, distributed infrastructure and dedicated graph
  or vector databases until a measured need warrants revisiting them.

The [MVP](mvp.md) defines observable behavior. The [evaluation plan](evaluation.md)
asks whether this process delivers more useful, checkable discoveries than
giving the same book to a general-purpose model.
