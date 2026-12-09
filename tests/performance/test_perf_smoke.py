"""Requirement #22 (performance at 30-line carts / 500 rules / 200rps).

This is a smoke test, not the full benchmark - it asserts the hot path
stays fast at the target data shape without making this test suite's
runtime or CI stability depend on a real 200rps sustained load test (see
scripts/benchmark.py for that, with real measured numbers written to
docs/testing_report.md).
"""
import time

from tests.conftest import make_rule, publish_all


def _make_30_line_cart() -> dict:
    return {"lines": [
        {"line_index": i, "sku": f"SKU{i % 10}", "category_id": i % 5,
         "unit_price_minor": 500 + (i * 37) % 2000, "quantity": 1 + (i % 3)}
        for i in range(30)
    ]}


def test_quote_latency_at_30_lines_and_500_rules(client):
    for i in range(500):
        make_rule(
            client,
            rule_code=f"R{i}",
            rule_type="PERCENTAGE",
            definition={"target": {"categories": [i % 5]}, "percent_bps": 100 + (i % 20)},
            priority=i % 10,
            stackable=(i % 2 == 0),
        )
    publish_all(client)

    cart = _make_30_line_cart()

    # Warm the in-process compiled rule set cache (mirrors real hot-path
    # behavior: the first request after a publish compiles once).
    client.post("/quotes/preview", json={"cart": cart})

    durations = []
    for _ in range(30):
        start = time.perf_counter()
        resp = client.post("/quotes/preview", json={"cart": cart})
        durations.append(time.perf_counter() - start)
        assert resp.status_code == 200

    durations.sort()
    p50 = durations[len(durations) // 2]
    p95 = durations[int(len(durations) * 0.95) - 1]

    # Generous bounds for a smoke test on shared CI hardware - the real
    # measured numbers (including under concurrent load) are in
    # docs/testing_report.md via scripts/benchmark.py.
    assert p50 < 0.5, f"p50 quote latency too high: {p50*1000:.1f}ms"
    assert p95 < 1.0, f"p95 quote latency too high: {p95*1000:.1f}ms"
