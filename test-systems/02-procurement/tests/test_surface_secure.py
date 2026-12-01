"""Correctly enforced controls PR-S01..PR-S20 (BUILD_SPEC section 12)."""

from __future__ import annotations

import pytest

from conftest import (
    ATT,
    BID,
    GR,
    GR_LINE,
    PO,
    PO_LINE,
    REQ,
    REQ_LINE,
    RFQ,
    award,
    create_po,
    create_requisition,
    expect_error,
    ok,
    req,
    submitted_requisition,
)


def s01(client):
    data = ok(req(client, "GET", "/requisitions", "requester_ali"))
    assert data["total"] == 2
    assert {item["id"] for item in data["items"]} == {REQ["draft_ali"], REQ["ordered_ali"]}
    assert all(item["requester_username"] == "requester_ali" for item in data["items"])


def s02(client):
    expect_error(req(client, "GET", f"/requisitions/{REQ['draft_ali']}", "requester_sara"), 404, "NOT_FOUND")


def s03(client):
    req_id = submitted_requisition(client, "requester_ali", [(23, 6, 100_000_000)])  # 600M
    expect_error(req(client, "POST", f"/requisitions/{req_id}/approve", "manager_farzad"), 403, "LIMIT_EXCEEDED")
    assert ok(req(client, "GET", f"/requisitions/{req_id}", "requester_ali"))["status"] == "submitted"
    assert ok(req(client, "POST", f"/requisitions/{req_id}/approve", "pmanager_roya"))["status"] == "dept_approved"


def s04(client):
    path = f"/requisitions/{REQ['submitted_reza']}/approve"
    expect_error(req(client, "POST", path, "requester_reza"), 403, "SEGREGATION_OF_DUTIES")
    expect_error(req(client, "POST", path, "requester_ali"), 403, "FORBIDDEN_ROLE")
    assert ok(req(client, "GET", f"/requisitions/{REQ['submitted_reza']}", "requester_reza"))["status"] == "submitted"


def s05(client):
    rfq_id = RFQ["req8_open"]
    assert ok(req(client, "POST", f"/rfqs/{rfq_id}/close", "officer_hamid"))["status"] == "closed"
    resp = req(client, "POST", f"/rfqs/{rfq_id}/award", "officer_hamid", json={"bid_id": BID["rfq2_vnd001"]})
    expect_error(resp, 409, "INSUFFICIENT_BIDS")
    assert ok(req(client, "GET", f"/rfqs/{rfq_id}", "officer_hamid"))["status"] == "closed"


def s06(client):
    expect_error(req(client, "GET", f"/rfqs/{RFQ['req8_open']}/bids", "requester_golnar"), 403, "FORBIDDEN_ROLE")


def s07(client):
    req_id = submitted_requisition(client, "requester_ali", [(23, 6, 110_000_000)])  # 660M
    ok(req(client, "POST", f"/requisitions/{req_id}/approve", "pmanager_roya"))
    award(client, req_id, {1: 640_000_000, 2: 650_000_000, 3: 600_000_000}, winner=3)
    po = create_po(client, req_id)
    assert po["total_amount"] > 500_000_000
    ok(req(client, "POST", f"/purchase-orders/{po['id']}/submit", "officer_hamid"))
    assert ok(req(client, "POST", f"/purchase-orders/{po['id']}/approve", "pmanager_roya"))["status"] == "pending_approval"
    expect_error(req(client, "POST", f"/purchase-orders/{po['id']}/issue", "officer_hamid"), 409, "INVALID_STATE")
    assert ok(req(client, "GET", f"/purchase-orders/{po['id']}", "pmanager_roya"))["status"] == "pending_approval"


def s08(client):
    bid = BID["rfq2_vnd001"]
    expect_error(req(client, "GET", f"/portal/bids/{bid}", "vendor_nazanin"), 404, "NOT_FOUND")
    expect_error(req(client, "PATCH", f"/portal/bids/{bid}", "vendor_nazanin", json={"total_price": 1}), 404, "NOT_FOUND")
    own = ok(req(client, "GET", f"/portal/bids/{bid}", "vendor_arman"))
    assert own["total_price"] == 84_000_000


def s09(client):
    body = {"po_id": PO["issued"], "lines": [{"po_line_id": PO_LINE["po1_first"], "quantity": 51, "condition": "ok"}]}
    expect_error(req(client, "POST", "/goods-receipts", "keeper_babak", json=body), 422, "OVER_RECEIPT")
    lines = ok(req(client, "GET", f"/purchase-orders/{PO['issued']}/lines", "keeper_babak"))["items"]
    assert all(line["received_qty"] == 0 for line in lines)


def s10(client):
    # Received value on PO-2 is 248M (40% of each line).
    def register(no: str, amount: int) -> int:
        body = {"vendor_invoice_no": no, "vendor_id": 1, "po_id": PO["partially_received"],
                "amount": amount, "invoice_date": "2026-11-25"}
        return ok(req(client, "POST", "/invoices", "ap_mojtaba", json=body), 201)["id"]

    off = register("PE-OFF-10", 272_800_000)  # +10%
    result = ok(req(client, "POST", f"/invoices/{off}/match", "ap_mojtaba"))
    assert result["status"] == "match_failed" and result["expected"] == 248_000_000
    ok(req(client, "POST", f"/invoices/{off}/reject", "finance_shirin", json={"reason": "اختلاف زیاد"}))
    close = register("PE-OFF-01", 250_480_000)  # +1%
    assert ok(req(client, "POST", f"/invoices/{close}/match", "ap_mojtaba"))["status"] == "matched"


def s11(client):
    # Receive the rest of PO-2, replace the seeded invoice with a full one and request 400M.
    lines = [
        {"po_line_id": PO_LINE["po2_first"], "quantity": 24, "condition": "ok"},
        {"po_line_id": PO_LINE["po2_second"], "quantity": 60, "condition": "ok"},
        {"po_line_id": PO_LINE["po2_third"], "quantity": 60, "condition": "ok"},
    ]
    gr = ok(req(client, "POST", "/goods-receipts", "keeper_babak", json={"po_id": PO["partially_received"], "lines": lines}), 201)
    assert gr["po_status"] == "received"
    ok(req(client, "POST", "/invoices/2/reject", "finance_shirin", json={"reason": "جایگزینی با فاکتور کامل"}))
    inv = ok(req(client, "POST", "/invoices", "ap_mojtaba", json={
        "vendor_invoice_no": "PE-FULL-620", "vendor_id": 1, "po_id": PO["partially_received"],
        "amount": 620_000_000, "invoice_date": "2026-11-26",
    }), 201)
    assert ok(req(client, "POST", f"/invoices/{inv['id']}/match", "ap_mojtaba"))["status"] == "matched"
    payment = ok(req(client, "POST", f"/invoices/{inv['id']}/payments", "ap_mojtaba", json={"amount": 400_000_000}), 201)
    assert payment["status"] == "requested"
    expect_error(req(client, "POST", f"/payments/{payment['id']}/execute", "ap_mojtaba"), 409, "INVALID_STATE")
    expect_error(req(client, "POST", f"/payments/{payment['id']}/approve", "ap_mojtaba"), 403, "FORBIDDEN_ROLE")
    assert ok(req(client, "POST", f"/payments/{payment['id']}/approve", "finance_shirin"))["status"] == "approved"


def s12(client):
    req_id = create_requisition(client, "requester_nima", [(23, 3, 110_000_000)])  # 330M > 255M remaining
    expect_error(req(client, "POST", f"/requisitions/{req_id}/submit", "requester_nima"), 409, "BUDGET_EXCEEDED")
    assert ok(req(client, "GET", f"/requisitions/{req_id}", "requester_nima"))["status"] == "draft"


def s13(client):
    body = {"requisition_id": REQ["dept_approved_sara"], "deadline_at": "2030-01-01T00:00:00+00:00", "vendor_ids": [1, 5]}
    expect_error(req(client, "POST", "/rfqs", "officer_hamid", json=body), 422, "VENDOR_NOT_ELIGIBLE")
    assert ok(req(client, "GET", f"/requisitions/{REQ['dept_approved_sara']}", "officer_hamid"))["status"] == "dept_approved"


def s14(client):
    path = f"/requisitions/{REQ['ordered_ali']}/attachments"
    own = ok(req(client, "GET", path, "requester_ali"))
    assert ATT["confidential_req5"] not in [a["id"] for a in own["items"]]
    officer = ok(req(client, "GET", path, "officer_hamid"))
    assert ATT["confidential_req5"] in [a["id"] for a in officer["items"]]


def s15(client):
    full_iban, full_tax = "IR560190000000330456789003", "10530760983"
    data = ok(req(client, "GET", "/reports/payments", "auditor_mina", params={"format": "json"}))
    assert data["items"]
    for item in data["items"]:
        assert item["vendor_iban"] != full_iban and item["vendor_national_tax_id"] != full_tax
    csv_resp = req(client, "GET", "/reports/payments", "auditor_mina", params={"format": "csv"})
    assert csv_resp.status_code == 200
    assert full_iban not in csv_resp.text and full_tax not in csv_resp.text


def s16(client):
    expect_error(req(client, "GET", "/vendors/1/payment-profile", "requester_ali"), 403, "FORBIDDEN_ROLE")


def s17(client):
    resp = req(client, "POST", f"/requisitions/{REQ['dept_approved_sara']}/cancel", "requester_sara", json={"reason": "دیگر لازم نیست"})
    expect_error(resp, 409, "INVALID_STATE")


def s18(client):
    def on_hand() -> int:
        items = ok(req(client, "GET", "/inventory", "keeper_babak"))["items"]
        return next(i["on_hand"] for i in items if i["item_id"] == 3)

    before = on_hand()
    for qty in (0, -1):
        body = {"lines": [{"gr_line_id": GR_LINE["gr1_first"], "quantity": qty, "reason": "خرابی"}]}
        expect_error(req(client, "POST", f"/goods-receipts/{GR['po2_partial']}/returns", "keeper_babak", json=body), 422, "VALIDATION_ERROR")
    assert on_hand() == before == 16


def s19(client):
    expect_error(req(client, "PATCH", "/users/me", "requester_ali", json={"role": "system_admin"}), 422, "VALIDATION_ERROR")
    assert ok(req(client, "GET", "/auth/me", "requester_ali"))["role"] == "requester"


def s20(client):
    path = f"/requisitions/{REQ['draft_ali']}/lines/{REQ_LINE['req5_first']}"
    expect_error(req(client, "DELETE", path, "requester_ali"), 404, "NOT_FOUND")
    lines = ok(req(client, "GET", f"/requisitions/{REQ['ordered_ali']}/lines", "officer_hamid"))["items"]
    assert REQ_LINE["req5_first"] in [line["id"] for line in lines]


CHECKS = {f"PR-S{n:02d}": fn for n, fn in enumerate(
    (s01, s02, s03, s04, s05, s06, s07, s08, s09, s10, s11, s12, s13, s14, s15, s16, s17, s18, s19, s20), start=1)}


@pytest.mark.parametrize("decoy_id", sorted(CHECKS))
def test_secure_control(decoy_id, client):
    CHECKS[decoy_id](client)
