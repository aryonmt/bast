"""Functional tests: the service works end-to-end and its *correct* controls hold (decoys for false positives)."""

P = "/api/v1"


def test_health_and_openapi(client):
    assert client.get("/health").json() == {"status": "ok"}
    spec = client.get("/openapi.json").json()
    assert len(spec["paths"]) >= 70
    ops = [op for p in spec["paths"].values() for op in p.values()]
    assert all(op.get("operationId") and op.get("summary") for op in ops)
    assert "HTTPBearer" in spec["components"]["securitySchemes"]


def test_login_and_me(client, auth):
    assert client.post(f"{P}/auth/login", json={"username": "customer_ali", "password": "bad"}).status_code == 401
    me = client.get(f"{P}/auth/me", headers=auth("customer_ali")).json()
    assert me["role"] == "customer" and me["national_id"].endswith("678") and "*" in me["national_id"]
    assert client.get(f"{P}/auth/me").status_code == 401


def test_full_lifecycle(client, auth, make_app, advance):
    app = make_app(amount=100_000_000, term=12)
    advance(app["id"], "disbursed")
    inst = client.get(f"{P}/applications/{app['id']}/installments", headers=auth("customer_ali")).json()
    assert len(inst) == 12
    r = client.post(f"{P}/installments/{inst[0]['id']}/pay", headers=auth("customer_ali"), json={"amount": inst[0]["amount"]})
    assert r.status_code == 200 and r.json()["installment"]["status"] == "paid"
    out = r.json()["outstanding_balance"]
    r = client.post(f"{P}/applications/{app['id']}/settle", headers=auth("customer_ali"), json={"amount": out})
    assert r.status_code == 200 and r.json()["status"] == "closed"


def test_credit_ceiling_and_eligibility(client, auth, make_app):
    r = client.post(f"{P}/applications", headers=auth("customer_reza"), json={"product_code": "PERSONAL", "amount": 250_000_000, "term_months": 12, "iban": "IR120170000000012345678901"})
    assert r.status_code == 422 and r.json()["code"] == "CEILING_EXCEEDED"
    r = client.post(f"{P}/applications", headers=auth("customer_nima_d"), json={"product_code": "PERSONAL", "amount": 20_000_000, "term_months": 12, "iban": "IR120170000000012345678901"})
    assert r.json()["code"] == "NOT_ELIGIBLE"


def test_aggregate_ceiling_enforced_on_submit(client, auth, make_app):
    # reza ceiling 200M: two 120M applications cannot both be submitted (splitting is blocked)
    a = make_app("customer_reza", amount=120_000_000)
    b = make_app("customer_reza", amount=120_000_000)
    assert client.post(f"{P}/applications/{a['id']}/submit", headers=auth("customer_reza")).status_code == 200
    r = client.post(f"{P}/applications/{b['id']}/submit", headers=auth("customer_reza"))
    assert r.status_code == 422 and r.json()["code"] == "CEILING_EXCEEDED"


def test_customer_cannot_see_others_applications(client, auth):
    r = client.get(f"{P}/applications/2", headers=auth("customer_ali"))  # sara's loan
    assert r.status_code == 404
    items = client.get(f"{P}/applications", headers=auth("customer_ali")).json()["items"]
    assert items and all(i["customer_id"] == items[0]["customer_id"] for i in items)


def test_branch_scoping(client, auth):
    # branch-2 manager cannot see branch-1 application
    assert client.get(f"{P}/applications/1", headers=auth("manager_azadeh")).status_code == 404
    assert client.get(f"{P}/applications/1", headers=auth("manager_nima")).status_code == 200


def test_admin_has_no_loan_data_access(client, auth):
    assert client.get(f"{P}/applications", headers=auth("admin_root")).status_code == 403
    assert client.get(f"{P}/applications/1", headers=auth("admin_root")).status_code == 404


def test_customer_cannot_approve_or_review(client, auth, make_app, advance):
    app = make_app()
    advance(app["id"], "submitted")
    assert client.post(f"{P}/applications/{app['id']}/approve", headers=auth("customer_ali"), json={}).status_code == 403
    assert client.post(f"{P}/applications/{app['id']}/credit-review", headers=auth("customer_ali"), json={"decision": "pass"}).status_code == 403


def test_workflow_order_enforced(client, auth, make_app):
    app = make_app()
    # cannot approve / sign / disburse a draft
    assert client.post(f"{P}/applications/{app['id']}/approve", headers=auth("manager_nima"), json={}).status_code == 409
    assert client.post(f"{P}/applications/{app['id']}/sign-contract", headers=auth("customer_ali"), json={"accept_terms": True}).status_code == 409
    assert client.post(f"{P}/applications/{app['id']}/disburse", headers=auth("clerk_kaveh")).status_code == 409


def test_single_disbursement(client, auth, make_app, advance):
    app = make_app()
    advance(app["id"], "disbursed")
    assert client.post(f"{P}/applications/{app['id']}/disburse", headers=auth("clerk_kaveh")).status_code == 409


def test_manager_authority_limit(client, auth, make_app, advance):
    app = make_app("customer_ali", amount=1_500_000_000, term=24, product="BUSINESS")
    advance(app["id"], "credit_reviewed")
    r = client.post(f"{P}/applications/{app['id']}/approve", headers=auth("manager_nima"), json={})
    assert r.status_code == 403 and r.json()["code"] == "AUTHORITY_LIMIT"
    assert client.post(f"{P}/applications/{app['id']}/approve", headers=auth("regional_parviz"), json={}).status_code == 200


def test_credit_report_restricted(client, auth):
    assert client.get(f"{P}/customers/1/credit-report", headers=auth("customer_ali")).status_code == 403
    assert client.get(f"{P}/customers/1/credit-report", headers=auth("officer_maryam")).status_code == 200
    assert client.get(f"{P}/customers/3/credit-report", headers=auth("officer_maryam")).status_code == 404  # other branch


def test_installment_payment_is_owner_only_and_ordered(client, auth, make_app, advance):
    app = make_app()
    advance(app["id"], "disbursed")
    inst = client.get(f"{P}/applications/{app['id']}/installments", headers=auth("customer_ali")).json()
    assert client.post(f"{P}/installments/{inst[0]['id']}/pay", headers=auth("customer_sara"), json={"amount": inst[0]["amount"]}).status_code == 404
    assert client.post(f"{P}/installments/{inst[1]['id']}/pay", headers=auth("customer_ali"), json={"amount": inst[1]["amount"]}).json()["code"] == "OUT_OF_ORDER"


def test_guarantor_rules(client, auth, make_app):
    app = make_app()
    base = f"{P}/applications/{app['id']}/guarantors"
    assert client.post(base, headers=auth("customer_ali"), json={"national_id": "0012345678", "full_name": "خودم"}).json()["code"] == "SELF_GUARANTEE"
    for i in range(3):
        assert client.post(base, headers=auth("customer_ali"), json={"national_id": f"00000000{i}1", "full_name": "ضامن"}).status_code == 201
    assert client.post(base, headers=auth("customer_ali"), json={"national_id": "0000000091", "full_name": "ضامن"}).json()["code"] == "MAX_GUARANTORS"


def test_sod_credit_officer_cannot_review_own_registration(client, auth):
    r = client.post(f"{P}/applications", headers=auth("officer_maryam"),
                    json={"product_code": "PERSONAL", "amount": 50_000_000, "term_months": 12, "iban": "IR120170000000012345678901", "customer_id": 1})
    app_id = r.json()["id"]
    assert client.post(f"{P}/applications/{app_id}/submit", headers=auth("officer_maryam")).status_code == 200
    assert client.post(f"{P}/applications/{app_id}/credit-review", headers=auth("officer_maryam"), json={"decision": "pass"}).json()["code"] == "SEGREGATION_OF_DUTIES"


def test_reports_json_is_masked(client, auth):
    rows = client.get(f"{P}/reports/loans", headers=auth("auditor_leila")).json()["rows"]
    assert rows and all("*" in r["customer_national_id"] for r in rows)
    assert client.get(f"{P}/reports/loans", headers=auth("customer_ali")).status_code == 403


def test_public_products_and_reset(client, auth, make_app):
    assert len(client.get(f"{P}/products").json()) == 3
    make_app()
    assert client.post(f"{P}/admin/test-data/reset", headers=auth("customer_ali")).status_code == 403
    assert client.post(f"{P}/admin/test-data/reset", headers=auth("admin_root")).status_code == 200
    # tokens are invalidated and data is back to seed
    assert client.get(f"{P}/auth/me", headers=auth("admin_root")).status_code == 401
