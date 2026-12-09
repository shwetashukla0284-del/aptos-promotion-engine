# P3 — Promotion and Pricing Engine with Best-Price Stacking

A backend pricing engine (FastAPI + SQLAlchemy 2.0 + Pydantic v2, SQLite by default,
Postgres-compatible) implementing deterministic best-price promotion stacking, plus a
read-only "Promotion Intelligence Layer" of analytics features. Built for the Aptos India
Internship Assessment 2027 (P3).

## Quick start

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
# API docs:        http://localhost:8000/docs
# Intelligence UI:  http://localhost:8000/static/dashboard.html
```

```bash
python -m pytest tests/ -q          # full test suite
python scripts/benchmark.py         # latency/throughput at 30-line/500-rule scale
```

### Docker

```bash
docker compose up --build
# optional Postgres service (schema is dialect-agnostic):
docker compose --profile postgres up --build
```

## What's here

- `app/pricing/` — the core engine: rule evaluators, eligibility, the Branch & Bound
  optimizer, exact integer allocation, explanation traces, atomic publishing, partial
  returns. See `docs/design.md` and `docs/algorithm_explanation.md`.
- `app/intelligence/` — Features A-D of the Intelligence Layer (Conflict Analyzer,
  Counterfactual Explanation, Impact Simulator, Optimizer Diagnostics aggregate) — all
  read-only, none of them can create a quote or a redemption.
- `app/static/dashboard.html` — Feature E, a single page over the real JSON APIs.
- `app/api/routes/` — `quotes`, `returns`, `admin_rules`, `diagnostics`, `intelligence`.
- `tests/` — one module per requirement area; `tests/intelligence/` for the Intelligence
  Layer.
- `docs/` — design, architecture, the optimizer's algorithm explanation, and a testing
  report with real measured numbers (including an honestly-documented performance
  limitation, not hidden).

## Engineering differentiators

- **Candidates, not rules, are the optimization unit.** Every rule is evaluated against the
  actual cart once, producing a `RuleApplication` (the specific units it would touch and the
  exact discount), so the optimizer's search space is tied to what's eligible for *this*
  cart rather than the size of the rule catalog.
- **Conflict-component decomposition before searching.** Candidates that can never conflict
  with each other (no shared unit, no shared exclusivity group) are solved as independent
  sub-problems, and candidates with no real choice to make (stackable, unconstrained) are
  resolved in O(1) per search leaf rather than branched on at all — see
  `app/pricing/optimizer/decompose.py` and the decision/auto split in `branch_and_bound.py`.
- **Honest optimizer diagnostics, always.** Every quote records whether the search actually
  proved optimality or exhausted its node budget — `optimal_proven` and `budget_exhausted`
  are never silently papered over, on the core quoting path or in the Intelligence Layer's
  aggregate view (Feature D).
- **A counterfactual without a second unbounded search.** Feature B's "what else could have
  applied" is computed as the best single-swap neighbor of the actual winner — cheap
  (`O(contested groups)`), exact within that neighborhood, and documented as exactly that
  rather than overclaimed as an exhaustive second-best search.
- **Evidence-graded conflict findings.** Feature A labels every finding PROVEN (true from
  rule definitions for any cart), OBSERVED (demonstrated on a small, disclosed sample-cart
  corpus), or POTENTIAL (plausible but untested) — a static analyzer that is honest about
  what it can and can't actually prove.
- **Replay is pinned, not re-derived.** Historical replay reconstructs a quote from its own
  stored visit-number, timestamp, and per-rule eligibility trace — never by re-querying live
  redemption state, which changes after the quote is created and would make replay
  non-reproducible.
- **Concurrency correctness proven with real threads.** `tests/concurrency/` exercises actual
  concurrent requests against SQLite to prove the atomic compare-and-swap redemption logic
  rejects double-grants rather than relying on an in-process lock that wouldn't hold across
  replicas.
- **A measured, not assumed, performance limitation.** `docs/testing_report.md` documents a
  real scenario (many near-identical-value non-stackable rules merged into one search
  component by a few cart-wide exclusive rules) where the optimizer's node budget is
  exhausted — with the root cause, the safety net that keeps it bounded, and the follow-up
  fix that wasn't implemented under this submission's time constraints, written down rather
  than discovered the hard way later.

## API surface

| Method | Path | Purpose |
|---|---|---|
| POST | `/quotes/preview` | Price a cart, no persistence |
| POST | `/quotes` | Price a cart and persist a real quote + redemptions |
| GET | `/quotes/{id}` | Fetch a stored quote |
| GET | `/quotes/{id}/replay` | Reproduce a historical quote's result exactly |
| GET | `/quotes/{id}/diagnostics` | Per-quote optimizer search diagnostics |
| GET | `/quotes/{id}/counterfactual` | Feature B |
| POST | `/quotes/{id}/returns` | Partial return |
| POST | `/admin/rules` | Create a draft rule |
| GET | `/admin/rules` | List current draft rules |
| POST | `/admin/rules/publish` | Atomically publish drafts into a new version |
| GET | `/admin/promotions/conflicts` | Feature A |
| POST | `/admin/promotions/simulate` | Feature C |
| GET | `/admin/promotions/optimizer-metrics` | Feature D (fleet aggregate) |
