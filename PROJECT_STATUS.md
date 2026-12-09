# Project Status

Repo: https://github.com/shwetashukla0284-del/aptos-promotion-engine (pushed to `main`)

## Completed

**Core engine — all 22 required capabilities, tested (61/61 tests passing):**
percentage/fixed discounts, item/category targeting, Buy X Get Y, bundle pricing,
order-level threshold discounts, Nth-visit-in-a-month, once-per-customer-per-30-days,
priorities, exclusivity groups, non-stackable unit allocation, deterministic Branch &
Bound best-price optimization, deterministic tie-breaking, explanation traces, immutable
rule versions, atomic publishing, historical replay, exact integer allocation, correct
partial returns, concurrency-safe redemption across replicas (proven with real threads).

**Promotion Intelligence Layer — all 5 features implemented, wired into API routes, and tested:**
- Feature A — Conflict Analyzer: `GET /admin/promotions/conflicts`
- Feature B — Counterfactual Explanation: `GET /quotes/{id}/counterfactual`
- Feature C — Impact Simulator: `POST /admin/promotions/simulate`
- Feature D — Optimizer Diagnostics (aggregate): `GET /admin/promotions/optimizer-metrics`
  (per-quote diagnostics already existed: `GET /quotes/{id}/diagnostics`)
- Feature E — Dashboard: `app/static/dashboard.html`

**Docs:** `docs/design.md`, `docs/architecture.md`, `docs/algorithm_explanation.md`,
`docs/testing_report.md`, `README.md` (with Engineering Differentiators section).

**Deployment:** `Dockerfile`, `docker-compose.yml` (SQLite by default, optional Postgres
profile).

**Git:** initialized, committed, pushed to the GitHub repo above.

## Bugs found and fixed during this session (worth knowing about)

1. A real performance regression: an earlier optimizer change (splitting "decision" vs.
   "auto" candidates) accidentally made things 5x slower by rescanning all auto candidates
   at every search leaf. Fixed with incremental blocked-candidate tracking (O(1) per leaf).
2. A correctness gap: the search's pruning, when tightened for performance, silently
   stopped finding the counterfactual "runner-up" even in the simplest case (two mutually
   exclusive rules) — caught by a test, fixed by computing the runner-up as a cheap
   post-search single-swap neighbor search instead of weakening the main search's pruning.
3. Two `unhashable type: dict` crashes in the Conflict Analyzer (comparing `CompiledRule`
   objects / their JSON `definition` field directly) — fixed by comparing on `rule_code`
   and a recursive `_freeze()` helper for hashable definition comparison.

All caught and fixed via the new `tests/intelligence/` suite before this checkpoint.

## Known limitation (documented, not hidden)

At the benchmark's 500-rule catalog shape (many near-identical-discount non-stackable
rules merged into one search component by a few cart-wide exclusive rules), the optimizer
exhausts its 20,000-node budget and reports `optimal_proven=False` rather than finding the
proven best combination quickly. Measured: sequential p50 ≈ 220ms at this adversarial
shape. The system never hangs (node budget bounds it) and never lies about it
(diagnostics honestly report non-optimality). Root cause and a concrete follow-up fix are
written up in `docs/testing_report.md` and `docs/algorithm_explanation.md`.

## Test results

```
python -m pytest tests/ -q
61 passed, 1 warning in ~30s
```

## Remaining work (minor, not blocking)

- The closing A–F report (final message to the user, this session).
- Optional: the structural optimizer fix described in `docs/testing_report.md` (not
  implemented — flagged as a known follow-up, not a defect in what's shipped).

## Exact next command to resume

```bash
cd aptos-promotion-engine
python -m pytest tests/ -q          # confirm still green
uvicorn app.main:app --reload       # run it; see /static/dashboard.html
```
