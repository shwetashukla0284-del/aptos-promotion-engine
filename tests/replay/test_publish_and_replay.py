"""Requirements #16 (immutable rule versions), #17 (atomic rule
publishing), #18 (historical quote replay)."""
from tests.conftest import make_rule, publish_all, simple_cart


def test_publish_is_atomic_and_creates_a_new_version(client):
    make_rule(client, rule_code="A", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000})
    make_rule(client, rule_code="B", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 500})
    resp = publish_all(client)
    assert resp["rule_set_version_id"] == 1
    assert sorted(resp["published_rule_codes"]) == ["A", "B"]


def test_publish_with_no_drafts_fails_cleanly_without_side_effects(client):
    resp = client.post("/admin/rules/publish", json={})
    assert resp.status_code == 400

    # No half-published version should have been created.
    rules = client.get("/admin/rules").json()
    assert rules == []


def test_carries_forward_untouched_rules_into_new_version(client):
    make_rule(client, rule_code="A", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000})
    make_rule(client, rule_code="B", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 500})
    publish_all(client)  # version 1: A, B

    # Edit only B (new draft row) and publish just that change.
    make_rule(client, rule_code="B", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 2000})
    resp = publish_all(client, rule_codes=["B"])
    assert resp["rule_set_version_id"] == 2
    assert resp["published_rule_codes"] == ["B"]

    cart = simple_cart(unit_price_minor=1000)
    quote = client.post("/quotes", json={"cart": cart}).json()
    # Both A (carried forward unchanged, 10%) and B (new, 20%) apply -> 30%.
    assert quote["discount_minor"] == 300
    assert sorted(quote["selected_rule_codes"]) == ["A", "B"]


def test_published_rule_rows_are_never_mutated(client, db):
    make_rule(client, rule_code="A", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000})
    publish_all(client)

    from app.db.models import PromotionRule
    v1_row = db.query(PromotionRule).filter_by(rule_code="A", version_number=1).one()
    v1_definition_snapshot = dict(v1_row.definition)

    make_rule(client, rule_code="A", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 9999})
    publish_all(client, rule_codes=["A"])

    db.expire_all()
    v1_row_again = db.query(PromotionRule).filter_by(rule_code="A", version_number=1).one()
    assert v1_row_again.definition == v1_definition_snapshot
    assert v1_row_again.status.value == "PUBLISHED"

    v2_row = db.query(PromotionRule).filter_by(rule_code="A", version_number=2).one()
    assert v2_row.id != v1_row.id
    assert v2_row.definition["percent_bps"] == 9999


def test_historical_replay_matches_original_even_after_new_version_published(client):
    make_rule(client, rule_code="A", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 1000})
    publish_all(client)

    cart = simple_cart(unit_price_minor=1000)
    original = client.post("/quotes", json={"cart": cart}).json()
    assert original["discount_minor"] == 100

    # Publish a new version that changes A's discount completely.
    make_rule(client, rule_code="A", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 9000})
    publish_all(client, rule_codes=["A"])

    # A fresh quote now uses the NEW rule.
    fresh = client.post("/quotes", json={"cart": cart}).json()
    assert fresh["discount_minor"] == 900

    # But replaying the ORIGINAL quote reproduces the ORIGINAL result.
    replay = client.get(f"/quotes/{original['quote_id']}/replay").json()
    assert replay["discount_minor"] == 100
    assert replay["total_minor"] == original["total_minor"]
    assert replay["rule_set_version_id"] == original["rule_set_version_id"]
    assert replay["selected_rule_codes"] == original["selected_rule_codes"]


def test_historical_replay_reproduces_nth_visit_and_cooldown_decisions(client):
    make_rule(client, rule_code="ONCE30", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 5000}, cooldown_days=30)
    publish_all(client)
    cart = simple_cart(unit_price_minor=1000)

    q1 = client.post("/quotes", json={"cart": cart, "customer_external_ref": "cust1",
                                        "now": "2026-01-01T10:00:00"}).json()
    assert q1["discount_minor"] == 500

    q2 = client.post("/quotes", json={"cart": cart, "customer_external_ref": "cust1",
                                        "now": "2026-01-10T10:00:00"}).json()
    assert q2["discount_minor"] == 0  # cooldown blocked it

    # Even much later, replaying q1 and q2 must each reproduce their own
    # original eligibility decision, independent of current redemption state.
    replay1 = client.get(f"/quotes/{q1['quote_id']}/replay").json()
    replay2 = client.get(f"/quotes/{q2['quote_id']}/replay").json()
    assert replay1["discount_minor"] == 500
    assert replay2["discount_minor"] == 0
