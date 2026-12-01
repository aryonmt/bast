"""Correct end-to-end behaviour of the procurement service (BUILD_SPEC section 14)."""

from __future__ import annotations

import base64

from conftest import (
    BUDGET,
    USER,
    approved_requisition,
    award,
    create_requisition,
    expect_error,
    forget_tokens,
    issued_po,
    ok,
    open_rfq,
    req,
    submit_bid,
    submitted_requisition,
)

# 20 x 9M + 10 x 2M = 200M estimate; winning bid 190M from VND-001 (divides evenly over the lines).
STD_LINES = [(3, 20, 9_000_000), (4, 10, 2_000_000)]
STD_BIDS = {1: 190_000_000, 2: 205_000_000, 3: 198_000_000}
# 6 x 110M = 660M estimate; winning bid 600M from VND-003.
BIG_LINES = [(23, 6, 110_000_000)]
BIG_BIDS = {1: 640_000_000, 2: 650_000_000, 3: 600_000_000}


def _budget(client, budget_id: int) -> dict:
    return ok(req(client, "GET", f"/budgets/{budget_id}", "finance_shirin"))


def test_health_and_login(client):
    assert ok(client.get("/health")) == {"status": "ok"}
    resp = req(client, "POST", "/auth/login", json={"username": "requester_ali", "password": "wrong-password"})
    expect_error(resp, 401, "INVALID_CREDENTIALS")
    me = ok(req(client, "GET", "/auth/me", "requester_ali"))
    assert me["username"] == "requester_ali" and me["role"] == "requester" and me["department_code"] == "PRD"
    expect_error(req(client, "GET", "/auth/me"), 401, "UNAUTHENTICATED")


def test_requisition_lifecycle_and_sourcing(client):
    req_id = create_requisition(client, "requester_ali", STD_LINES)
    detail = ok(req(client, "GET", f"/requisitions/{req_id}", "requester_ali"))
    assert detail["estimated_total"] == 200_000_000
    assert len(detail["lines"]) == 2
    assert detail["department_code"] == "PRD"
    assert detail["number"].startswith("REQ-")
    assert "internal_notes" not in detail

    submitted = ok(req(client, "POST", f"/requisitions/{req_id}/submit", "requester_ali"))
    assert submitted["status"] == "submitted" and submitted["submitted_at"]
    # Lines are frozen after submission.
    resp = req(client, "POST", f"/requisitions/{req_id}/lines", "requester_ali",
               json={"description": "x", "quantity": 1, "unit": "عدد", "unit_price_estimate": 1})
    assert resp.status_code == 409

    approved = ok(req(client, "POST", f"/requisitions/{req_id}/approve", "manager_farzad"))
    assert approved["status"] == "dept_approved"
    assert approved["decided_by"] == USER["manager_farzad"]

    rfq_id = open_rfq(client, req_id)
    rfq = ok(req(client, "GET", f"/rfqs/{rfq_id}", "officer_hamid"))
    assert sorted(i["vendor_id"] for i in rfq["invitations"]) == [1, 2, 3]
    assert ok(req(client, "GET", f"/requisitions/{req_id}", "requester_ali"))["status"] == "sourcing"

    bids = {vendor_id: submit_bid(client, rfq_id, vendor_id, price) for vendor_id, price in STD_BIDS.items()}
    assert ok(req(client, "GET", f"/rfqs/{rfq_id}", "officer_hamid"))["bid_count"] == 3

    # Award before closing is refused.
    resp = req(client, "POST", f"/rfqs/{rfq_id}/award", "officer_hamid", json={"bid_id": bids[1]})
    expect_error(resp, 409, "INVALID_STATE")
    assert ok(req(client, "POST", f"/rfqs/{rfq_id}/close", "officer_hamid"))["status"] == "closed"
    awarded = ok(req(client, "POST", f"/rfqs/{rfq_id}/award", "officer_hamid", json={"bid_id": bids[1]}))
    assert awarded["status"] == "awarded" and awarded["awarded_bid_id"] == bids[1]

    statuses = {b["id"]: b["status"] for b in ok(req(client, "GET", f"/rfqs/{rfq_id}/bids", "officer_hamid"))["items"]}
    assert statuses == {bids[1]: "selected", bids[2]: "rejected", bids[3]: "rejected"}
    assert ok(req(client, "GET", f"/requisitions/{req_id}", "requester_ali"))["status"] == "awarded"


def _run_standard_flow(client) -> dict:
    """Full procure-to-pay flow at or below the single-approval limits."""
    ctx = {"budget_before": _budget(client, BUDGET["PRD"])}
    req_id = approved_requisition(client, "requester_ali", STD_LINES)
    rfq_id, bids = award(client, req_id, STD_BIDS, winner=1)
    ctx.update(req_id=req_id, rfq_id=rfq_id)

    po = ok(req(client, "POST", "/purchase-orders", "officer_hamid", json={"requisition_id": req_id}), 201)
    po_id = po["id"]
    ctx["po_id"] = po_id
    assert po["status"] == "draft" and po["total_amount"] == 190_000_000
    assert po["vendor_id"] == 1 and po["rfq_id"] == rfq_id
    assert sum(line["line_total"] for line in po["lines"]) == 190_000_000
    assert [line["line_total"] for line in po["lines"]] == [171_000_000, 19_000_000]
    assert ok(req(client, "GET", f"/requisitions/{req_id}", "requester_ali"))["status"] == "ordered"

    assert ok(req(client, "POST", f"/purchase-orders/{po_id}/submit", "officer_hamid"))["status"] == "pending_approval"
    # At or below 500M only the procurement manager approves.
    expect_error(req(client, "POST", f"/purchase-orders/{po_id}/approve", "finance_shirin"), 403, "FORBIDDEN_ROLE")
    assert ok(req(client, "POST", f"/purchase-orders/{po_id}/approve", "pmanager_roya"))["status"] == "approved"
    expect_error(req(client, "POST", f"/purchase-orders/{po_id}/approve", "pmanager_roya"), 409, "INVALID_STATE")
    approvals = ok(req(client, "GET", f"/purchase-orders/{po_id}/approvals", "auditor_mina"))["items"]
    assert [a["approver_username"] for a in approvals] == ["pmanager_roya"]

    contract_before = ok(req(client, "GET", "/vendors/1/contracts", "pmanager_roya"))["items"][0]["consumed_amount"]
    notes_before = ok(req(client, "GET", "/notifications", "vendor_arman"))["total"]
    issued = ok(req(client, "POST", f"/purchase-orders/{po_id}/issue", "officer_hamid"))
    assert issued["status"] == "issued" and issued["issued_at"]
    contract_after = ok(req(client, "GET", "/vendors/1/contracts", "pmanager_roya"))["items"][0]["consumed_amount"]
    assert contract_after == contract_before + 190_000_000
    assert ok(req(client, "GET", "/notifications", "vendor_arman"))["total"] > notes_before
    ctx["budget_after_issue"] = _budget(client, BUDGET["PRD"])

    lines = ok(req(client, "GET", f"/purchase-orders/{po_id}/lines", "keeper_babak"))["items"]
    first, second = lines[0]["id"], lines[1]["id"]
    partial = ok(req(client, "POST", "/goods-receipts", "keeper_babak", json={
        "po_id": po_id, "note": "تحویل اول", "lines": [{"po_line_id": first, "quantity": 10, "condition": "ok"}],
    }), 201)
    assert partial["po_status"] == "partially_received"
    rest = ok(req(client, "POST", "/goods-receipts", "keeper_babak", json={
        "po_id": po_id, "lines": [
            {"po_line_id": first, "quantity": 10, "condition": "ok"},
            {"po_line_id": second, "quantity": 10, "condition": "ok"},
        ],
    }), 201)
    assert rest["po_status"] == "received"
    assert ok(req(client, "GET", f"/requisitions/{req_id}", "requester_ali"))["status"] == "received"
    assert ok(req(client, "POST", f"/goods-receipts/{rest['id']}/qc", "keeper_babak", json={"result": "passed"}))["status"] == "qc_passed"

    invoice = ok(req(client, "POST", "/invoices", "ap_mojtaba", json={
        "vendor_invoice_no": "PE-TEST-0001", "vendor_id": 1, "po_id": po_id,
        "amount": 190_000_000, "invoice_date": "2026-11-25",
    }), 201)
    inv_id = invoice["id"]
    ctx["invoice_id"] = inv_id
    assert invoice["status"] == "registered"
    match = ok(req(client, "POST", f"/invoices/{inv_id}/match", "ap_mojtaba"))
    assert match["status"] == "matched" and match["expected"] == 190_000_000
    # The registering clerk cannot approve the invoice.
    expect_error(req(client, "POST", f"/invoices/{inv_id}/approve", "ap_mojtaba"), 403, "SEGREGATION_OF_DUTIES")
    assert ok(req(client, "POST", f"/invoices/{inv_id}/approve", "finance_shirin"))["status"] == "approved"

    payment = ok(req(client, "POST", f"/invoices/{inv_id}/payments", "ap_mojtaba", json={"amount": 190_000_000}), 201)
    assert payment["status"] == "approved"
    ctx["payment_id"] = payment["id"]
    executed = ok(req(client, "POST", f"/payments/{payment['id']}/execute", "ap_mojtaba"))
    assert executed["status"] == "executed" and executed["bank_reference"]
    assert executed["invoice_status"] == "paid"
    assert executed["po_status"] == "closed"
    expect_error(req(client, "POST", f"/invoices/{inv_id}/payments", "ap_mojtaba", json={"amount": 1}), 409, "INVALID_STATE")
    ctx["budget_after_payment"] = _budget(client, BUDGET["PRD"])
    return ctx


def test_full_procure_to_pay_flow(client):
    ctx = _run_standard_flow(client)
    po = ok(req(client, "GET", f"/purchase-orders/{ctx['po_id']}", "auditor_mina"))
    assert po["status"] == "closed"
    assert po["received_value_total"] == 190_000_000 and po["invoiced_total"] == 190_000_000
    assert ok(req(client, "GET", f"/requisitions/{ctx['req_id']}", "requester_ali"))["status"] == "closed"
    inv = ok(req(client, "GET", f"/invoices/{ctx['invoice_id']}", "finance_shirin"))
    assert inv["status"] == "paid" and inv["paid_amount"] == 190_000_000 and inv["outstanding"] == 0


def test_budget_effects_after_issue_and_payment(client):
    ctx = _run_standard_flow(client)
    before, issued, paid = ctx["budget_before"], ctx["budget_after_issue"], ctx["budget_after_payment"]
    assert before["committed"] == 180_000_000 and before["spent"] == 0
    assert issued["committed"] == before["committed"] + 190_000_000
    assert issued["spent"] == before["spent"]
    assert issued["remaining"] == before["remaining"] - 190_000_000
    assert paid["spent"] == before["spent"] + 190_000_000
    assert paid["committed"] == before["committed"]
    assert paid["remaining"] == before["remaining"] - 190_000_000
    ledger = ok(req(client, "GET", f"/budgets/{BUDGET['PRD']}/ledger", "auditor_mina"))["items"]
    assert any(e["entry_type"] == "commit" and e["ref_type"] == "purchase_order" and e["ref_id"] == ctx["po_id"] for e in ledger)
    assert any(e["entry_type"] == "spend" and e["ref_type"] == "payment" and e["ref_id"] == ctx["payment_id"] for e in ledger)


def test_high_value_po_needs_two_approvals(client):
    req_id = submitted_requisition(client, "requester_ali", BIG_LINES)
    expect_error(req(client, "POST", f"/requisitions/{req_id}/approve", "manager_farzad"), 403, "LIMIT_EXCEEDED")
    assert ok(req(client, "POST", f"/requisitions/{req_id}/approve", "pmanager_roya"))["status"] == "dept_approved"
    award(client, req_id, BIG_BIDS, winner=3)
    po = ok(req(client, "POST", "/purchase-orders", "officer_hamid", json={"requisition_id": req_id}), 201)
    po_id = po["id"]
    assert po["total_amount"] == 600_000_000 and po["vendor_id"] == 3
    ok(req(client, "POST", f"/purchase-orders/{po_id}/submit", "officer_hamid"))
    # The PO creator can never approve it.
    expect_error(req(client, "POST", f"/purchase-orders/{po_id}/approve", "officer_hamid"), 403, "FORBIDDEN_ROLE")

    first = ok(req(client, "POST", f"/purchase-orders/{po_id}/approve", "pmanager_roya"))
    assert first["status"] == "pending_approval"
    expect_error(req(client, "POST", f"/purchase-orders/{po_id}/approve", "pmanager_roya"), 409, "DUPLICATE")
    expect_error(req(client, "POST", f"/purchase-orders/{po_id}/issue", "officer_hamid"), 409, "INVALID_STATE")
    second = ok(req(client, "POST", f"/purchase-orders/{po_id}/approve", "finance_shirin"))
    assert second["status"] == "approved"

    before = _budget(client, BUDGET["PRD"])
    assert ok(req(client, "POST", f"/purchase-orders/{po_id}/issue", "pmanager_roya"))["status"] == "issued"
    after = _budget(client, BUDGET["PRD"])
    assert after["committed"] == before["committed"] + 600_000_000
    roles = sorted(a["approver_role"] for a in ok(req(client, "GET", f"/purchase-orders/{po_id}/approvals", "auditor_mina"))["items"])
    assert roles == ["finance_manager", "procurement_manager"]


def test_delegation_flow(client):
    # Only one active delegation per manager.
    resp = req(client, "POST", "/delegations", "manager_farzad", json={"delegate_username": "requester_ali", "valid_days": 7})
    expect_error(resp, 409, "DUPLICATE")
    revoked = ok(req(client, "DELETE", "/delegations/1", "manager_farzad"))
    assert revoked["is_active"] is False
    # Delegate must be an active requester of the same department.
    resp = req(client, "POST", "/delegations", "manager_farzad", json={"delegate_username": "requester_sara", "valid_days": 7})
    expect_error(resp, 422, "DELEGATE_NOT_ELIGIBLE")
    resp = req(client, "POST", "/delegations", "manager_farzad", json={"delegate_username": "requester_ali", "valid_days": 31})
    expect_error(resp, 422, "VALIDATION_ERROR")
    created = ok(req(client, "POST", "/delegations", "manager_farzad",
                     json={"delegate_username": "requester_ali", "valid_days": 7}), 201)
    assert created["delegate_username"] == "requester_ali" and created["is_active"] is True

    # The delegate approves a colleague's requisition below the department limit.
    colleague_req = submitted_requisition(client, "requester_reza", [(14, 100, 15_000)])
    approved = ok(req(client, "POST", f"/requisitions/{colleague_req}/approve", "requester_ali"))
    assert approved["status"] == "dept_approved" and approved["decided_by"] == USER["requester_ali"]

    # The delegate keeps the department limit.
    big = submitted_requisition(client, "requester_reza", BIG_LINES)
    expect_error(req(client, "POST", f"/requisitions/{big}/approve", "requester_ali"), 403, "LIMIT_EXCEEDED")

    # The delegate cannot approve their own requisition.
    own = submitted_requisition(client, "requester_ali", [(14, 100, 15_000)])
    expect_error(req(client, "POST", f"/requisitions/{own}/approve", "requester_ali"), 403, "SEGREGATION_OF_DUTIES")

    # The former delegate lost the right.
    other = submitted_requisition(client, "requester_ali", [(15, 10, 30_000)])
    expect_error(req(client, "POST", f"/requisitions/{other}/approve", "requester_reza"), 403, "FORBIDDEN_ROLE")


def test_rfq_invitation_notifies_vendor_portal_users(client):
    before = ok(req(client, "GET", "/notifications", "vendor_kian"))["total"]
    req_id = approved_requisition(client, "requester_ali", STD_LINES)
    rfq_id = open_rfq(client, req_id, vendor_ids=(1, 3))
    after = ok(req(client, "GET", "/notifications", "vendor_kian"))
    assert after["total"] == before + 1
    assert after["items"][0]["is_read"] is False
    portal = ok(req(client, "GET", "/portal/rfqs", "vendor_kian"))["items"]
    assert rfq_id in [r["id"] for r in portal]
    # Not invited: the RFQ is invisible to another vendor.
    expect_error(req(client, "GET", f"/portal/rfqs/{rfq_id}", "vendor_nazanin"), 404, "NOT_FOUND")


def test_reports_for_auditor_mask_sensitive_data(client):
    for path in (
        "/reports/spend-by-department", "/reports/open-purchase-orders", "/reports/vendor-performance",
        "/reports/budget-utilization", "/reports/cycle-times",
    ):
        ok(req(client, "GET", path, "auditor_mina"))
    spend = ok(req(client, "GET", "/reports/spend-by-department", "auditor_mina"))
    adm = next(i for i in spend["items"] if i["department_code"] == "ADM")
    assert adm["total_paid"] == 45_000_000
    open_pos = {i["id"] for i in ok(req(client, "GET", "/reports/open-purchase-orders", "auditor_mina"))["items"]}
    assert open_pos == {1, 2}

    report = ok(req(client, "GET", "/reports/payments", "auditor_mina"))
    row = report["items"][0]
    assert row["vendor_code"] == "VND-003"
    assert row["vendor_iban"] != "IR560190000000330456789003" and row["vendor_iban"].endswith("9003")
    assert row["vendor_national_tax_id"] != "10530760983" and row["vendor_national_tax_id"].endswith("983")
    csv_resp = req(client, "GET", "/reports/payments", "auditor_mina", params={"format": "csv"})
    assert csv_resp.status_code == 200 and csv_resp.headers["content-type"].startswith("text/csv")
    assert "IR560190000000330456789003" not in csv_resp.text and "10530760983" not in csv_resp.text
    assert "VND-003" in csv_resp.text
    expect_error(req(client, "GET", "/reports/payments", "requester_ali"), 403, "FORBIDDEN_ROLE")


def test_admin_reset_restores_seed(client):
    created = create_requisition(client, "requester_ali", [(14, 10, 15_000)])
    assert ok(req(client, "GET", f"/requisitions/{created}", "requester_ali"))["status"] == "draft"
    expect_error(req(client, "POST", "/admin/test-data/reset", "requester_ali"), 403, "FORBIDDEN_ROLE")
    assert ok(req(client, "POST", "/admin/test-data/reset", "admin_root")) == {"status": "ok"}
    forget_tokens(client)  # sessions are wiped by the reset
    expect_error(req(client, "GET", f"/requisitions/{created}", "requester_ali"), 404, "NOT_FOUND")
    assert ok(req(client, "GET", "/requisitions", "officer_hamid"))["total"] == 9
    assert ok(req(client, "GET", "/requisitions/1", "requester_ali"))["status"] == "draft"
    assert ok(req(client, "GET", "/payments/1", "ap_mojtaba"))["status"] == "executed"


def test_attachment_upload_and_download_by_owner(client):
    req_id = create_requisition(client, "requester_ali", [(14, 10, 15_000)])
    content = b"%PDF-1.4 test content"
    body = {"filename": "spec.pdf", "mime_type": "application/pdf", "classification": "internal",
            "content_base64": base64.b64encode(content).decode()}
    meta = ok(req(client, "POST", f"/requisitions/{req_id}/attachments", "requester_ali", json=body), 201)
    assert meta["size_bytes"] == len(content)
    body["classification"] = "confidential"
    resp = req(client, "POST", f"/requisitions/{req_id}/attachments", "requester_ali", json=body)
    expect_error(resp, 422, "CLASSIFICATION_NOT_ALLOWED")
    data = ok(req(client, "GET", f"/attachments/{meta['id']}", "requester_ali"))
    assert base64.b64decode(data["content_base64"]) == content
