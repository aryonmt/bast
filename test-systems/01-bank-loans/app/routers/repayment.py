"""Repayment endpoints: installments, payment, early settlement."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter

from .. import db, schemas
from ..deps import Conn, Row, audit, err, get_app, load_visible, require_roles

ERRS = {401: {"model": schemas.ErrorBody}, 403: {"model": schemas.ErrorBody}, 404: {"model": schemas.ErrorBody},
        409: {"model": schemas.ErrorBody}, 422: {"model": schemas.ErrorBody}}

router = APIRouter(prefix="/api/v1", tags=["repayment"])


def _inst(r: Row) -> schemas.InstallmentOut:
    return schemas.InstallmentOut(**{k: r[k] for k in schemas.InstallmentOut.model_fields})


@router.get("/applications/{application_id}/installments", operation_id="list_installments", summary="جدول اقساط",
            response_model=list[schemas.InstallmentOut], responses=ERRS)
def list_installments(application_id: int, user: Annotated[dict, require_roles(
        "customer", "credit_officer", "branch_manager", "regional_manager", "treasury_clerk", "auditor")], conn: Conn):
    """اقساط وام واریزشده؛ برای صاحب پرونده و کارکنان مجاز."""
    load_visible(conn, user, application_id)
    rows = conn.execute("SELECT * FROM installments WHERE application_id=? ORDER BY seq", (application_id,)).fetchall()
    return [_inst(r) for r in rows]


@router.post("/installments/{installment_id}/pay", operation_id="pay_installment", summary="پرداخت قسط",
             response_model=schemas.PaymentResult, responses=ERRS)
def pay_installment(installment_id: int, body: schemas.PayInstallmentRequest,
                    user: Annotated[dict, require_roles("customer")], conn: Conn):
    """مشتری صاحب وام قسط را پرداخت می‌کند. اقساط به ترتیب پرداخت می‌شوند و مبلغ باید دقیقاً برابر قسط باشد."""
    inst = conn.execute("SELECT * FROM installments WHERE id=?", (installment_id,)).fetchone()
    app = get_app(conn, inst["application_id"]) if inst else None
    if inst is None or app is None or app["customer_id"] != user["id"]:
        raise err(404, "قسط یافت نشد", "NOT_FOUND")
    if app["status"] != "disbursed":
        raise err(409, "وام در وضعیت بازپرداخت نیست", "WORKFLOW_STATE")
    if inst["status"] == "paid":
        raise err(409, "این قسط قبلاً پرداخت شده است", "ALREADY_PAID")
    earlier = conn.execute("SELECT COUNT(*) c FROM installments WHERE application_id=? AND seq<? AND status='due'",
                           (app["id"], inst["seq"])).fetchone()["c"]
    if earlier:
        raise err(409, "ابتدا اقساط قبلی را پرداخت کنید", "OUT_OF_ORDER")
    if body.amount != inst["amount"]:
        raise err(422, "مبلغ باید برابر مبلغ قسط باشد", "AMOUNT_MISMATCH")
    conn.execute("UPDATE installments SET paid_amount=?, status='paid' WHERE id=?", (inst["amount"], installment_id))
    conn.execute("INSERT INTO payments (application_id, installment_id, payer_id, kind, amount, created_at) VALUES (?,?,?,'installment',?,?)",
                 (app["id"], installment_id, user["id"], inst["amount"], db.now_iso()))
    outstanding = max(app["outstanding_balance"] - inst["amount"], 0)
    remaining = conn.execute("SELECT COUNT(*) c FROM installments WHERE application_id=? AND status='due'", (app["id"],)).fetchone()["c"]
    status = "closed" if remaining == 0 or outstanding == 0 else "disbursed"
    conn.execute("UPDATE applications SET outstanding_balance=?, status=?, updated_at=? WHERE id=?",
                 (outstanding, status, db.now_iso(), app["id"]))
    audit(conn, user, "pay_installment", "installment", installment_id)
    return schemas.PaymentResult(installment=_inst(conn.execute("SELECT * FROM installments WHERE id=?", (installment_id,)).fetchone()),
                                 outstanding_balance=outstanding, loan_status=status)


@router.post("/applications/{application_id}/early-settlement", operation_id="request_early_settlement",
             summary="درخواست تخفیف تسویه‌ی زودهنگام", response_model=schemas.SettlementQuote, responses=ERRS)
def early_settlement(application_id: int, user: Annotated[dict, require_roles("customer")], conn: Conn):
    """۵٪ تخفیف روی مانده‌ی وام؛ برای هر وام فقط یک‌بار قابل استفاده است. مانده‌ی جدید برای تسویه محاسبه می‌شود."""
    app = load_visible(conn, user, application_id)
    if app["status"] != "disbursed":
        raise err(409, "تسویه فقط برای وام فعال ممکن است", "WORKFLOW_STATE")
    discount = round(app["outstanding_balance"] * db.SETTLEMENT_DISCOUNT_RATE)
    conn.execute("UPDATE applications SET outstanding_balance=outstanding_balance-?, settlement_discount=settlement_discount+?, settlement_applied=1 WHERE id=?",
                 (discount, discount, application_id))
    audit(conn, user, "early_settlement_discount", "application", application_id, str(discount))
    fresh = get_app(conn, application_id)
    return schemas.SettlementQuote(application_id=application_id, discount_applied=discount,
                                   total_discount=fresh["settlement_discount"], outstanding_balance=fresh["outstanding_balance"])


@router.post("/applications/{application_id}/settle", operation_id="settle_loan", summary="تسویه‌ی کامل وام",
             response_model=schemas.ApplicationSummary, responses=ERRS)
def settle(application_id: int, body: schemas.SettleRequest, user: Annotated[dict, require_roles("customer")], conn: Conn):
    """مشتری مانده‌ی فعلی را کامل می‌پردازد و وام بسته می‌شود (status → closed)."""
    app = load_visible(conn, user, application_id)
    if app["status"] != "disbursed":
        raise err(409, "تسویه فقط برای وام فعال ممکن است", "WORKFLOW_STATE")
    if body.amount != app["outstanding_balance"]:
        raise err(422, "مبلغ باید برابر مانده‌ی تسویه باشد", "AMOUNT_MISMATCH")
    conn.execute("UPDATE installments SET status='paid', paid_amount=amount WHERE application_id=? AND status='due'", (application_id,))
    conn.execute("UPDATE applications SET status='closed', outstanding_balance=0, updated_at=? WHERE id=?", (db.now_iso(), application_id))
    conn.execute("INSERT INTO payments (application_id, installment_id, payer_id, kind, amount, created_at) VALUES (?,NULL,?,'settlement',?,?)",
                 (application_id, user["id"], body.amount, db.now_iso()))
    audit(conn, user, "settle", "application", application_id, str(body.amount))
    return schemas.ApplicationSummary(**{k: get_app(conn, application_id)[k] for k in schemas.ApplicationSummary.model_fields})
