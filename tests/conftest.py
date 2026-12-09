"""Test-wide fixtures. The APP_DATABASE_URL env var MUST be set before any
`app.*` module is imported, since app.db.session builds the engine at
import time from app.config.settings - so this happens at module load,
before the `import app...` lines below."""
import os
import tempfile
import uuid

_db_path = os.path.join(tempfile.gettempdir(), f"aptos_test_{uuid.uuid4().hex}.db")
os.environ["APP_DATABASE_URL"] = f"sqlite:///{_db_path}"

import pytest
from fastapi.testclient import TestClient

from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.main import app
from app.pricing.engine import invalidate_rule_cache


@pytest.fixture()
def db():
    Base.metadata.create_all(bind=engine)
    invalidate_rule_cache()
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        invalidate_rule_cache()


@pytest.fixture()
def client(db):
    with TestClient(app) as c:
        yield c


def make_rule(client: TestClient, **overrides) -> dict:
    payload = {
        "rule_code": "RULE_DEFAULT",
        "name": "Default rule",
        "rule_type": "PERCENTAGE",
        "definition": {"target": None, "percent_bps": 1000},
        "priority": 0,
        "exclusivity_group": None,
        "stackable": True,
    }
    payload.update(overrides)
    resp = client.post("/admin/rules", json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def publish_all(client: TestClient, rule_codes: list[str] | None = None) -> dict:
    resp = client.post("/admin/rules/publish", json={"rule_codes": rule_codes})
    assert resp.status_code == 200, resp.text
    return resp.json()


def simple_cart(*, sku="SKU1", category_id=1, unit_price_minor=1000, quantity=1, line_index=0) -> dict:
    return {"lines": [{
        "line_index": line_index,
        "sku": sku,
        "category_id": category_id,
        "unit_price_minor": unit_price_minor,
        "quantity": quantity,
    }]}
