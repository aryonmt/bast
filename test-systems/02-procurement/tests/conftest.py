"""Shared fixtures and helpers for the procurement service tests.

A seeded template database is built once per session; every test works on its own copy.
"""

from __future__ import annotations

import os
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

API = "/api/v1"

# Seeded identifiers (BUILD_SPEC section 6).
USER = {
    "admin_root": 1, "requester_ali": 2, "requester_reza": 3, "requester_sara": 4, "requester_nima": 5,
    "requester_golnar": 6, "manager_farzad": 7, "manager_parisa": 8, "manager_kaveh": 9, "manager_mehrdad": 10,
    "officer_hamid": 11, "officer_yasaman": 12, "pmanager_roya": 13, "keeper_babak": 14, "ap_mojtaba": 15,
    "finance_shirin": 16, "vendor_arman": 17, "vendor_nazanin": 18, "vendor_kian": 19, "auditor_mina": 20,
}
DEPT = {"PRD": 1, "ITD": 2, "ADM": 3, "QLT": 4}
BUDGET = {"PRD": 1, "ITD": 2, "ADM": 3, "QLT": 4}
VND = {"VND-001": 1, "VND-002": 2, "VND-003": 3, "VND-004": 4, "VND-005": 5, "VND-006": 6}
VENDOR_USER = {1: "vendor_arman", 2: "vendor_nazanin", 3: "vendor_kian"}
REQ = {
    "draft_ali": 1, "submitted_reza": 2, "dept_approved_sara": 3, "rejected_nima": 4, "ordered_ali": 5,
    "ordered_sara": 6, "closed_nima": 7, "sourcing_golnar": 8, "dept_approved_reza": 9,
}
REQ_LINE = {"req1_first": 1, "req5_first": 10, "req5_second": 11}
RFQ = {"req5_awarded": 1, "req8_open": 2, "req6_awarded": 3, "req7_awarded": 4}
BID = {"rfq2_vnd001": 4, "rfq2_vnd003": 5}
PO = {"issued": 1, "partially_received": 2, "closed": 3}
PO_LINE = {"po1_first": 1, "po1_second": 2, "po2_first": 3, "po2_second": 4, "po2_third": 5}
GR = {"po2_partial": 1, "po3_full": 2}
GR_LINE = {"gr1_first": 1, "gr2_first": 4}
INV = {"paid_po3": 1, "registered_po2": 2}
PAY = {"executed": 1}
ATT = {"confidential_req5": 1, "internal_req2": 2, "vendor3_doc": 3}
DELEGATION = {"farzad_to_reza": 1}

IDS = {
    "USER": USER, "DEPT": DEPT, "BUDGET": BUDGET, "VND": VND, "REQ": REQ, "REQ_LINE": REQ_LINE, "RFQ": RFQ,
    "BID": BID, "PO": PO, "PO_LINE": PO_LINE, "GR": GR, "GR_LINE": GR_LINE, "INV": INV, "PAY": PAY,
    "ATT": ATT, "DELEGATION": DELEGATION,
}


def password_for(username: str) -> str:
    return os.environ.get(f"PROCSVC_PW_{username.upper()}", f"Test#{username}2026")


def _url(path: str) -> str:
    if path.startswith(API) or path.startswith("/health") or path.startswith("/openapi"):
        return path
    return API + path


def login(client, username: str) -> dict[str, str]:
    cache = client.__dict__.setdefault("_token_cache", {})
    if username not in cache:
        resp = client.post(_url("/auth/login"), json={"username": username, "password": password_for(username)})
        assert resp.status_code == 200, (username, resp.status_code, resp.text)
        cache[username] = resp.json()["access_token"]
    return {"Authorization": f"Bearer {cache[username]}"}


def forget_tokens(client) -> None:
    client.__dict__["_token_cache"] = {}


def req(client, method: str, path: str, user: str | None = None, json=None, params=None):
    headers = login(client, user) if user else {}
    return client.request(method, _url(path), headers=headers, json=json, params=params)


def ok(resp, status: int = 200):
    assert resp.status_code == status, (resp.status_code, resp.text)
    return resp.json()


def expect_error(resp, status: int, code: str) -> None:
    assert resp.status_code == status, (resp.status_code, resp.text)
    assert resp.json().get("code") == code, resp.text


def future_deadline(days: int = 3) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds")


# ---- flow helpers -------------------------------------------------------------------------------


def create_requisition(client, user: str, lines, priority: str = "normal", title: str = "درخواست آزمایشی") -> int:
    """Create a draft requisition with (item_id, quantity, unit_price) lines; return its id."""
    body = {"title": title, "justification": "نیاز عملیاتی واحد", "priority": priority}
    data = ok(req(client, "POST", "/requisitions", user, json=body), 201)
    req_id = data["id"]
    assert data["status"] == "draft"
    for item_id, quantity, price in lines:
        line = {
            "item_id": item_id, "description": f"قلم {item_id}", "quantity": quantity,
            "unit": "عدد", "unit_price_estimate": price,
        }
        ok(req(client, "POST", f"/requisitions/{req_id}/lines", user, json=line), 201)
    return req_id


def submitted_requisition(client, user: str, lines, **kwargs) -> int:
    req_id = create_requisition(client, user, lines, **kwargs)
    data = ok(req(client, "POST", f"/requisitions/{req_id}/submit", user))
    assert data["status"] == "submitted"
    return req_id


def approved_requisition(client, user: str, lines, approver: str = "manager_farzad", **kwargs) -> int:
    req_id = submitted_requisition(client, user, lines, **kwargs)
    data = ok(req(client, "POST", f"/requisitions/{req_id}/approve", approver))
    assert data["status"] == "dept_approved"
    return req_id


def open_rfq(client, req_id: int, vendor_ids=(1, 2, 3)) -> int:
    body = {"requisition_id": req_id, "deadline_at": future_deadline(), "vendor_ids": list(vendor_ids)}
    data = ok(req(client, "POST", "/rfqs", "officer_hamid", json=body), 201)
    assert data["status"] == "open"
    return data["id"]


def submit_bid(client, rfq_id: int, vendor_id: int, price: int) -> int:
    body = {"total_price": price, "validity_days": 30, "delivery_days": 14, "note": "شامل حمل"}
    data = ok(req(client, "POST", f"/portal/rfqs/{rfq_id}/bids", VENDOR_USER[vendor_id], json=body), 201)
    return data["id"]


def award(client, req_id: int, prices: dict[int, int], winner: int) -> tuple[int, dict[int, int]]:
    """Run RFQ, three bids, close and award; return (rfq_id, {vendor_id: bid_id})."""
    rfq_id = open_rfq(client, req_id, vendor_ids=tuple(prices))
    bids = {vendor_id: submit_bid(client, rfq_id, vendor_id, price) for vendor_id, price in prices.items()}
    ok(req(client, "POST", f"/rfqs/{rfq_id}/close", "officer_hamid"))
    data = ok(req(client, "POST", f"/rfqs/{rfq_id}/award", "officer_hamid", json={"bid_id": bids[winner]}))
    assert data["status"] == "awarded"
    return rfq_id, bids


def create_po(client, req_id: int) -> dict:
    return ok(req(client, "POST", "/purchase-orders", "officer_hamid", json={"requisition_id": req_id}), 201)


def issued_po(client, req_id: int) -> dict:
    """Create, submit, approve (one or two levels) and issue a PO for an awarded requisition."""
    po = create_po(client, req_id)
    po_id = po["id"]
    ok(req(client, "POST", f"/purchase-orders/{po_id}/submit", "officer_hamid"))
    ok(req(client, "POST", f"/purchase-orders/{po_id}/approve", "pmanager_roya"))
    if po["total_amount"] > 500_000_000:
        ok(req(client, "POST", f"/purchase-orders/{po_id}/approve", "finance_shirin"))
    data = ok(req(client, "POST", f"/purchase-orders/{po_id}/issue", "officer_hamid"))
    assert data["status"] == "issued"
    return ok(req(client, "GET", f"/purchase-orders/{po_id}", "pmanager_roya"))


# ---- fixtures -------------------------------------------------------------------------------------


@pytest.fixture(scope="session")
def template_db(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("template") / "procurement_template.db"
    previous = os.environ.get("PROCSVC_DB")
    os.environ["PROCSVC_DB"] = str(path)
    try:
        from app import db

        conn = db.connect()
        try:
            db.init_db(conn)
        finally:
            conn.close()
    finally:
        if previous is None:
            os.environ.pop("PROCSVC_DB", None)
        else:
            os.environ["PROCSVC_DB"] = previous
    return path


@pytest.fixture
def client(template_db, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    db_file = tmp_path / "procurement.db"
    shutil.copyfile(template_db, db_file)
    monkeypatch.setenv("PROCSVC_DB", str(db_file))
    monkeypatch.setenv("PROCSVC_TEST_MODE", "1")
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth(client):
    """auth(username) -> Authorization headers, with tokens cached per test."""

    def _auth(username: str) -> dict[str, str]:
        return login(client, username)

    return _auth


@pytest.fixture
def call(client):
    """call(method, path, user=None, json=None, params=None) bound to the test client."""

    def _call(method: str, path: str, user: str | None = None, json=None, params=None):
        return req(client, method, path, user, json=json, params=params)

    return _call
