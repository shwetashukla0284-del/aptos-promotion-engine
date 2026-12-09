"""Requirement #13 (Branch and Bound) diagnostics, surfaced via
GET /quotes/{id}/diagnostics (also exercised directly in Feature D tests)."""
from tests.conftest import make_rule, publish_all


def test_diagnostics_endpoint_returns_real_search_stats(client):
    # Two mutually-exclusive (same exclusivity group) candidates force a
    # genuine search decision - plain independent stackable candidates are
    # now resolved with zero search at all (see Feature D / decompose.py),
    # so this test needs an actually contested scenario to exercise it.
    make_rule(client, rule_code="A", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000}, exclusivity_group="EX")
    make_rule(client, rule_code="B", rule_type="FIXED",
              definition={"target": None, "amount_off_minor": 50, "mode": "total"}, exclusivity_group="EX")
    publish_all(client)

    cart = {"lines": [{"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 1000, "quantity": 1}]}
    quote = client.post("/quotes", json={"cart": cart}).json()

    resp = client.get(f"/quotes/{quote['quote_id']}/diagnostics")
    diag = resp.json()
    assert resp.status_code == 200
    assert diag["candidate_count"] == 2
    assert diag["valid_combinations_considered"] >= 1
    assert diag["nodes_explored"] >= 1
    assert diag["optimal_proven"] is True
    assert diag["budget_exhausted"] is False
    assert 0.0 <= diag["pruning_percentage"] <= 100.0


def test_trivially_independent_candidates_need_no_search(client):
    """The optimizer's fast path (decompose.py) recognizes candidates with
    no exclusivity group that are all stackable as unconditionally
    includable, skipping Branch & Bound entirely - this is what keeps
    quoting fast at catalog scale, and it's still provably optimal."""
    make_rule(client, rule_code="A", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000})
    make_rule(client, rule_code="B", rule_type="FIXED",
              definition={"target": None, "amount_off_minor": 50, "mode": "total"})
    publish_all(client)

    cart = {"lines": [{"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 1000, "quantity": 1}]}
    quote = client.post("/quotes", json={"cart": cart}).json()

    diag = client.get(f"/quotes/{quote['quote_id']}/diagnostics").json()
    assert diag["nodes_explored"] == 0
    assert diag["optimal_proven"] is True
    assert sorted(quote["selected_rule_codes"]) == ["A", "B"]


def test_diagnostics_404_for_unknown_quote(client):
    resp = client.get("/quotes/999999/diagnostics")
    assert resp.status_code == 404


def test_search_budget_exhaustion_is_reported_honestly(client):
    """Trivially independent or trivially identical-signature candidates
    are now resolved with little or no search (see decompose.py and the
    tightened pruning bound), so honestly exercising budget exhaustion
    needs a genuinely hard instance: a chain of overlapping, non-stackable
    candidates (each touching two units, overlapping its neighbors), which
    has no exact-duplicate signature for the bound to collapse - this is
    tested directly against the optimizer rather than through the rule API
    (which legitimately keeps getting better at avoiding needless search)."""
    from app.pricing.optimizer.branch_and_bound import optimize
    from app.pricing.rules.base import RuleApplication, UnitDiscount

    def chain_candidate(i: int) -> RuleApplication:
        return RuleApplication(
            rule_code=f"R{i:02d}",
            rule_type="FIXED",
            priority=0,
            exclusivity_group=None,
            stackable=False,
            unit_discounts=(
                UnitDiscount(f"u{i}", 10 + (i % 7)),
                UnitDiscount(f"u{i + 1}", 10 + (i % 5)),
            ),
            explanation="chain",
        )

    candidates = [chain_candidate(i) for i in range(20)]

    tiny = optimize(candidates, node_budget=5)
    assert tiny.budget_exhausted is True
    assert tiny.optimal_proven is False
    assert tiny.search_budget == 5

    generous = optimize(candidates, node_budget=200_000)
    assert generous.budget_exhausted is False
    assert generous.optimal_proven is True
    assert generous.selected_discount_minor >= tiny.selected_discount_minor
