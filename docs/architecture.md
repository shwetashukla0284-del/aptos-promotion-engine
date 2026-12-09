# Architecture

## Module map

```
app/
  main.py                        FastAPI app, router registration, lifespan (init_db)
  config.py                      Settings (DATABASE_URL, optimizer node budget, rule cache flag)
  db/
    base.py                      SQLAlchemy DeclarativeBase
    session.py                   engine (SQLite WAL + busy_timeout), SessionLocal, get_db
    models.py                    ORM: Category, Product, RuleSetVersion, PromotionRule,
                                  Customer, CustomerMonthlyVisit, CustomerRedemption,
                                  Quote, OptimizerDiagnostics, ReturnRecord
  domain/
    money.py                     integer minor-unit arithmetic, largest-remainder allocation
    cart.py                      Cart / CartLine / CartUnit (unit-level expansion), serialization
    clock.py                     utcnow() - naive UTC, single source of "now"
  pricing/
    rules/                       percentage, fixed, bogo, bundle, threshold evaluators
    compiled.py                  CompiledRule/CompiledRuleSet - the in-process hot-path form
    eligibility.py                visit-number + per-customer redemption checks (atomic CAS)
    optimizer/
      branch_and_bound.py        the search (see algorithm_explanation.md)
      decompose.py                conflict-component decomposition + free-candidate split
    allocation.py                 exact integer allocation across affected units
    explain.py                    builds the per-quote explanation trace
    engine.py                     orchestrates one price_cart() call end to end
    finalize.py                   persists a real (non-preview) quote + redemptions atomically
    rule_repository.py            draft authoring, atomic publish, version membership queries
    returns.py                    partial-return computation (pure filter, no recompute)
  intelligence/                  Features A-D (see design.md) - all read-only
  api/
    routes/                      quotes, returns, admin_rules, diagnostics, intelligence
    schemas/                     Pydantic request/response models per route
  static/
    dashboard.html                Feature E
```

## Request flow — a real quote

```
POST /quotes
  -> _get_or_create_customer()       idempotent upsert, race-safe
  -> increment_monthly_visit()       atomic CAS, reserves the Nth-visit slot
  -> get_compiled_rule_set()         cached per published version
  -> price_cart()
       -> _gather_candidates()       per-rule time/eligibility/targeting filter
       -> optimize_decomposed()      partition into independent components, B&B each
       -> allocate()                 exact integer split across affected units
       -> build_trace()              considered/eligible/selected explanation
  -> finalize.create_quote()
       -> persist Quote + OptimizerDiagnostics
       -> reserve_redemption() per selected rule with a per-customer limit (atomic CAS;
          RedemptionRaceError -> one bounded retry at the route level)
  -> commit, return QuoteResponse
```

## Request flow — replay

```
GET /quotes/{id}/replay
  -> load the stored Quote (cart_snapshot, rule_set_version_id, visit_number_in_month,
     pricing_now, and the trace's considered_rules - all immutable/pinned)
  -> get_compiled_rule_set(rule_set_version_id)   the exact historical rule set
  -> price_cart(..., pinned_eligible_rule_codes=...)   live DB eligibility never reconsulted
  -> returns the identical result, reproducibly, regardless of what has changed since
```

## Why candidates, not rules, are the optimizer's unit

A "rule" isn't directly comparable across types: a BOGO rule's real effect depends on which
specific units in the cart it would discount, same as a threshold rule's effect depends on
the cart's actual subtotal. `_gather_candidates()` evaluates every eligible rule against the
cart once, producing a `RuleApplication` (the specific units + the exact discount it would
grant) per matching rule — these are what the optimizer actually searches over. This keeps
the search space tied to what's eligible for *this* cart, not the full rule catalog.

## Intelligence Layer isolation

Every `app/intelligence/*` module takes a `Session` and already-compiled pricing inputs, and
returns a plain dataclass - none of them import or call `app.pricing.finalize` (the only
module that writes `Quote`/`CustomerRedemption` rows). The Simulator in particular is tested
explicitly (`tests/intelligence/test_simulation.py::test_simulate_never_creates_real_quotes`)
to leave a real quote byte-for-byte unchanged after simulating against it.
