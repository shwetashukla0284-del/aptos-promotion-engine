"""Requirements #1 (percentage), #2 (fixed), #3 (item/category targeting)."""
from tests.conftest import make_rule, publish_all, simple_cart


def test_percentage_discount_cart_wide(client):
    make_rule(client, rule_code="PCT10", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000})
    publish_all(client)

    cart = simple_cart(unit_price_minor=2000, quantity=1)
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert resp.status_code == 200, body
    assert body["discount_minor"] == 200
    assert body["total_minor"] == 1800
    assert body["selected_rule_codes"] == ["PCT10"]


def test_fixed_discount_total_mode(client):
    make_rule(client, rule_code="FIXED5", rule_type="FIXED",
              definition={"target": None, "amount_off_minor": 500, "mode": "total"})
    publish_all(client)

    cart = simple_cart(unit_price_minor=2000, quantity=1)
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert body["discount_minor"] == 500
    assert body["total_minor"] == 1500


def test_fixed_discount_capped_at_subtotal(client):
    make_rule(client, rule_code="FIXEDBIG", rule_type="FIXED",
              definition={"target": None, "amount_off_minor": 99999, "mode": "total"})
    publish_all(client)

    cart = simple_cart(unit_price_minor=2000, quantity=1)
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert body["discount_minor"] == 2000
    assert body["total_minor"] == 0


def test_category_targeting_only_matching_category_discounted(client):
    make_rule(client, rule_code="CATPCT", rule_type="PERCENTAGE",
              definition={"target": {"categories": [1]}, "percent_bps": 5000})
    publish_all(client)

    cart = {"lines": [
        {"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 1000, "quantity": 1},
        {"line_index": 1, "sku": "B", "category_id": 2, "unit_price_minor": 1000, "quantity": 1},
    ]}
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    # Only category 1's unit (price 1000) gets 50% off = 500
    assert body["discount_minor"] == 500
    assert body["total_minor"] == 1500


def test_sku_targeting(client):
    make_rule(client, rule_code="SKUPCT", rule_type="PERCENTAGE",
              definition={"target": {"skus": ["A"]}, "percent_bps": 2000})
    publish_all(client)

    cart = {"lines": [
        {"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 1000, "quantity": 1},
        {"line_index": 1, "sku": "B", "category_id": 1, "unit_price_minor": 1000, "quantity": 1},
    ]}
    resp = client.post("/quotes", json={"cart": cart})
    body = resp.json()
    assert body["discount_minor"] == 200
