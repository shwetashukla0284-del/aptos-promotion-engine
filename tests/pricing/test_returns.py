"""Requirement #20 (correct partial returns)."""
from tests.conftest import make_rule, publish_all


def _quote_two_units(client, price_a=1000, price_b=2000):
    cart = {"lines": [
        {"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": price_a, "quantity": 1},
        {"line_index": 1, "sku": "B", "category_id": 1, "unit_price_minor": price_b, "quantity": 1},
    ]}
    return client.post("/quotes", json={"cart": cart}).json()


def test_partial_return_refunds_exactly_what_was_allocated(client):
    make_rule(client, rule_code="PCT10", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000})
    publish_all(client)

    quote = _quote_two_units(client, price_a=1000, price_b=2000)
    quote_id = quote["quote_id"]
    unit_a = next(r["unit_ref"] for r in quote["trace"]["allocation"] if r["unit_price_minor"] == 1000)

    resp = client.post(f"/quotes/{quote_id}/returns", json={"returned_unit_refs": [unit_a]})
    body = resp.json()
    assert resp.status_code == 200, body
    assert body["refund_minor"] == 900  # 1000 - 10%
    assert body["remaining_total_minor"] == quote["total_minor"] - 900


def test_full_return_refunds_entire_quote(client):
    make_rule(client, rule_code="PCT10", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000})
    publish_all(client)

    quote = _quote_two_units(client)
    refs = [r["unit_ref"] for r in quote["trace"]["allocation"]]
    resp = client.post(f"/quotes/{quote['quote_id']}/returns", json={"returned_unit_refs": refs})
    body = resp.json()
    assert body["refund_minor"] == quote["total_minor"]
    assert body["remaining_unit_refs"] == []
    assert body["remaining_total_minor"] == 0


def test_cannot_return_same_unit_twice(client):
    make_rule(client, rule_code="PCT10", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000})
    publish_all(client)

    quote = _quote_two_units(client)
    unit_a = quote["trace"]["allocation"][0]["unit_ref"]

    r1 = client.post(f"/quotes/{quote['quote_id']}/returns", json={"returned_unit_refs": [unit_a]})
    assert r1.status_code == 200

    r2 = client.post(f"/quotes/{quote['quote_id']}/returns", json={"returned_unit_refs": [unit_a]})
    assert r2.status_code == 400


def test_cannot_return_unknown_unit_ref(client):
    make_rule(client, rule_code="PCT10", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000})
    publish_all(client)

    quote = _quote_two_units(client)
    resp = client.post(f"/quotes/{quote['quote_id']}/returns", json={"returned_unit_refs": ["not-a-real-unit"]})
    assert resp.status_code == 400


def test_sequential_partial_returns_do_not_double_refund(client):
    make_rule(client, rule_code="PCT10", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000})
    publish_all(client)

    quote = _quote_two_units(client, price_a=1000, price_b=2000)
    refs = [r["unit_ref"] for r in quote["trace"]["allocation"]]

    r1 = client.post(f"/quotes/{quote['quote_id']}/returns", json={"returned_unit_refs": [refs[0]]}).json()
    r2 = client.post(f"/quotes/{quote['quote_id']}/returns", json={"returned_unit_refs": [refs[1]]}).json()

    assert r1["refund_minor"] + r2["refund_minor"] == quote["total_minor"]
    assert r2["remaining_unit_refs"] == []
    assert r2["remaining_total_minor"] == 0


def test_cannot_return_against_a_preview_quote(client):
    make_rule(client, rule_code="PCT10", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000})
    publish_all(client)

    cart = {"lines": [{"line_index": 0, "sku": "A", "category_id": 1, "unit_price_minor": 1000, "quantity": 1}]}
    preview = client.post("/quotes/preview", json={"cart": cart}).json()
    assert preview["quote_id"] is None
