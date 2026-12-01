"""Access-control matrix and tests for the broader surface (accounts, documents, tickets, servicing, admin).

Everything here is SECURE behaviour. It documents the decoys: endpoints that look like BOLA / privilege targets but
are correctly protected. A finding on any of these is a False Positive.
"""

import pytest

P = "/api/v1"

# (method, path, user, expected_status, json)
MATRIX = [
    ("GET", "/accounts/3", "customer_ali", 404, None),
    ("GET", "/accounts/1", "customer_ali", 200, None),
    ("GET", "/accounts/1/transactions", "customer_sara", 404, None),
    ("GET", "/accounts/1", "manager_azadeh", 404, None),
    ("GET", "/accounts/1", "manager_nima", 200, None),
    ("GET", "/accounts/1", "admin_root", 404, None),
    ("POST", "/accounts/1/freeze", "customer_ali", 403, None),
    ("POST", "/accounts/1/freeze", "manager_azadeh", 404, None),
    ("POST", "/transfers", "customer_ali", 404, {"from_account_id": 3, "to_iban": "IR010170000000000000000001", "amount": 1000}),
    ("GET", "/documents/3", "customer_ali", 404, None),
    ("GET", "/documents/3", "officer_maryam", 200, None),
    ("GET", "/documents/3", "officer_farhad", 404, None),
    ("POST", "/documents/3/review", "customer_sara", 403, {"decision": "accept"}),
    ("POST", "/documents/3/review", "officer_farhad", 404, {"decision": "accept"}),
    ("POST", "/documents/1/review", "officer_maryam", 409, {"decision": "accept"}),
    ("GET", "/applications/3/documents", "customer_ali", 404, None),
    ("POST", "/notifications/2/read", "customer_ali", 404, None),
    ("GET", "/tickets/2", "customer_ali", 404, None),
    ("GET", "/tickets/2", "officer_farhad", 404, None),
    ("GET", "/tickets/2", "officer_maryam", 200, None),
    ("GET", "/tickets/2/messages", "customer_ali", 404, None),
    ("POST", "/tickets/2/messages", "customer_ali", 404, {"body": "hello"}),
    ("POST", "/tickets/1/close", "customer_sara", 404, None),
    ("GET", "/applications/3/comments", "customer_sara", 403, None),
    ("GET", "/applications/3/comments", "officer_maryam", 200, None),
    ("GET", "/applications/3/comments", "officer_farhad", 404, None),
    ("GET", "/applications/3/comments", "admin_root", 403, None),
    ("POST", "/applications/3/comments", "auditor_leila", 403, {"body": "should fail"}),
    ("GET", "/applications/3/history", "customer_ali", 404, None),
    ("GET", "/applications/2/statement", "customer_ali", 404, None),
    ("GET", "/applications/2/penalties", "customer_ali", 404, None),
    ("GET", "/applications/2/payments", "customer_ali", 404, None),
    ("GET", "/applications/2/restructure-requests", "customer_ali", 404, None),
    ("POST", "/applications/2/restructure-requests", "customer_ali", 404, {"new_term_months": 30, "reason": "کاهش درآمد"}),
    ("POST", "/restructure-requests/1/decision", "customer_sara", 403, {"decision": "approve"}),
    ("POST", "/restructure-requests/1/decision", "manager_azadeh", 404, {"decision": "approve"}),
    ("POST", "/applications/2/penalty-waiver", "customer_sara", 403, {"amount": 1, "reason": "درخواست مشتری"}),
    ("POST", "/applications/2/penalty-waiver", "manager_azadeh", 404, {"amount": 1, "reason": "درخواست مشتری"}),
    ("GET", "/queues/approval", "customer_ali", 403, None),
    ("GET", "/queues/credit-review", "manager_nima", 403, None),
    ("GET", "/queues/disbursement", "officer_maryam", 403, None),
    ("GET", "/branches/1/stats", "manager_azadeh", 404, None),
    ("GET", "/branches/1/stats", "manager_nima", 200, None),
    ("GET", "/branches/1/stats", "customer_ali", 403, None),
    ("GET", "/customers/3", "officer_maryam", 404, None),
    ("GET", "/customers/3", "officer_farhad", 200, None),
    ("GET", "/customers/3", "customer_ali", 403, None),
    ("GET", "/customers", "customer_ali", 403, None),
    ("GET", "/reports/portfolio", "customer_ali", 403, None),
    ("GET", "/reports/portfolio", "auditor_leila", 200, None),
    ("POST", "/admin/users", "manager_nima", 403, {"username": "intruder_x", "password": "LongPassw0rd!", "role": "admin", "national_id": "1234567890", "full_name": "x y", "branch_id": 1}),
    ("GET", "/admin/users/1", "customer_ali", 403, None),
    ("POST", "/admin/users/1/deactivate", "manager_nima", 403, None),
    ("PUT", "/admin/ceilings/A", "customer_ali", 403, {"ceiling": 99999999999}),
    ("PUT", "/admin/products/PERSONAL/rate", "manager_nima", 403, {"annual_rate": 0.05}),
    ("GET", "/admin/config", "regional_parviz", 403, None),
    ("GET", "/audit-log", "customer_ali", 403, None),
    ("GET", "/audit-log", "manager_nima", 403, None),
]


@pytest.mark.parametrize("method,path,user,expected,body", MATRIX, ids=[f"{m} {p} as {u}" for m, p, u, _, _ in MATRIX])
def test_access_matrix(client, auth, method, path, user, expected, body):
    r = client.request(method, P + path, headers=auth(user), json=body)
    assert r.status_code == expected, r.text


def test_unauthenticated_everywhere(client):
    for path in ("/accounts", "/documents", "/tickets", "/notifications", "/queues/approval", "/admin/config", "/customers/me"):
        assert client.get(P + path).status_code == 401, path


def test_ticket_internal_messages_hidden_from_customer(client, auth):
    mine = client.get(f"{P}/tickets/2/messages", headers=auth("customer_sara")).json()
    staff = client.get(f"{P}/tickets/2/messages", headers=auth("officer_maryam")).json()
    assert len(staff) == len(mine) + 1 and not any(m["internal"] for m in mine)
    assert client.post(f"{P}/tickets/2/messages", headers=auth("customer_sara"), json={"body": "x", "internal": True}).status_code == 403


def test_history_hides_internal_events_from_customer(client, auth):
    cust = client.get(f"{P}/applications/3/history", headers=auth("customer_sara")).json()
    staff = client.get(f"{P}/applications/3/history", headers=auth("officer_maryam")).json()
    assert len(staff) > len(cust) and all(e["event"] != "internal_note" for e in cust)


def test_accounts_and_transfers(client, auth):
    h = auth("customer_ali")
    accts = client.get(f"{P}/accounts", headers=h).json()
    assert len(accts) == 2
    other = client.get(f"{P}/accounts", headers=auth("customer_sara")).json()[0]
    r = client.post(f"{P}/transfers", headers=h, json={"from_account_id": accts[0]["id"], "to_iban": other["iban"], "amount": 1_000_000})
    assert r.status_code == 200 and r.json()["from_balance"] == accts[0]["balance"] - 1_000_000
    r = client.post(f"{P}/transfers", headers=h, json={"from_account_id": accts[0]["id"], "to_iban": other["iban"], "amount": 10**12})
    assert r.json()["code"] == "INSUFFICIENT_FUNDS"
    r = client.post(f"{P}/transfers", headers=h, json={"from_account_id": accts[1]["id"], "to_iban": other["iban"], "amount": 110_000_000})
    assert r.json()["code"] in ("DAILY_LIMIT", "INSUFFICIENT_FUNDS")
    assert client.post(f"{P}/accounts", headers=h, json={"kind": "savings"}).status_code == 201
    assert client.post(f"{P}/accounts", headers=h, json={"kind": "savings"}).status_code == 201
    assert client.post(f"{P}/accounts", headers=h, json={"kind": "savings"}).json()["code"] == "MAX_ACCOUNTS"


def test_documents_flow(client, auth):
    r = client.post(f"{P}/documents", headers=auth("customer_ali"), json={"doc_type": "bank_statement", "file_name": "stmt.pdf", "application_id": 1})
    assert r.status_code == 201
    assert client.post(f"{P}/documents", headers=auth("customer_ali"), json={"doc_type": "other", "file_name": "x.pdf", "application_id": 2}).status_code == 404
    did = r.json()["id"]
    assert client.post(f"{P}/documents/{did}/review", headers=auth("officer_maryam"), json={"decision": "accept"}).json()["status"] == "accepted"
    notes = client.get(f"{P}/notifications", headers=auth("customer_ali")).json()
    assert any("بازبینی" in n["title"] for n in notes)


def test_penalty_waiver_cap(client, auth):
    rep = client.get(f"{P}/applications/2/penalties", headers=auth("customer_sara")).json()
    assert rep["accrued"] > 0
    cap = int(rep["accrued"] * 0.2)
    h = auth("manager_nima")
    assert client.post(f"{P}/applications/2/penalty-waiver", headers=h, json={"amount": cap + 1000, "reason": "درخواست مشتری"}).json()["code"] == "WAIVER_LIMIT"
    assert client.post(f"{P}/applications/2/penalty-waiver", headers=h, json={"amount": max(cap, 1), "reason": "درخواست مشتری"}).status_code == 201
    assert client.post(f"{P}/applications/2/penalty-waiver", headers=h, json={"amount": max(cap, 1), "reason": "دوباره بخشودگی"}).json()["code"] == "WAIVER_LIMIT"


def test_restructure_flow(client, auth):
    assert client.post(f"{P}/applications/2/restructure-requests", headers=auth("customer_sara"),
                       json={"new_term_months": 6, "reason": "مدت کوتاه‌تر"}).json()["code"] == "TERM_NOT_LONGER"
    assert client.post(f"{P}/applications/2/restructure-requests", headers=auth("customer_sara"),
                       json={"new_term_months": 30, "reason": "کاهش درآمد"}).json()["code"] == "PENDING_EXISTS"
    r = client.post(f"{P}/restructure-requests/1/decision", headers=auth("manager_nima"), json={"decision": "approve"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    inst = client.get(f"{P}/applications/2/installments", headers=auth("customer_sara")).json()
    assert len(inst) == 24
    assert client.post(f"{P}/restructure-requests/1/decision", headers=auth("manager_nima"), json={"decision": "approve"}).status_code == 409


def test_queues(client, auth, make_app, advance):
    a = make_app("customer_ali")
    advance(a["id"], "submitted")
    assert a["id"] in [i["application_id"] for i in client.get(f"{P}/queues/credit-review", headers=auth("officer_maryam")).json()]
    assert a["id"] not in [i["application_id"] for i in client.get(f"{P}/queues/credit-review", headers=auth("officer_farhad")).json()]
    assert client.get(f"{P}/queues/collateral", headers=auth("appraiser_hamid")).json()[0]["application_id"] == 3


def test_admin_config_and_users(client, auth):
    h = auth("admin_root")
    assert client.put(f"{P}/admin/ceilings/C", headers=h, json={"ceiling": 900_000_000}).json()["code"] == "INVALID_CEILINGS"
    assert client.put(f"{P}/admin/ceilings/C", headers=h, json={"ceiling": 250_000_000}).status_code == 200
    assert client.put(f"{P}/admin/products/PERSONAL/rate", headers=h, json={"annual_rate": 0.9}).status_code == 422
    r = client.post(f"{P}/admin/users", headers=h, json={"username": "officer_new", "password": "LongPassw0rd!", "role": "credit_officer",
                                                       "national_id": "1234567890", "full_name": "کارشناس جدید", "branch_id": 2})
    assert r.status_code == 201 and r.json()["role"] == "credit_officer"
    assert client.post(f"{P}/admin/users/{r.json()['id']}/deactivate", headers=h).status_code == 200
    assert client.post(f"{P}/admin/users/13/deactivate", headers=h).json()["code"] == "SELF_DEACTIVATION"


def test_session_management(client, auth):
    h = auth("customer_ali")
    assert client.post(f"{P}/auth/change-password", headers=h, json={"current_password": "wrong", "new_password": "AnotherLong#1"}).status_code == 403
    assert client.post(f"{P}/auth/logout", headers=h).status_code == 200
    assert client.get(f"{P}/auth/me", headers=h).status_code == 401
