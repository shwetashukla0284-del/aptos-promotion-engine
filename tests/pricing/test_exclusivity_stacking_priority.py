"""Requirements #9 (priorities), #10 (exclusivity groups),
#11 (non-stackable unit allocation), #12/#13 (best-price Branch & Bound
optimization), #14 (deterministic tie-breaking)."""
from tests.conftest import make_rule, publish_all, simple_cart


def test_exclusivity_group_picks_the_better_discount(client):
    make_rule(client, rule_code="SALE_SMALL", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000}, exclusivity_group="SALE")
    make_rule(client, rule_code="SALE_BIG", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 2000}, exclusivity_group="SALE")
    publish_all(client)

    cart = simple_cart(unit_price_minor=1000)
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert body["selected_rule_codes"] == ["SALE_BIG"]
    assert body["discount_minor"] == 200


def test_non_exclusivity_groups_can_stack(client):
    make_rule(client, rule_code="PCT_A", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000}, stackable=True)
    make_rule(client, rule_code="PCT_B", rule_type="FIXED",
              definition={"target": None, "amount_off_minor": 100, "mode": "total"}, stackable=True)
    publish_all(client)

    cart = simple_cart(unit_price_minor=1000)
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert sorted(body["selected_rule_codes"]) == ["PCT_A", "PCT_B"]
    assert body["discount_minor"] == 200  # 100 (10%) + 100 (fixed)


def test_non_stackable_rule_blocks_other_rules_on_same_unit(client):
    make_rule(client, rule_code="BIG_NONSTACK", rule_type="FIXED",
              definition={"target": None, "amount_off_minor": 100, "mode": "total"}, stackable=False)
    make_rule(client, rule_code="SMALL_STACK", rule_type="FIXED",
              definition={"target": None, "amount_off_minor": 50, "mode": "total"}, stackable=True)
    publish_all(client)

    cart = simple_cart(unit_price_minor=1000, quantity=1)
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    # Both rules target the SAME single unit. BIG_NONSTACK claims it
    # exclusively (stackable=False) and gives more discount, so the
    # optimizer should pick it alone rather than SMALL_STACK.
    assert body["selected_rule_codes"] == ["BIG_NONSTACK"]
    assert body["discount_minor"] == 100


def test_two_non_stackable_rules_on_disjoint_units_can_both_apply(client):
    make_rule(client, rule_code="SKU_A_OFF", rule_type="FIXED",
              definition={"target": {"skus": ["A"]}, "amount_off_minor": 100, "mode": "total"},
              stackable=False)
    make_rule(client, rule_code="SKU_B_OFF", rule_type="FIXED",
              definition={"target": {"skus": ["B"]}, "amount_off_minor": 50, "mode": "total"},
              stackable=False)
    publish_all(client)

    cart = {"lines": [
        {"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 1000, "quantity": 1},
        {"line_index": 1, "sku": "B", "category_id": 1, "unit_price_minor": 1000, "quantity": 1},
    ]}
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert sorted(body["selected_rule_codes"]) == ["SKU_A_OFF", "SKU_B_OFF"]
    assert body["discount_minor"] == 150


def test_priority_breaks_ties_between_equal_discount_combinations(client):
    make_rule(client, rule_code="LOW_PRIORITY", rule_type="FIXED",
              definition={"target": None, "amount_off_minor": 100, "mode": "total"},
              exclusivity_group="G", priority=1)
    make_rule(client, rule_code="HIGH_PRIORITY", rule_type="FIXED",
              definition={"target": None, "amount_off_minor": 100, "mode": "total"},
              exclusivity_group="G", priority=5)
    publish_all(client)

    cart = simple_cart(unit_price_minor=1000)
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert body["discount_minor"] == 100
    assert body["selected_rule_codes"] == ["HIGH_PRIORITY"], (
        "equal-discount combinations must be broken by higher summed priority"
    )


def test_optimizer_prefers_global_best_price_over_greedy_per_rule_choice(client):
    """Classic best-price-stacking scenario: picking the rule with the
    single biggest discount is NOT always optimal - combining several
    smaller stackable discounts can beat one large exclusive one."""
    make_rule(client, rule_code="BIG_EXCLUSIVE", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 2500}, exclusivity_group="EX",
              stackable=False)
    make_rule(client, rule_code="SMALL_1", rule_type="FIXED",
              definition={"target": None, "amount_off_minor": 150, "mode": "total"}, stackable=True)
    make_rule(client, rule_code="SMALL_2", rule_type="FIXED",
              definition={"target": None, "amount_off_minor": 150, "mode": "total"}, stackable=True)
    publish_all(client)

    cart = simple_cart(unit_price_minor=1000)
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    # BIG_EXCLUSIVE alone = 250. SMALL_1 + SMALL_2 stacked = 300. Optimizer
    # must find the stacked combination, not just the single biggest rule.
    assert sorted(body["selected_rule_codes"]) == ["SMALL_1", "SMALL_2"]
    assert body["discount_minor"] == 300
