"""Requirements #4 (Buy X Get Y), #5 (bundle pricing), #6 (order-level
threshold discounts)."""
from tests.conftest import make_rule, publish_all


def test_bogo_discounts_most_expensive_eligible_units(client):
    make_rule(client, rule_code="B2G1", rule_type="BOGO",
              definition={"buy_target": None, "buy_qty": 2, "get_qty": 1, "get_discount_bps": 10000})
    publish_all(client)

    # 3 units of varying price: 300, 500, 1000 -> one group of 3, the most
    # expensive (1000) becomes free.
    cart = {"lines": [
        {"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 300, "quantity": 1},
        {"line_index": 1, "sku": "B", "category_id": 1, "unit_price_minor": 500, "quantity": 1},
        {"line_index": 2, "sku": "C", "category_id": 1, "unit_price_minor": 1000, "quantity": 1},
    ]}
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert body["discount_minor"] == 1000
    assert body["total_minor"] == 800


def test_bogo_leftover_units_below_group_size_untouched(client):
    make_rule(client, rule_code="B2G1", rule_type="BOGO",
              definition={"buy_target": None, "buy_qty": 2, "get_qty": 1, "get_discount_bps": 10000})
    publish_all(client)

    cart = {"lines": [
        {"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 300, "quantity": 2},
    ]}
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert body["discount_minor"] == 0


def test_bogo_half_off(client):
    make_rule(client, rule_code="B1G1HALF", rule_type="BOGO",
              definition={"buy_target": None, "buy_qty": 1, "get_qty": 1, "get_discount_bps": 5000})
    publish_all(client)
    cart = {"lines": [
        {"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 1000, "quantity": 2},
    ]}
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert body["discount_minor"] == 500


def test_bundle_pricing(client):
    make_rule(client, rule_code="BUNDLE1", rule_type="BUNDLE",
              definition={"components": [{"sku": "SHIRT", "qty": 1}, {"sku": "PANTS", "qty": 1}],
                          "bundle_price_minor": 1500})
    publish_all(client)

    cart = {"lines": [
        {"line_index": 0, "sku": "SHIRT", "category_id": 1, "unit_price_minor": 1000, "quantity": 1},
        {"line_index": 1, "sku": "PANTS", "category_id": 2, "unit_price_minor": 1000, "quantity": 1},
    ]}
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    # component subtotal 2000, bundle price 1500 -> discount 500
    assert body["discount_minor"] == 500
    assert body["total_minor"] == 1500


def test_bundle_requires_all_components(client):
    make_rule(client, rule_code="BUNDLE1", rule_type="BUNDLE",
              definition={"components": [{"sku": "SHIRT", "qty": 1}, {"sku": "PANTS", "qty": 1}],
                          "bundle_price_minor": 1500})
    publish_all(client)

    cart = {"lines": [
        {"line_index": 0, "sku": "SHIRT", "category_id": 1, "unit_price_minor": 1000, "quantity": 1},
    ]}
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert body["discount_minor"] == 0


def test_threshold_discount_applies_above_minimum(client):
    make_rule(client, rule_code="THRESH50", rule_type="THRESHOLD",
              definition={"min_subtotal_minor": 5000, "discount_bps": 1000})
    publish_all(client)

    cart = {"lines": [
        {"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 6000, "quantity": 1},
    ]}
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert body["discount_minor"] == 600


def test_threshold_discount_does_not_apply_below_minimum(client):
    make_rule(client, rule_code="THRESH50", rule_type="THRESHOLD",
              definition={"min_subtotal_minor": 5000, "discount_bps": 1000})
    publish_all(client)

    cart = {"lines": [
        {"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 4000, "quantity": 1},
    ]}
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert body["discount_minor"] == 0
