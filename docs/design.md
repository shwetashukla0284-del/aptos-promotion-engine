# Design — P3 Promotion and Pricing Engine

## Scope

A backend pricing engine implementing all 22 required capabilities (percentage/fixed
discounts, item/category targeting, Buy X Get Y, bundle pricing, order-level threshold
discounts, Nth-visit-in-a-month and once-per-30-days eligibility, priorities, exclusivity
groups, non-stackable unit allocation, deterministic best-price optimization via Branch &
Bound, deterministic tie-breaking, explanation traces, immutable rule versions, atomic
publishing, historical replay, exact integer allocation, correct partial returns, and
concurrency-safe redemption across replicas) at 30-line-cart / 500-rule / 200rps scale —
plus a "Promotion Intelligence Layer" of five analytics features layered on top, read-only
and side-effect-free with respect to the core quoting/redemption path.

## Core design decisions

**Money.** Every amount is an integer in minor units (paise/cents). `app/domain/money.py`
forbids float arithmetic entirely: `apply_percentage_bps` uses basis-point integer math
with floor division, and `largest_remainder_allocate` splits a total exactly across N units
by giving each unit `total // n` and distributing the remainder minor units to the earliest
unit indices — deterministic, and the sum of parts is always exactly the total (no rounding
drift).

**Rule immutability & versioning.** Rules are authored as DRAFT rows. Publishing
(`app/pricing/rule_repository.publish_draft_rules`) is atomic: it stamps a new
`RuleSetVersion`, flips the targeted drafts to PUBLISHED, and links both the new rows and
every untouched previously-published rule into a many-to-many `rule_set_version_members`
table. No published row is ever mutated or deleted — "removing" a rule from a version simply
means it isn't a member of the new version, so every past version (and every `Quote` that
references one) stays exactly reproducible forever.

**Optimizer.** Branch & Bound over candidate rule *applications* (a rule crossed with the
specific cart units it would touch), not over raw rules — see `docs/algorithm_explanation.md`
for the full algorithm, pruning bound, and tie-break rule.

**Allocation.** Exact integer-minor-unit split across affected units via the largest-remainder
method — see `app/domain/money.py`.

**Partial returns.** `app/pricing/returns.compute_return` is a pure filter over the original,
immutable allocation result — it never recomputes pricing for the remaining units, so a
return can never produce a price the original optimizer wouldn't have produced.

**Eligibility & concurrency.** `CustomerRedemption(customer_id, rule_code)` holds `use_count`
and `last_redeemed_at`; both "Nth visit in a month" and "once per customer per 30 days" are
enforced via atomic `UPDATE ... WHERE <condition>` compare-and-swap statements (see
`app/pricing/eligibility.py`), never a distributed lock — correct across multiple replicas
hitting the same database concurrently. Customer creation uses a dialect-aware idempotent
`INSERT ... ON CONFLICT DO NOTHING` to avoid a TOCTOU crash when two requests create the same
new customer simultaneously.

**Quote vs. preview.** `POST /quotes/preview` computes a price with zero persistence beyond
an idempotent customer upsert — used by the Promotion Impact Simulator so it can never create
a real redemption. `POST /quotes` additionally persists the immutable `Quote` row, an
`OptimizerDiagnostics` row, and redemption reservations, atomically, with a bounded retry on
a detected concurrent-redemption race.

**Hot-path performance.** The published rule set is compiled once per version and cached
in-process (`app/pricing/engine.get_compiled_rule_set`), invalidated on every publish, so
quoting never re-parses rule JSON per request. See `docs/testing_report.md` for measured
numbers and a known performance limitation under one specific adversarial rule-catalog shape.

## Promotion Intelligence Layer

Five read-only analytics features, documented in `docs/architecture.md`:

- **A — Conflict Analyzer** (`app/intelligence/conflict_analyzer.py`): static + sampled
  analysis of a rule set for overlapping targets, shared exclusivity groups, redundant rules,
  and (via a small disclosed sample-cart corpus) dominance/unreachability — findings are
  explicitly labeled PROVEN / OBSERVED / POTENTIAL by evidentiary strength.
- **B — Counterfactual Explanation** (`app/intelligence/counterfactual.py`): the best
  distinct alternative combination to a quote's actual selection, computed from the
  optimizer's own winner via a cheap best-single-swap-neighbor search (not a second
  unbounded search).
- **C — Promotion Impact Simulator** (`app/intelligence/simulation.py`): replays real
  historical carts through a hypothetical draft rule set and compares against the actual
  stored outcome — paginated, read-only, never touches real quotes or redemptions.
- **D — Optimizer Diagnostics** (`app/intelligence/optimizer_metrics.py`): fleet-wide
  aggregates (average/95th-percentile search duration, pruning effectiveness, proven-optimal
  rate) over the per-quote `OptimizerDiagnostics` rows already written on the core path.
- **E — Dashboard** (`app/static/dashboard.html`): a single static page that calls the above
  APIs directly and renders their real JSON responses — no fabricated numbers, explicit
  empty/error states when data isn't available.
