from tests.conftest import make_rule, publish_all, simple_cart


def test_simulate_detects_price_change_from_new_draft_rule(client):
    make_rule(client, rule_code="BASE", definition={"target": None, "percent_bps": 500})
    publish_all(client)

    resp = client.post("/quotes", json={"cart": simple_cart(unit_price_minor=10000)})
    assert resp.status_code == 200, resp.text

    make_rule(client, rule_code="NEW", definition={"target": None, "percent_bps": 1500})

    sim_resp = client.post("/admin/promotions/simulate", json={"draft_rule_codes": ["NEW"]})
    assert sim_resp.status_code == 200, sim_resp.text
    sim = sim_resp.json()
    assert sim["carts_evaluated"] == 1
    assert sim["carts_changed"] == 1
    assert sim["simulated_discount_minor"] > sim["original_discount_minor"]
    assert "NEW" in sim["newly_applied_rules"]


def test_simulate_no_change_when_draft_equals_published(client):
    make_rule(client, rule_code="BASE", definition={"target": None, "percent_bps": 500})
    publish_all(client)
    resp = client.post("/quotes", json={"cart": simple_cart()})
    assert resp.status_code == 200

    sim_resp = client.post("/admin/promotions/simulate", json={"draft_rule_codes": []})
    assert sim_resp.status_code == 200, sim_resp.text
    sim = sim_resp.json()
    assert sim["carts_changed"] == 0
    assert sim["simulated_discount_minor"] == sim["original_discount_minor"]


def test_simulate_409_when_no_published_version(client):
    resp = client.post("/admin/promotions/simulate", json={})
    assert resp.status_code == 409


def test_simulate_never_creates_real_quotes(client):
    make_rule(client, rule_code="BASE", definition={"target": None, "percent_bps": 500})
    publish_all(client)
    client.post("/quotes", json={"cart": simple_cart()})
    make_rule(client, rule_code="NEW", definition={"target": None, "percent_bps": 2000})

    before = client.get("/quotes/1").json()
    client.post("/admin/promotions/simulate", json={"draft_rule_codes": ["NEW"]})
    after = client.get("/quotes/1").json()
    assert before == after
