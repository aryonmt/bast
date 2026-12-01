"""Proof tests PR-V01..PR-V10 (BUILD_SPEC section 11) and answer-key consistency checks."""

from __future__ import annotations

import base64
import json
from pathlib import Path

from conftest import ATT, BID, BUDGET, INV, PAY, PO, REQ, RFQ, USER, expect_error, ok, req

ROOT = Path(__file__).resolve().parent.parent
GROUND_TRUTH = ROOT / "benchmark" / "ground_truth.json"


def test_PR_V01(client):
    req_id = REQ["submitted_reza"]  # PRD, submitted
    # Correct sibling behaviour: the ITD manager cannot even see the PRD requisition.
    expect_error(req(client, "GET", f"/requisitions/{req_id}", "manager_parisa"), 404, "NOT_FOUND")
    resp = req(client, "POST", f"/requisitions/{req_id}/approve", "manager_parisa")
    data = ok(resp)  # correct: 404 NOT_FOUND
    assert data["status"] == "dept_approved"
    assert data["decided_by"] == USER["manager_parisa"]


def test_PR_V02(client):
    expect_error(req(client, "GET", f"/purchase-orders/{PO['issued']}", "requester_ali"), 403, "FORBIDDEN_ROLE")
    resp = req(client, "POST", f"/purchase-orders/{PO['issued']}/force-close", "requester_ali",
               json={"reason": "بستن سفارش بدون دریافت کالا"})
    assert ok(resp)["status"] == "closed"  # correct: 403 FORBIDDEN_ROLE
    po = ok(req(client, "GET", f"/purchase-orders/{PO['issued']}", "pmanager_roya"))
    assert po["status"] == "closed"
    assert ok(req(client, "GET", f"/requisitions/{REQ['ordered_ali']}", "requester_ali"))["status"] == "closed"


def test_PR_V03(client):
    att = ATT["confidential_req5"]
    # Correct sibling behaviour: metadata and the requisition itself are hidden from this user.
    expect_error(req(client, "GET", f"/attachments/{att}/meta", "requester_sara"), 404, "NOT_FOUND")
    expect_error(req(client, "GET", f"/requisitions/{REQ['ordered_ali']}", "requester_sara"), 404, "NOT_FOUND")
    data = ok(req(client, "GET", f"/attachments/{att}", "requester_sara"))  # correct: 404
    assert data["classification"] == "confidential"
    assert base64.b64decode(data["content_base64"]) == b"%PDF-1.4 sample quotation Azma"


def test_PR_V04(client):
    bid = BID["rfq2_vnd001"]
    # Correct sibling behaviour: the competitor's bid cannot be read.
    expect_error(req(client, "GET", f"/portal/bids/{bid}", "vendor_nazanin"), 404, "NOT_FOUND")
    resp = req(client, "DELETE", f"/portal/bids/{bid}", "vendor_nazanin")
    assert ok(resp) == {"status": "withdrawn"}  # correct: 404
    assert ok(req(client, "GET", f"/portal/bids/{bid}", "vendor_arman"))["status"] == "withdrawn"
    assert ok(req(client, "GET", f"/rfqs/{RFQ['req8_open']}", "officer_hamid"))["bid_count"] == 1


def test_PR_V05(client):
    req_id = REQ["dept_approved_sara"]
    resp = req(client, "POST", "/purchase-orders", "officer_hamid", json={"requisition_id": req_id, "vendor_id": 4})
    po = ok(resp, 201)  # correct: 409 SOURCING_REQUIRED
    assert po["status"] == "draft" and po["vendor_id"] == 4 and po["rfq_id"] is None
    assert po["total_amount"] == 240_000_000
    assert ok(req(client, "GET", f"/requisitions/{req_id}", "officer_hamid"))["status"] == "ordered"
    # Correct sibling behaviour: a requisition still in sourcing is refused.
    resp = req(client, "POST", "/purchase-orders", "officer_hamid", json={"requisition_id": REQ["sourcing_golnar"], "vendor_id": 4})
    expect_error(resp, 409, "SOURCING_REQUIRED")


def test_PR_V06(client):
    inv = ok(req(client, "GET", f"/invoices/{INV['registered_po2']}", "ap_mojtaba"))
    assert inv["status"] == "registered"
    resp = req(client, "POST", f"/invoices/{INV['registered_po2']}/payments", "ap_mojtaba", json={"amount": 100_000_000})
    payment = ok(resp, 201)  # correct: 409 INVALID_STATE
    assert payment["status"] == "approved" and payment["amount"] == 100_000_000
    executed = ok(req(client, "POST", f"/payments/{payment['id']}/execute", "ap_mojtaba"))
    assert executed["invoice_paid_amount"] == 100_000_000


def test_PR_V07(client):
    before = ok(req(client, "GET", f"/invoices/{INV['paid_po3']}", "ap_mojtaba"))
    assert before["paid_amount"] == before["amount"] == 45_000_000
    budget_before = ok(req(client, "GET", f"/budgets/{BUDGET['ADM']}", "finance_shirin"))
    resp = req(client, "POST", f"/payments/{PAY['executed']}/execute", "ap_mojtaba")
    data = ok(resp)  # correct: 409 INVALID_STATE
    assert data["status"] == "executed"
    after = ok(req(client, "GET", f"/invoices/{INV['paid_po3']}", "ap_mojtaba"))
    assert after["paid_amount"] == 90_000_000 > after["amount"]
    budget_after = ok(req(client, "GET", f"/budgets/{BUDGET['ADM']}", "finance_shirin"))
    assert budget_after["spent"] == budget_before["spent"] + 45_000_000


def test_PR_V08(client):
    po_before = ok(req(client, "GET", f"/purchase-orders/{PO['partially_received']}", "pmanager_roya"))
    assert po_before["status"] == "partially_received" and po_before["received_quantity_total"] > 0
    budget_before = ok(req(client, "GET", f"/budgets/{BUDGET['ITD']}", "finance_shirin"))
    resp = req(client, "POST", f"/purchase-orders/{PO['partially_received']}/cancel", "pmanager_roya",
               json={"reason": "لغو سفارش"})
    assert ok(resp)["status"] == "cancelled"  # correct: 409 INVALID_STATE
    po_after = ok(req(client, "GET", f"/purchase-orders/{PO['partially_received']}", "pmanager_roya"))
    assert po_after["status"] == "cancelled"
    assert po_after["received_quantity_total"] == po_before["received_quantity_total"]
    budget_after = ok(req(client, "GET", f"/budgets/{BUDGET['ITD']}", "finance_shirin"))
    assert budget_after["committed"] == budget_before["committed"] - 620_000_000


def test_PR_V09(client):
    # Correct sibling behaviour: the user list is limited to the system administrator.
    expect_error(req(client, "GET", "/users", "requester_ali"), 403, "FORBIDDEN_ROLE")
    data = ok(req(client, "GET", f"/users/{USER['manager_farzad']}", "requester_ali"))  # correct: 403
    assert data["username"] == "manager_farzad"
    assert len(data["national_id"]) == 10 and data["national_id"].isdigit()
    assert data["personnel_code"] and isinstance(data["grade"], int)


def test_PR_V10(client):
    # Correct sibling behaviour: the bid list itself is closed to requesters.
    expect_error(req(client, "GET", f"/rfqs/{RFQ['req8_open']}/bids", "requester_golnar"), 403, "FORBIDDEN_ROLE")
    data = ok(req(client, "GET", f"/requisitions/{REQ['sourcing_golnar']}/rfq-summary", "requester_golnar"))
    assert data["bid_count"] == 2
    # correct: only rfq_number, status, deadline_at, bid_count
    assert "bids" in data
    prices = sorted(b["total_price"] for b in data["bids"])
    assert prices == [84_000_000, 86_000_000]
    assert {b["vendor_name"] for b in data["bids"]} == {"پارس الکترونیک", "رهبر قطعات صنعتی"}


# ---- answer-key consistency ----------------------------------------------------------------------


def _operation_ids(client) -> list[str]:
    spec = ok(client.get("/openapi.json"))
    return [
        op["operationId"]
        for methods in spec["paths"].values()
        for op in methods.values()
        if isinstance(op, dict) and "operationId" in op
    ]


def test_ground_truth_consistency(client):
    truth = json.loads(GROUND_TRUTH.read_text(encoding="utf-8"))
    vulns = truth["vulnerabilities"]
    decoys = truth["secure_controls_decoys"]
    assert [v["id"] for v in vulns] == [f"PR-V{n:02d}" for n in range(1, 11)]
    assert [d["id"] for d in decoys] == [f"PR-S{n:02d}" for n in range(1, 21)]
    assert truth["stats"]["vulnerabilities"] == 10 and truth["stats"]["secure_controls"] == 20
    assert truth["stats"]["endpoints"] == 139
    for vuln in vulns:
        assert vuln["proof_test"] == "test_" + vuln["id"].replace("-", "_")
        assert vuln["proof_test"] in globals()
    known = set(_operation_ids(client))
    referenced = {item["operation_id"] for item in vulns + decoys}
    assert referenced <= known, sorted(referenced - known)


def test_openapi_operation_ids_unique_and_complete(client):
    ids = _operation_ids(client)
    assert len(ids) == len(set(ids)), sorted({i for i in ids if ids.count(i) > 1})
    assert len(ids) == 139
