"""Requirements #15 (explanation traces) and #19 (exact integer-minor-unit
discount allocation)."""
from tests.conftest import make_rule, publish_all


def test_explanation_trace_structure(client):
    make_rule(client, rule_code="PCT10", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000})
    make_rule(client, rule_code="NOPE", rule_type="PERCENTAGE",
              definition={"target": {"skus": ["GHOST"]}, "percent_bps": 1000})
    publish_all(client)

    cart = {"lines": [{"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 1000, "quantity": 1}]}
    resp = client.post("/quotes", json={"cart": cart})
    trace = resp.json()["trace"]

    codes = {c["rule_code"] for c in trace["considered_rules"]}
    assert codes == {"PCT10", "NOPE"}

    nope = next(c for c in trace["considered_rules"] if c["rule_code"] == "NOPE")
    assert nope["eligible"] is True  # time/customer-eligible...
    assert nope["included_in_result"] is False
    assert nope["reason_excluded"] == "no matching/eligible cart units"

    pct10 = next(c for c in trace["considered_rules"] if c["rule_code"] == "PCT10")
    assert pct10["included_in_result"] is True

    assert trace["selected_rules"][0]["rule_code"] == "PCT10"
    assert "optimizer" in trace and "nodes_explored" in trace["optimizer"]
    assert trace["allocation"][0]["contributions"][0]["rule_code"] == "PCT10"


def test_exact_allocation_sums_to_exact_discount_with_remainder(client):
    """A FIXED 'total' discount of 100 split across three units priced
    333/333/334 does not divide evenly - the largest-remainder method must
    still make the per-unit parts sum EXACTLY to 100."""
    make_rule(client, rule_code="FIXED100", rule_type="FIXED",
              definition={"target": None, "amount_off_minor": 100, "mode": "total"})
    publish_all(client)

    cart = {"lines": [
        {"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 333, "quantity": 1},
        {"line_index": 1, "sku": "B", "category_id": 1, "unit_price_minor": 333, "quantity": 1},
        {"line_index": 2, "sku": "C", "category_id": 1, "unit_price_minor": 334, "quantity": 1},
    ]}
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert body["discount_minor"] == 100
    per_unit = [row["discount_minor"] for row in body["trace"]["allocation"]]
    assert sum(per_unit) == 100
    assert all(isinstance(d, int) for d in per_unit)


def test_exact_allocation_percentage_never_uses_float(client):
    make_rule(client, rule_code="PCT_ODD", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 333})  # 3.33%
    publish_all(client)

    cart = {"lines": [{"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 777, "quantity": 1}]}
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    # floor(777 * 333 / 10000) = floor(25.8741) = 25
    assert body["discount_minor"] == 25
    assert body["total_minor"] == 752


def test_stacked_discounts_capped_at_unit_price_and_still_exact(client):
    make_rule(client, rule_code="BIG1", rule_type="FIXED",
              definition={"target": None, "amount_off_minor": 700, "mode": "total"}, stackable=True)
    make_rule(client, rule_code="BIG2", rule_type="FIXED",
              definition={"target": None, "amount_off_minor": 700, "mode": "total"}, stackable=True)
    publish_all(client)

    cart = {"lines": [{"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 1000, "quantity": 1}]}
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert body["discount_minor"] == 1000  # capped, not 1400
    assert body["total_minor"] == 0
    contribs = body["trace"]["allocation"][0]["contributions"]
    assert sum(c["discount_minor"] for c in contribs) == 1000
