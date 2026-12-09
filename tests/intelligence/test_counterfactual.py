from tests.conftest import make_rule, publish_all, simple_cart


def test_counterfactual_reports_runner_up_for_exclusive_rules(client):
    make_rule(
        client, rule_code="BIG", exclusivity_group="GRP", stackable=False,
        definition={"target": None, "percent_bps": 2000},
    )
    make_rule(
        client, rule_code="SMALL", exclusivity_group="GRP", stackable=False,
        definition={"target": None, "percent_bps": 1000},
    )
    publish_all(client)

    resp = client.post("/quotes", json={"cart": simple_cart(unit_price_minor=10000)})
    assert resp.status_code == 200, resp.text
    quote_id = resp.json()["quote_id"]
    assert resp.json()["selected_rule_codes"] == ["BIG"]

    cf_resp = client.get(f"/quotes/{quote_id}/counterfactual")
    assert cf_resp.status_code == 200, cf_resp.text
    cf = cf_resp.json()
    assert cf["selected_rules"] == ["BIG"]
    assert cf["alternative_rules"] == ["SMALL"]
    assert cf["alternative_total_minor"] > cf["selected_total_minor"]
    assert cf["additional_saving_minor"] > 0
    assert "GRP" in cf["exclusivity_influence"]


def test_counterfactual_no_alternative_when_only_one_rule_applies(client):
    make_rule(client, rule_code="ONLY", definition={"target": None, "percent_bps": 1000})
    publish_all(client)

    resp = client.post("/quotes", json={"cart": simple_cart()})
    quote_id = resp.json()["quote_id"]

    cf_resp = client.get(f"/quotes/{quote_id}/counterfactual")
    assert cf_resp.status_code == 200
    cf = cf_resp.json()
    assert cf["alternative_rules"] is None
    assert cf["alternative_total_minor"] is None
    assert cf["additional_saving_minor"] is None


def test_counterfactual_404_for_unknown_quote(client):
    resp = client.get("/quotes/999999/counterfactual")
    assert resp.status_code == 404
