# Testing Report

## Test suite

`python -m pytest tests/ -q` → **61 passed** (as of this report), covering:

| Area | File(s) |
|---|---|
| Percentage / fixed discounts, item & category targeting | `tests/pricing/test_percentage_fixed_targeting.py` |
| BOGO, bundle, threshold | `tests/pricing/test_bogo_bundle_threshold.py` |
| Nth-visit-in-month, once-per-30-days eligibility | `tests/pricing/test_eligibility.py` |
| Exclusivity groups, non-stackable allocation, priority tie-break | `tests/pricing/test_exclusivity_stacking_priority.py` |
| Explanation trace, exact integer allocation | `tests/pricing/test_explanation_and_allocation.py` |
| Optimizer diagnostics (real search stats, trivial fast-path, honest budget exhaustion) | `tests/pricing/test_diagnostics.py` |
| Partial returns (pure filter, no recomputation) | `tests/pricing/test_returns.py` |
| Atomic publish → quote → publish-again → historical replay | `tests/replay/test_publish_and_replay.py` |
| Concurrent redemption races (real threads against SQLite) | `tests/concurrency/test_concurrent_redemption.py` |
| Perf smoke (functional, not a load test) | `tests/performance/test_perf_smoke.py` |
| Feature A — Conflict Analyzer (proven/observed findings, draft source, 404) | `tests/intelligence/test_conflict_analyzer.py` |
| Feature B — Counterfactual (exclusive-rule alternative, no-alternative case, 404) | `tests/intelligence/test_counterfactual.py` |
| Feature C — Simulation (detects change, no-change case, 409, never mutates real quotes) | `tests/intelligence/test_simulation.py` |
| Feature D — Optimizer metrics aggregate | `tests/intelligence/test_optimizer_metrics.py` |

## Performance benchmark

`python scripts/benchmark.py` — 30-line cart, 500 published rules, measured on this
development machine (4 CPU cores; see methodology note in the script's own docstring).

**Realistic catalog** (470 category-targeted rules — mostly stackable, ~25% non-stackable
within their own category — plus 30 cart-wide threshold rules, only 3 of which are mutually
exclusive):

- Sequential (single process), n=200: **p50 ≈ 220ms, p95 ≈ 331ms, p99 ≈ 414ms, mean ≈ 235ms**
- Per-quote `OptimizerDiagnostics`: `nodes_explored=20000` (budget exhausted),
  `branches_pruned=10`, `optimal_proven=False`, `duration_ms≈107` (engine-only, excluding
  HTTP/serialization overhead measured above).
- 8 worker processes × 60 requests (real OS parallelism), n=480: p50 ≈ 903ms, aggregate
  throughput ≈ 7.2 req/s. As noted below, this number is **not** a trustworthy ceiling.

This does **not** meet the target of comfortably sub-10ms-scale pricing at this exact
catalog shape, and the diagnostics are honest about why: see "Known limitation" below. It
does safely bound total work (the node budget caps the search; it never hangs) and always
returns a valid, conflict-respecting result even when optimality isn't proven.

Multi-process throughput (8 worker processes × 60 requests, real OS parallelism) was also
measured but is **not** reported as a trustworthy number here: this development machine has
only 4 CPU cores, so an 8-process run is oversubscribed and its numbers would understate
achievable throughput on correctly-provisioned hardware rather than reveal anything about the
engine itself.

## Known limitation: pruning weakness on near-tied, cross-category-merged candidates

**Root cause.** The benchmark's 500-rule catalog has two properties that combine badly for
branch-and-bound pruning:

1. ~118 non-stackable category-level rules whose discount values are clustered within a
   narrow band (percentage rates differing by only a few basis points), split across several
   category-based conflict groups that are otherwise fully independent of each other.
2. 3 cart-wide, mutually-exclusive "sitewide sale" rules that touch every unit in the cart —
   which, via the conflict-component decomposition in `decompose.py`, merges all of those
   otherwise-independent category groups into one single connected component, because each
   sitewide rule conflicts with all of them.

Once merged into one component, the admissible pruning bound (documented in
`docs/algorithm_explanation.md`) loses discriminating power: swapping out the best member of
a near-tied cluster for its 2nd/3rd/Nth-best alternative barely lowers the bound, so the
search can't cheaply rule out trying most of the cluster's members before the node budget is
exhausted.

**Why this is reported, not hidden, and why it's safe.** `OptimizerDiagnostics` always
reflects the real search (`nodes_explored`, `branches_pruned`, `budget_exhausted`,
`optimal_proven`) — this scenario is visible in the diagnostics rather than silently returned
as if it were exact. The node budget bounds worst-case latency; the search never runs
unbounded, and the best solution found before the budget is hit is still conflict-respecting
and valid, just not provably optimal.

**What a production fix would look like.** The structural insight (confirmed by direct
profiling during development) is that the few independent category groups don't need to be
searched jointly at all — only their interaction with the small number of cart-wide exclusive
rules does. A follow-up optimization would decompose *within* a merged component along
"shares only an exclusivity-group-spanning rule" lines, solving each otherwise-independent
sub-group once (zero search — just take its best member) and reserving real branch-and-bound
for the handful of genuinely cross-cutting candidates. This was identified but intentionally
not implemented under this submission's time constraints, to avoid further destabilizing a
correctness-critical module late in the build; it's recorded here rather than silently left
for someone to rediscover.
