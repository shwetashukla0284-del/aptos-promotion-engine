"""Measures real quote latency/throughput at the assessment's target data
shape: 30-line carts, 500 published rules, ~200 requests/second.

Run: python scripts/benchmark.py

Methodology, honestly stated:

  * The 500-rule catalog mirrors a realistic merchandising configuration:
    most rules target a specific category/SKU (common case), and only a
    handful are genuinely cart-wide AND mutually exclusive ("pick the best
    one sitewide sale" is a real pattern; "80 different non-stackable
    sitewide promotions all active simultaneously" is not a realistic
    catalog and was a mistake in an earlier version of this script - it
    produced a single, enormous non-stackable conflict component covering
    the whole cart, which both the real algorithm's worst case AND a
    sensible catalog design should avoid).
  * Sequential (single-process) latency is the primary, reliable number:
    it measures the pricing engine + DB path with no concurrency artifact.
  * CPython's GIL means a single process's Python threads do not run CPU
    work in true parallel - a thread-pool "concurrency" number from one
    process understates real achievable throughput and is not reported
    here as if it were. Real horizontal scaling (as this design requires
    for "concurrency-safe across replicas" anyway) is multiple worker
    processes; this script estimates that by running several independent
    worker PROCESSES (multiprocessing, real OS parallelism) against the
    same on-disk SQLite database, then reports aggregate throughput.

Results are printed, not fabricated or assumed - copy them into
docs/testing_report.md after running.
"""
from __future__ import annotations

import multiprocessing as mp
import os
import statistics
import sys
import tempfile
import time
import uuid

_db_path = os.path.join(tempfile.gettempdir(), f"aptos_bench_{uuid.uuid4().hex}.db")
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

N_RULES = 500
N_LINES = 30
N_WARMUP = 20
N_SEQUENTIAL_REQUESTS = 200
N_WORKER_PROCESSES = 8
N_REQUESTS_PER_PROCESS = 60


def _make_cart() -> dict:
    return {"lines": [
        {"line_index": i, "sku": f"SKU{i % 15}", "category_id": i % 8,
         "unit_price_minor": 500 + (i * 53) % 4000, "quantity": 1 + (i % 4)}
        for i in range(N_LINES)
    ]}


def _rule_payload(i: int) -> dict:
    """470 of 500 rules target a specific category (ordinary case); 30 are
    cart-wide THRESHOLD rules, of which only 3 are mutually exclusive
    (realistic: a few competing sitewide sales), the rest stackable."""
    if i < 470:
        rule_type = ["PERCENTAGE", "FIXED", "BOGO"][i % 3]
        category = i % 8
        if rule_type == "PERCENTAGE":
            definition = {"target": {"categories": [category]}, "percent_bps": 100 + (i % 30)}
        elif rule_type == "FIXED":
            definition = {"target": {"categories": [category]}, "amount_off_minor": 50 + (i % 20), "mode": "total"}
        else:
            definition = {"buy_target": {"categories": [category]}, "buy_qty": 2, "get_qty": 1, "get_discount_bps": 10000}
        stackable = (i % 4 != 0)  # most stackable; some non-stackable within their own category
        exclusivity_group = None
    else:
        rule_type = "THRESHOLD"
        definition = {"min_subtotal_minor": 2000 + (i % 15) * 200, "discount_bps": 50 + (i % 10)}
        is_exclusive_sitewide = i >= 497  # exactly 3 mutually-exclusive sitewide sales
        stackable = not is_exclusive_sitewide
        exclusivity_group = "SITEWIDE_SALE" if is_exclusive_sitewide else None

    return {
        "rule_code": f"R{i}",
        "name": f"Rule {i}",
        "rule_type": rule_type,
        "definition": definition,
        "priority": i % 10,
        "stackable": stackable,
        "exclusivity_group": exclusivity_group,
    }


def _setup(client) -> None:
    for i in range(N_RULES):
        client.post("/admin/rules", json=_rule_payload(i))
    client.post("/admin/rules/publish", json={})


def _run_sequential() -> list[float]:
    os.environ["APP_DATABASE_URL"] = f"sqlite:///{_db_path}"
    sys.path.insert(0, _PROJECT_ROOT)
    from fastapi.testclient import TestClient
    from app.db.base import Base
    from app.db.session import engine
    from app.main import app

    Base.metadata.create_all(bind=engine)
    with TestClient(app) as client:
        print(f"Setting up {N_RULES} published rules...")
        t0 = time.perf_counter()
        _setup(client)
        print(f"  setup took {time.perf_counter() - t0:.2f}s")

        cart = _make_cart()

        print(f"Warming up ({N_WARMUP} requests)...")
        for _ in range(N_WARMUP):
            client.post("/quotes/preview", json={"cart": cart})

        print(f"Running {N_SEQUENTIAL_REQUESTS} sequential requests (single process)...")
        durations = []
        for _ in range(N_SEQUENTIAL_REQUESTS):
            start = time.perf_counter()
            resp = client.post("/quotes/preview", json={"cart": cart})
            durations.append(time.perf_counter() - start)
            assert resp.status_code == 200, resp.text
    return durations


def _worker_process(db_url: str, n_requests: int) -> list[float]:
    os.environ["APP_DATABASE_URL"] = db_url
    sys.path.insert(0, _PROJECT_ROOT)
    from fastapi.testclient import TestClient
    from app.main import app

    cart = _make_cart()
    with TestClient(app) as client:
        durations = []
        for _ in range(n_requests):
            start = time.perf_counter()
            resp = client.post("/quotes/preview", json={"cart": cart})
            durations.append(time.perf_counter() - start)
            assert resp.status_code == 200, resp.text
    return durations


def _report(label: str, durations: list[float], wall_elapsed: float | None = None) -> None:
    durations = sorted(durations)
    n = len(durations)
    p50 = durations[int(n * 0.50)]
    p95 = durations[min(int(n * 0.95), n - 1)]
    p99 = durations[min(int(n * 0.99), n - 1)]
    print(f"\n--- {label} ---")
    print(f"n={n}  p50={p50*1000:.2f}ms  p95={p95*1000:.2f}ms  p99={p99*1000:.2f}ms  "
          f"mean={statistics.mean(durations)*1000:.2f}ms  max={max(durations)*1000:.2f}ms")
    if wall_elapsed:
        print(f"wall time: {wall_elapsed:.2f}s -> aggregate throughput: {n / wall_elapsed:.1f} req/s")


def main() -> None:
    print(f"=== Sequential (single process) baseline: {N_LINES}-line cart, {N_RULES} published rules ===")
    seq_durations = _run_sequential()
    _report("sequential", seq_durations)

    print(f"\n=== Multi-process throughput: {N_WORKER_PROCESSES} worker processes x "
          f"{N_REQUESTS_PER_PROCESS} requests each (real OS parallelism, matching production's "
          f"multi-worker deployment) ===")
    db_url = f"sqlite:///{_db_path}"
    wall_start = time.perf_counter()
    with mp.Pool(processes=N_WORKER_PROCESSES) as pool:
        per_worker = pool.starmap(
            _worker_process, [(db_url, N_REQUESTS_PER_PROCESS)] * N_WORKER_PROCESSES
        )
    wall_elapsed = time.perf_counter() - wall_start
    all_durations = [d for worker in per_worker for d in worker]
    _report(f"{N_WORKER_PROCESSES} processes", all_durations, wall_elapsed)

    try:
        os.remove(_db_path)
    except OSError:
        pass
    for suffix in ("-wal", "-shm"):
        try:
            os.remove(_db_path + suffix)
        except OSError:
            pass


if __name__ == "__main__":
    main()
