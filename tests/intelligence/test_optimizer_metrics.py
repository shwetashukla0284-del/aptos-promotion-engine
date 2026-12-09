from tests.conftest import make_rule, publish_all, simple_cart


def test_optimizer_metrics_empty_when_no_quotes(client):
    resp = client.get("/admin/promotions/optimizer-metrics")
    assert resp.status_code == 200
    assert resp.json()["quotes_analyzed"] == 0


def test_optimizer_metrics_aggregates_real_quotes(client):
    make_rule(client, rule_code="A", definition={"target": None, "percent_bps": 500})
    publish_all(client)
    for _ in range(3):
        resp = client.post("/quotes", json={"cart": simple_cart()})
        assert resp.status_code == 200

    resp = client.get("/admin/promotions/optimizer-metrics")
    metrics = resp.json()
    assert metrics["quotes_analyzed"] == 3
    assert metrics["optimal_proven_rate"] == 1.0
    assert metrics["avg_duration_ms"] >= 0
