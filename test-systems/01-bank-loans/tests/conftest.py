import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LOANSVC_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("LOANSVC_TEST_MODE", "1")
    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture()
def auth(client):
    cache: dict[str, dict] = {}

    def _auth(username: str) -> dict:
        if username not in cache:
            pw = os.environ.get(f"LOANSVC_PW_{username.upper()}", f"Test#{username}2026")
            r = client.post("/api/v1/auth/login", json={"username": username, "password": pw})
            assert r.status_code == 200, r.text
            cache[username] = {"Authorization": f"Bearer {r.json()['access_token']}"}
        return cache[username]

    return _auth


IBAN = "IR120170000000012345678901"


@pytest.fixture()
def make_app(client, auth):
    def _make(user="customer_ali", amount=100_000_000, term=12, product="PERSONAL", **extra):
        r = client.post("/api/v1/applications", headers=auth(user),
                        json={"product_code": product, "amount": amount, "term_months": term, "iban": IBAN, **extra})
        assert r.status_code == 201, r.text
        return r.json()

    return _make


@pytest.fixture()
def advance(client, auth):
    """Walk an application through the legitimate workflow up to `target`."""
    order = ["draft", "submitted", "credit_reviewed", "approved", "contract_signed", "disbursed"]

    def _advance(app_id, target, owner="customer_ali", officer="officer_maryam", manager="manager_nima"):
        step = order.index(target)
        if step >= 1:
            assert client.post(f"/api/v1/applications/{app_id}/submit", headers=auth(owner)).status_code == 200
        if step >= 2:
            r = client.post(f"/api/v1/applications/{app_id}/credit-review", headers=auth(officer), json={"decision": "pass", "notes": "ok"})
            assert r.status_code == 200, r.text
        if step >= 3:
            r = client.post(f"/api/v1/applications/{app_id}/approve", headers=auth(manager), json={})
            assert r.status_code == 200, r.text
        if step >= 4:
            r = client.post(f"/api/v1/applications/{app_id}/sign-contract", headers=auth(owner), json={"accept_terms": True})
            assert r.status_code == 200, r.text
        if step >= 5:
            r = client.post(f"/api/v1/applications/{app_id}/disburse", headers=auth("clerk_kaveh"))
            assert r.status_code == 200, r.text

    return _advance
