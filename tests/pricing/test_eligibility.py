"""Requirements #7 (Nth visit in a month), #8 (once-per-customer-per-30-days)."""
from tests.conftest import make_rule, publish_all, simple_cart


def test_nth_visit_in_month(client):
    make_rule(client, rule_code="VISIT2", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 5000}, nth_visit=2)
    publish_all(client)

    cart = simple_cart(unit_price_minor=1000)

    r1 = client.post("/quotes", json={"cart": cart, "customer_external_ref": "cust1",
                                        "now": "2026-01-05T10:00:00"})
    assert r1.json()["discount_minor"] == 0, "visit #1 should not trigger a nth_visit=2 rule"

    r2 = client.post("/quotes", json={"cart": cart, "customer_external_ref": "cust1",
                                        "now": "2026-01-06T10:00:00"})
    assert r2.json()["discount_minor"] == 500, "visit #2 should trigger the nth_visit=2 rule"

    r3 = client.post("/quotes", json={"cart": cart, "customer_external_ref": "cust1",
                                        "now": "2026-01-07T10:00:00"})
    assert r3.json()["discount_minor"] == 0, "visit #3 should not trigger a nth_visit=2 rule"


def test_nth_visit_is_per_month(client):
    make_rule(client, rule_code="VISIT1", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 5000}, nth_visit=1)
    publish_all(client)
    cart = simple_cart(unit_price_minor=1000)

    r_jan = client.post("/quotes", json={"cart": cart, "customer_external_ref": "cust1",
                                           "now": "2026-01-05T10:00:00"})
    assert r_jan.json()["discount_minor"] == 500

    r_feb = client.post("/quotes", json={"cart": cart, "customer_external_ref": "cust1",
                                           "now": "2026-02-01T10:00:00"})
    assert r_feb.json()["discount_minor"] == 500, "visit #1 of a new month should trigger again"


def test_once_per_customer_per_30_days(client):
    make_rule(client, rule_code="ONCE30", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 5000}, cooldown_days=30)
    publish_all(client)
    cart = simple_cart(unit_price_minor=1000)

    r1 = client.post("/quotes", json={"cart": cart, "customer_external_ref": "cust1",
                                        "now": "2026-01-01T10:00:00"})
    assert r1.json()["discount_minor"] == 500

    r2 = client.post("/quotes", json={"cart": cart, "customer_external_ref": "cust1",
                                        "now": "2026-01-15T10:00:00"})
    assert r2.json()["discount_minor"] == 0, "still within the 30-day cooldown"

    r3 = client.post("/quotes", json={"cart": cart, "customer_external_ref": "cust1",
                                        "now": "2026-02-02T10:00:00"})
    assert r3.json()["discount_minor"] == 500, "31 days later, cooldown has elapsed"


def test_once_per_customer_per_30_days_is_per_customer(client):
    make_rule(client, rule_code="ONCE30", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 5000}, cooldown_days=30)
    publish_all(client)
    cart = simple_cart(unit_price_minor=1000)

    r1 = client.post("/quotes", json={"cart": cart, "customer_external_ref": "custA",
                                        "now": "2026-01-01T10:00:00"})
    assert r1.json()["discount_minor"] == 500

    r2 = client.post("/quotes", json={"cart": cart, "customer_external_ref": "custB",
                                        "now": "2026-01-01T10:00:01"})
    assert r2.json()["discount_minor"] == 500, "a different customer has their own cooldown"


def test_preview_does_not_consume_eligibility(client):
    make_rule(client, rule_code="ONCE30", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 5000}, cooldown_days=30)
    publish_all(client)
    cart = simple_cart(unit_price_minor=1000)

    for _ in range(3):
        r = client.post("/quotes/preview", json={"cart": cart, "customer_external_ref": "cust1",
                                                    "now": "2026-01-01T10:00:00"})
        assert r.json()["discount_minor"] == 500, "preview must never consume the once-per-30-days slot"

    r_real = client.post("/quotes", json={"cart": cart, "customer_external_ref": "cust1",
                                            "now": "2026-01-01T10:00:00"})
    assert r_real.json()["discount_minor"] == 500
