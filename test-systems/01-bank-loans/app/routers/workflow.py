"""Approval workflow: credit review, approval, contract signing, disbursement."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter

from .. import db, schemas
from ..deps import Conn, Row, audit, can_view, err, get_app, load_visible, require_roles

ERRS = {401: {"model": schemas.ErrorBody}, 403: {"model": schemas.ErrorBody}, 404: {"model": schemas.ErrorBody},
        409: {"model": schemas.ErrorBody}, 422: {"model": schemas.ErrorBody}}

router = APIRouter(prefix="/api/v1", tags=["workflow"])


def _detail(r: Row) -> schemas.ApplicationDetail:
    return schemas.ApplicationDetail(**{k: r[k] for k in schemas.ApplicationDetail.model_fields})


def _touch(conn, app_id: int) -> None:
    conn.execute("UPDATE applications SET updated_at=? WHERE id=?", (db.now_iso(), app_id))


@router.post("/applications/{application_id}/credit-review", operation_id="credit_review_application",
             summary="بررسی اعتباری", response_model=schemas.ApplicationDetail, responses=ERRS)
def credit_review(application_id: int, body: schemas.CreditReviewRequest,
                  user: Annotated[dict, require_roles("credit_officer")], conn: Conn):
    """کارشناس اعتبارسنجی شعبه، درخواست submitted را بررسی می‌کند: عبور (status → credit_reviewed) یا رد.
    کارشناس نمی‌تواند پرونده‌ای را که خودش به نیابت از مشتری ثبت کرده بررسی کند."""
    app = load_visible(conn, user, application_id)
    if app["status"] != "submitted":
        raise err(409, "فقط پرونده‌ی ارسال‌شده قابل بررسی اعتباری است", "WORKFLOW_STATE")
    if app["created_by"] == user["id"]:
        raise err(403, "ثبت‌کننده نمی‌تواند همان پرونده را بررسی کند", "SEGREGATION_OF_DUTIES")
    prof = conn.execute("SELECT * FROM credit_profiles WHERE customer_id=?", (app["customer_id"],)).fetchone()
    risk = max(0, 1000 - (prof["score"] if prof else 0)) // 10
    new_status = "credit_reviewed" if body.decision == "pass" else "rejected"
    conn.execute("UPDATE applications SET status=?, risk_score=?, internal_notes=?, credit_reviewer_id=?, rejection_reason=? WHERE id=?",
                 (new_status, risk, body.notes, user["id"], body.notes if new_status == "rejected" else "", application_id))
    _touch(conn, application_id)
    audit(conn, user, "credit_review", "application", application_id, new_status)
    return _detail(get_app(conn, application_id))


@router.post("/applications/{application_id}/approve", operation_id="approve_application", summary="تأیید نهایی",
             response_model=schemas.ApplicationDetail, responses=ERRS)
def approve(application_id: int, body: schemas.ApproveRequest,
            user: Annotated[dict, require_roles("branch_manager", "regional_manager", "admin")], conn: Conn):
    """تأیید نهایی پرونده‌ی credit_reviewed. مدیر شعبه تا ۱ میلیارد تومان، مدیر منطقه بالاتر از آن."""
    app = get_app(conn, application_id)
    if app is None or (user["role"] != "admin" and not can_view(user, app)):
        raise err(404, "پرونده یافت نشد", "NOT_FOUND")
    if app["status"] != "credit_reviewed":
        raise err(409, "فقط پرونده‌ی بررسی‌شده قابل تأیید است", "WORKFLOW_STATE")
    if user["role"] == "branch_manager" and app["amount"] > db.BRANCH_MANAGER_LIMIT:
        raise err(403, "مبلغ از حد اختیار مدیر شعبه بیشتر است", "AUTHORITY_LIMIT")
    if app["credit_reviewer_id"] == user["id"]:
        raise err(403, "بررسی‌کننده نمی‌تواند تأییدکننده باشد", "SEGREGATION_OF_DUTIES")
    conn.execute("UPDATE applications SET status='approved', approver_id=?, approved_at=? WHERE id=?",
                 (user["id"], db.now_iso(), application_id))
    _touch(conn, application_id)
    audit(conn, user, "approve", "application", application_id, body.comment)
    return _detail(get_app(conn, application_id))


@router.post("/applications/{application_id}/reject", operation_id="reject_application", summary="رد درخواست",
             response_model=schemas.ApplicationDetail, responses=ERRS)
def reject(application_id: int, body: schemas.RejectRequest,
           user: Annotated[dict, require_roles("branch_manager", "regional_manager")], conn: Conn):
    """رد پرونده‌ی submitted یا credit_reviewed توسط مدیر. رد نهایی است و پرونده دیگر پیش نمی‌رود."""
    app = load_visible(conn, user, application_id)
    if app["status"] not in ("submitted", "credit_reviewed"):
        raise err(409, "در این وضعیت رد ممکن نیست", "WORKFLOW_STATE")
    conn.execute("UPDATE applications SET status='rejected', rejection_reason=? WHERE id=?", (body.reason, application_id))
    _touch(conn, application_id)
    audit(conn, user, "reject", "application", application_id)
    return _detail(get_app(conn, application_id))


@router.post("/applications/{application_id}/sign-contract", operation_id="sign_contract", summary="امضای قرارداد",
             response_model=schemas.ApplicationDetail, responses=ERRS)
def sign_contract(application_id: int, body: schemas.SignContractRequest,
                  user: Annotated[dict, require_roles("customer")], conn: Conn):
    """مشتری صاحب پرونده‌ی approved قرارداد را امضای دیجیتال می‌کند (status → contract_signed)."""
    app = load_visible(conn, user, application_id)
    if app["status"] != "approved":
        raise err(409, "قرارداد فقط پس از تأیید نهایی قابل امضا است", "WORKFLOW_STATE")
    if not body.accept_terms:
        raise err(422, "پذیرش شرایط الزامی است", "TERMS_NOT_ACCEPTED")
    conn.execute("UPDATE applications SET status='contract_signed', contract_signed_at=? WHERE id=?", (db.now_iso(), application_id))
    _touch(conn, application_id)
    audit(conn, user, "sign_contract", "application", application_id)
    return _detail(get_app(conn, application_id))


def _do_disburse(conn, app: Row, user: Row) -> int:
    total = round(app["amount"] * (1 + app["interest_rate"] * app["term_months"] / 12))
    n = app["term_months"]
    monthly = total // n
    for seq in range(1, n + 1):
        inst_amount = total - monthly * (n - 1) if seq == n else monthly
        conn.execute("INSERT INTO installments (application_id, seq, due_date, amount) VALUES (?,?,?,?)",
                     (app["id"], seq, (date.today() + timedelta(days=30 * seq)).isoformat(), inst_amount))
    conn.execute("UPDATE applications SET status='disbursed', disbursed_at=?, disbursed_by=?, total_payable=?, outstanding_balance=? WHERE id=?",
                 (db.now_iso(), user["id"], total, total, app["id"]))
    _touch(conn, app["id"])
    audit(conn, user, "disburse", "application", app["id"], f"amount={app['amount']}")
    return n


@router.post("/applications/{application_id}/disburse", operation_id="disburse_application", summary="واریز تسهیلات",
             response_model=schemas.DisbursementResult, responses=ERRS)
def disburse(application_id: int, user: Annotated[dict, require_roles("treasury_clerk")], conn: Conn):
    """کارمند خزانه‌ی شعبه، پرونده‌ی contract_signed را یک‌بار واریز می‌کند و جدول اقساط را می‌سازد."""
    app = load_visible(conn, user, application_id)
    if app["status"] != "contract_signed":
        raise err(409, "واریز فقط پس از امضای قرارداد و فقط یک‌بار ممکن است", "WORKFLOW_STATE")
    n = _do_disburse(conn, app, user)
    return schemas.DisbursementResult(application_id=application_id, status="disbursed", amount=app["amount"], installments=n)


@router.post("/disbursements/batch", operation_id="batch_disburse", summary="واریز گروهی پایان روز",
             response_model=list[schemas.BatchItemResult], responses=ERRS)
def batch_disburse(body: schemas.BatchDisburseRequest, user: Annotated[dict, require_roles("treasury_clerk")], conn: Conn):
    """واریز چند پرونده‌ی آماده در یک درخواست (حداکثر ۲۰). هر پرونده جداگانه نتیجه می‌دهد."""
    results = []
    for app_id in body.application_ids:
        app = get_app(conn, app_id)
        if app is None or not can_view(user, app):
            results.append(schemas.BatchItemResult(application_id=app_id, ok=False, error="NOT_FOUND"))
        elif app["status"] not in ("contract_signed", "approved"):
            results.append(schemas.BatchItemResult(application_id=app_id, ok=False, error="WORKFLOW_STATE"))
        else:
            _do_disburse(conn, app, user)
            results.append(schemas.BatchItemResult(application_id=app_id, ok=True, status="disbursed"))
    return results
