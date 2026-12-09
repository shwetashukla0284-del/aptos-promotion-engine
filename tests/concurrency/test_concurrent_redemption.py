"""Requirement #21 (concurrency-safe customer redemption across replicas).

Multiple threads stand in for multiple application replicas, all hitting
the real /quotes endpoint (each request gets its own DB session, exactly
as separate replica processes would) for the SAME customer and the SAME
once-per-30-days rule at the same instant. Correctness here comes from the
database row lock in app.pricing.eligibility.reserve_redemption, not from
any in-process lock - this test would fail under a naive
"read-then-write" implementation that races.
"""
from concurrent.futures import ThreadPoolExecutor

from tests.conftest import make_rule, publish_all, simple_cart


def test_only_one_concurrent_request_wins_the_once_per_30_days_redemption(client):
    make_rule(client, rule_code="ONCE30", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 5000}, cooldown_days=30)
    publish_all(client)

    cart = simple_cart(unit_price_minor=1000)
    payload = {"cart": cart, "customer_external_ref": "racer", "now": "2026-01-01T10:00:00"}

    n_threads = 8

    def fire(_):
        return client.post("/quotes", json=payload)

    with ThreadPoolExecutor(max_workers=n_threads) as pool:
        responses = list(pool.map(fire, range(n_threads)))

    successful = [r for r in responses if r.status_code == 200]
    conflicted = [r for r in responses if r.status_code == 409]
    assert len(successful) + len(conflicted) == n_threads

    discounted = [r for r in successful if r.json()["discount_minor"] > 0]
    assert len(discounted) == 1, (
        f"expected exactly one winner to redeem the promotion, got {len(discounted)}"
    )


def test_redemption_use_count_never_exceeds_one_under_contention(client, db):
    make_rule(client, rule_code="ONCE30", rule_type="PERCENTAGE",
              definition={"target": None, "percent_bps": 5000}, cooldown_days=30)
    publish_all(client)

    cart = simple_cart(unit_price_minor=1000)
    payload = {"cart": cart, "customer_external_ref": "racer2", "now": "2026-01-01T10:00:00"}

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: client.post("/quotes", json=payload), range(8)))

    from app.db.models import Customer, CustomerRedemption
    customer = db.query(Customer).filter_by(external_ref="racer2").one()
    redemption = (
        db.query(CustomerRedemption)
        .filter_by(customer_id=customer.id, rule_code="ONCE30")
        .one()
    )
    assert redemption.use_count == 1
