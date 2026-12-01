"""Loan servicing: history, comments, payments, statements, penalties, waivers, restructuring, work queues, portfolio reports."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .. import db, schemas
from ..deps import Conn, Row, User, audit, err, get_app, load_visible, notify, require_roles

ERRS = {401: {"model": schemas.ErrorBody}, 403: {"model": schemas.ErrorBody}, 404: {"model": schemas.ErrorBody},
        409: {"model": schemas.ErrorBody}, 422: {"model": schemas.ErrorBody}}
router = APIRouter(prefix="/api/v1")
STAFF_READERS = ("credit_officer", "collateral_appraiser", "branch_manager", "regional_manager", "treasury_clerk", "auditor")


def _d(row: Row) -> dict:
    return {k: row[k] for k in row.keys()}


class EventOut(BaseModel):
    id: int
    event: str
    actor_id: int | None
    detail: str
    created_at: str


class CommentCreate(BaseModel):
    body: str = Field(min_length=2, max_length=1000)


class CommentOut(BaseModel):
    id: int
    application_id: int
    author_id: int
    body: str
    created_at: str


class PaymentOut(BaseModel):
    id: int
    application_id: int
    installment_id: int | None
    payer_id: int
    kind: Literal["installment", "settlement"]
    amount: int
    created_at: str


class Statement(BaseModel):
    application_id: int
    application_no: str
    status: str
    principal: int
    total_payable: int
    paid_total: int
    outstanding_balance: int
    installments_paid: int
    installments_total: int
    next_due_date: str | None
    accrued_penalty: int
    waived_penalty: int


class PenaltyLine(BaseModel):
    installment_id: int
    seq: int
    days_overdue: int
    penalty: int


class PenaltyReport(BaseModel):
    lines: list[PenaltyLine]
    accrued: int
    waived: int
    payable: int


class WaiverRequest(BaseModel):
    amount: int = Field(gt=0)
    reason: str = Field(min_length=5, max_length=300)


class WaiverOut(BaseModel):
    id: int
    application_id: int
    amount: int
    reason: str
    granted_by: int
    created_at: str


class RestructureCreate(BaseModel):
    new_term_months: int = Field(gt=0, le=db.MAX_RESTRUCTURE_TERM)
    reason: str = Field(min_length=5, max_length=300)


class RestructureDecision(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=300)


class RestructureOut(BaseModel):
    id: int
    application_id: int
    requested_by: int
    new_term_months: int
    reason: str
    status: Literal["pending", "approved", "rejected"]
    decided_by: int | None
    decision_note: str
    created_at: str


class QueueItem(BaseModel):
    application_id: int
    application_no: str
    amount: int
    status: str
    waiting_since: str


class PortfolioReport(BaseModel):
    branch_id: int | None
    loans_active: int
    outstanding_total: int
    overdue_loans: int
    overdue_amount: int


# ---------- history & comments ----------
@router.get("/applications/{application_id}/history", tags=["servicing"], operation_id="get_application_history",
            summary="تاریخچه‌ی پرونده", response_model=list[EventOut], responses=ERRS)
def history(application_id: int, user: User, conn: Conn):
    """رویدادهای پرونده. مشتری فقط رویدادهای عمومی (ارسال، تأیید، رد، واریز...) را می‌بیند، نه یادداشت‌های داخلی."""
    load_visible(conn, user, application_id)
    sql = "SELECT * FROM app_events WHERE application_id=?" + (" AND public=1" if user["role"] == "customer" else "") + " ORDER BY id"
    return [EventOut(id=r["id"], event=r["event"], actor_id=r["actor_id"], detail=r["detail"] if not (user["role"] == "customer") else "",
                     created_at=r["created_at"]) for r in conn.execute(sql, (application_id,))]


@router.get("/applications/{application_id}/comments", tags=["servicing"], operation_id="list_application_comments",
            summary="یادداشت‌های کارکنان", response_model=list[CommentOut], responses=ERRS)
def list_comments(application_id: int, user: Annotated[Row, require_roles(*STAFF_READERS)], conn: Conn):
    """یادداشت‌های کارکنان درباره‌ی پرونده؛ مشتری هرگز نمی‌بیند."""
    load_visible(conn, user, application_id)
    return [CommentOut(**_d(r)) for r in conn.execute("SELECT * FROM comments WHERE application_id=? ORDER BY id", (application_id,))]


@router.post("/applications/{application_id}/comments", status_code=201, tags=["servicing"], operation_id="add_application_comment",
             summary="افزودن یادداشت", response_model=CommentOut, responses=ERRS)
def add_comment(application_id: int, body: CommentCreate, user: Annotated[Row, require_roles("credit_officer", "collateral_appraiser", "branch_manager", "regional_manager")], conn: Conn):
    load_visible(conn, user, application_id)
    cur = conn.execute("INSERT INTO comments (application_id, author_id, body, created_at) VALUES (?,?,?,?)",
                       (application_id, user["id"], body.body, db.now_iso()))
    audit(conn, user, "comment", "application", application_id)
    return CommentOut(**_d(conn.execute("SELECT * FROM comments WHERE id=?", (cur.lastrowid,)).fetchone()))


# ---------- payments & statement ----------
@router.get("/applications/{application_id}/payments", tags=["servicing"], operation_id="list_application_payments",
            summary="پرداخت‌های وام", response_model=list[PaymentOut], responses=ERRS)
def list_payments(application_id: int, user: Annotated[Row, require_roles("customer", *STAFF_READERS)], conn: Conn):
    load_visible(conn, user, application_id)
    return [PaymentOut(**_d(r)) for r in conn.execute("SELECT * FROM payments WHERE application_id=? ORDER BY id", (application_id,))]


@router.get("/payments/{payment_id}", tags=["servicing"], operation_id="get_payment", summary="رسید پرداخت",
            response_model=PaymentOut, responses=ERRS)
def get_payment(payment_id: int, user: Annotated[Row, require_roles("customer", *STAFF_READERS)], conn: Conn):
    p = conn.execute("SELECT * FROM payments WHERE id=?", (payment_id,)).fetchone()
    if p is None:
        raise err(404, "پرداخت یافت نشد", "NOT_FOUND")
    load_visible(conn, user, p["application_id"])  # same visibility as the loan
    return PaymentOut(**_d(p))


def _penalties(conn, app_id: int) -> tuple[list[PenaltyLine], int, int]:
    today = date.today()
    lines = []
    for i in conn.execute("SELECT * FROM installments WHERE application_id=? AND status='due' ORDER BY seq", (app_id,)):
        days = (today - date.fromisoformat(i["due_date"])).days
        if days > 0:
            lines.append(PenaltyLine(installment_id=i["id"], seq=i["seq"], days_overdue=days, penalty=round(i["amount"] * db.PENALTY_DAILY_RATE * days)))
    accrued = sum(line.penalty for line in lines)
    waived = conn.execute("SELECT COALESCE(SUM(amount),0) s FROM waivers WHERE application_id=?", (app_id,)).fetchone()["s"]
    return lines, accrued, waived


@router.get("/applications/{application_id}/statement", tags=["servicing"], operation_id="get_loan_statement",
            summary="صورت‌حساب وام", response_model=Statement, responses=ERRS)
def statement(application_id: int, user: Annotated[Row, require_roles("customer", *STAFF_READERS)], conn: Conn):
    app = load_visible(conn, user, application_id)
    inst = conn.execute("SELECT * FROM installments WHERE application_id=? ORDER BY seq", (application_id,)).fetchall()
    _, accrued, waived = _penalties(conn, application_id)
    nxt = next((i["due_date"] for i in inst if i["status"] == "due"), None)
    paid_total = conn.execute("SELECT COALESCE(SUM(amount),0) s FROM payments WHERE application_id=?", (application_id,)).fetchone()["s"]
    return Statement(application_id=application_id, application_no=app["application_no"], status=app["status"], principal=app["amount"],
                     total_payable=app["total_payable"], paid_total=paid_total, outstanding_balance=app["outstanding_balance"],
                     installments_paid=sum(1 for i in inst if i["status"] == "paid"), installments_total=len(inst), next_due_date=nxt,
                     accrued_penalty=accrued, waived_penalty=waived)


@router.get("/applications/{application_id}/penalties", tags=["servicing"], operation_id="get_penalties",
            summary="جریمه‌ی تأخیر", response_model=PenaltyReport, responses=ERRS)
def penalties(application_id: int, user: Annotated[Row, require_roles("customer", *STAFF_READERS)], conn: Conn):
    """جریمه‌ی هر قسط معوق = مبلغ قسط × ۰٫۱٪ × روز تأخیر."""
    load_visible(conn, user, application_id)
    lines, accrued, waived = _penalties(conn, application_id)
    return PenaltyReport(lines=lines, accrued=accrued, waived=waived, payable=max(accrued - waived, 0))


@router.post("/applications/{application_id}/penalty-waiver", status_code=201, tags=["servicing"], operation_id="grant_penalty_waiver",
             summary="بخشودگی جریمه", response_model=WaiverOut, responses=ERRS)
def waiver(application_id: int, body: WaiverRequest, user: Annotated[Row, require_roles("branch_manager")], conn: Conn):
    """مدیر شعبه حداکثر ۲۰٪ جریمه‌ی انباشته‌ی وام را (مجموع بخشودگی‌ها) با ذکر دلیل می‌بخشد."""
    app = load_visible(conn, user, application_id)
    if app["status"] != "disbursed":
        raise err(409, "بخشودگی فقط برای وام فعال ممکن است", "WORKFLOW_STATE")
    _, accrued, waived = _penalties(conn, application_id)
    if waived + body.amount > accrued * db.MAX_WAIVER_SHARE:
        raise err(422, "مجموع بخشودگی از ۲۰٪ جریمه بیشتر می‌شود", "WAIVER_LIMIT")
    cur = conn.execute("INSERT INTO waivers (application_id, amount, reason, granted_by, created_at) VALUES (?,?,?,?,?)",
                       (application_id, body.amount, body.reason, user["id"], db.now_iso()))
    audit(conn, user, "penalty_waiver", "application", application_id, str(body.amount))
    return WaiverOut(**_d(conn.execute("SELECT * FROM waivers WHERE id=?", (cur.lastrowid,)).fetchone()))


# ---------- restructuring ----------
@router.post("/applications/{application_id}/restructure-requests", status_code=201, tags=["servicing"],
             operation_id="create_restructure_request", summary="درخواست بازساخت (تمدید مدت) وام",
             response_model=RestructureOut, responses=ERRS)
def create_restructure(application_id: int, body: RestructureCreate, user: Annotated[Row, require_roles("customer")], conn: Conn):
    """مشتری صاحب وام فعال می‌تواند مدت باقی‌مانده را با تصویب مدیر شعبه افزایش دهد؛ مدت جدید باید از مدت فعلی بیشتر و حداکثر ۸۴ ماه باشد."""
    app = load_visible(conn, user, application_id)
    if app["status"] != "disbursed":
        raise err(409, "بازساخت فقط برای وام فعال ممکن است", "WORKFLOW_STATE")
    if body.new_term_months <= app["term_months"]:
        raise err(422, "مدت جدید باید بیشتر از مدت فعلی باشد", "TERM_NOT_LONGER")
    if conn.execute("SELECT 1 FROM restructure_requests WHERE application_id=? AND status='pending'", (application_id,)).fetchone():
        raise err(409, "درخواست در انتظار دارد", "PENDING_EXISTS")
    cur = conn.execute("INSERT INTO restructure_requests (application_id, requested_by, new_term_months, reason, created_at) VALUES (?,?,?,?,?)",
                       (application_id, user["id"], body.new_term_months, body.reason, db.now_iso()))
    audit(conn, user, "restructure_request", "application", application_id)
    return RestructureOut(**_d(conn.execute("SELECT * FROM restructure_requests WHERE id=?", (cur.lastrowid,)).fetchone()))


@router.get("/applications/{application_id}/restructure-requests", tags=["servicing"], operation_id="list_restructure_requests",
            summary="درخواست‌های بازساخت یک وام", response_model=list[RestructureOut], responses=ERRS)
def list_restructure(application_id: int, user: Annotated[Row, require_roles("customer", *STAFF_READERS)], conn: Conn):
    load_visible(conn, user, application_id)
    return [RestructureOut(**_d(r)) for r in conn.execute("SELECT * FROM restructure_requests WHERE application_id=? ORDER BY id", (application_id,))]


@router.post("/restructure-requests/{request_id}/decision", tags=["servicing"], operation_id="decide_restructure_request",
             summary="تصمیم درباره‌ی بازساخت", response_model=RestructureOut, responses=ERRS)
def decide_restructure(request_id: int, body: RestructureDecision, user: Annotated[Row, require_roles("branch_manager")], conn: Conn):
    """مدیر شعبه‌ی همان وام تصمیم می‌گیرد. با تأیید، اقساط پرداخت‌نشده بر اساس مدت جدید بازچینی می‌شوند."""
    rr = conn.execute("SELECT * FROM restructure_requests WHERE id=?", (request_id,)).fetchone()
    if rr is None:
        raise err(404, "درخواست یافت نشد", "NOT_FOUND")
    app = load_visible(conn, user, rr["application_id"])
    if rr["status"] != "pending" or app["status"] != "disbursed":
        raise err(409, "درخواست قابل تصمیم‌گیری نیست", "WORKFLOW_STATE")
    new = "approved" if body.decision == "approve" else "rejected"
    if new == "approved":
        paid = conn.execute("SELECT COUNT(*) c FROM installments WHERE application_id=? AND status='paid'", (app["id"],)).fetchone()["c"]
        remaining_count = rr["new_term_months"] - paid
        if remaining_count <= 0:
            raise err(422, "مدت جدید از اقساط پرداخت‌شده کمتر است", "TERM_TOO_SHORT")
        conn.execute("DELETE FROM installments WHERE application_id=? AND status='due'", (app["id"],))
        monthly = round(app["outstanding_balance"] / remaining_count)
        for k in range(1, remaining_count + 1):
            conn.execute("INSERT INTO installments (application_id, seq, due_date, amount) VALUES (?,?,?,?)",
                         (app["id"], paid + k, (date.today() + timedelta(days=30 * k)).isoformat(), monthly))
        conn.execute("UPDATE applications SET term_months=? WHERE id=?", (rr["new_term_months"], app["id"]))
    conn.execute("UPDATE restructure_requests SET status=?, decided_by=?, decision_note=? WHERE id=?", (new, user["id"], body.note, request_id))
    notify(conn, app["customer_id"], "نتیجه‌ی درخواست بازساخت", new)
    audit(conn, user, "restructure_decision", "application", app["id"], new)
    return RestructureOut(**_d(conn.execute("SELECT * FROM restructure_requests WHERE id=?", (request_id,)).fetchone()))


# ---------- queues ----------
def _queue(conn, sql: str, params: list) -> list[QueueItem]:
    return [QueueItem(application_id=r["id"], application_no=r["application_no"], amount=r["amount"], status=r["status"], waiting_since=r["updated_at"])
            for r in conn.execute(sql, params)]


@router.get("/queues/credit-review", tags=["queues"], operation_id="get_credit_review_queue", summary="صف بررسی اعتباری",
            response_model=list[QueueItem], responses=ERRS)
def q_review(user: Annotated[Row, require_roles("credit_officer")], conn: Conn):
    return _queue(conn, "SELECT * FROM applications WHERE status='submitted' AND branch_id=? ORDER BY updated_at", [user["branch_id"]])


@router.get("/queues/approval", tags=["queues"], operation_id="get_approval_queue", summary="صف تأیید نهایی",
            response_model=list[QueueItem], responses=ERRS)
def q_approval(user: Annotated[Row, require_roles("branch_manager", "regional_manager")], conn: Conn):
    """مدیر شعبه: پرونده‌های شعبه تا سقف اختیار؛ مدیر منطقه: پرونده‌های بالاتر از سقف اختیار مدیر شعبه در همه‌ی شعبه‌ها."""
    if user["role"] == "branch_manager":
        return _queue(conn, "SELECT * FROM applications WHERE status='credit_reviewed' AND branch_id=? AND amount<=? ORDER BY updated_at",
                      [user["branch_id"], db.BRANCH_MANAGER_LIMIT])
    return _queue(conn, "SELECT * FROM applications WHERE status='credit_reviewed' AND amount>? ORDER BY updated_at", [db.BRANCH_MANAGER_LIMIT])


@router.get("/queues/disbursement", tags=["queues"], operation_id="get_disbursement_queue", summary="صف واریز",
            response_model=list[QueueItem], responses=ERRS)
def q_disb(user: Annotated[Row, require_roles("treasury_clerk")], conn: Conn):
    return _queue(conn, "SELECT * FROM applications WHERE status='contract_signed' AND branch_id=? ORDER BY updated_at", [user["branch_id"]])


@router.get("/queues/collateral", tags=["queues"], operation_id="get_collateral_queue", summary="صف ارزیابی وثیقه",
            response_model=list[schemas.CollateralOut], responses=ERRS)
def q_collateral(user: Annotated[Row, require_roles("collateral_appraiser")], conn: Conn):
    rows = conn.execute("SELECT c.* FROM collaterals c JOIN applications a ON a.id=c.application_id "
                        "WHERE c.status='pending' AND a.branch_id=? ORDER BY c.id", (user["branch_id"],))
    return [schemas.CollateralOut(**{k: r[k] for k in schemas.CollateralOut.model_fields}) for r in rows]


@router.get("/queues/restructure", tags=["queues"], operation_id="get_restructure_queue", summary="صف بازساخت",
            response_model=list[RestructureOut], responses=ERRS)
def q_restructure(user: Annotated[Row, require_roles("branch_manager")], conn: Conn):
    rows = conn.execute("SELECT r.* FROM restructure_requests r JOIN applications a ON a.id=r.application_id "
                        "WHERE r.status='pending' AND a.branch_id=? ORDER BY r.id", (user["branch_id"],))
    return [RestructureOut(**_d(r)) for r in rows]


# ---------- portfolio ----------
@router.get("/reports/portfolio", tags=["reports"], operation_id="get_portfolio_report", summary="کیفیت پرتفوی",
            response_model=PortfolioReport, responses=ERRS)
def portfolio(user: Annotated[Row, require_roles("branch_manager", "regional_manager", "auditor")], conn: Conn):
    """مدیر شعبه فقط شعبه‌ی خودش؛ مدیر منطقه و ممیز کل بانک."""
    branch = user["branch_id"] if user["role"] == "branch_manager" else None
    sql = "SELECT * FROM applications WHERE status='disbursed'" + (" AND branch_id=?" if branch else "")
    rows = conn.execute(sql, [branch] if branch else []).fetchall()
    today = date.today().isoformat()
    overdue_ids = {r["application_id"] for r in conn.execute("SELECT DISTINCT application_id FROM installments WHERE status='due' AND due_date<?", (today,))}
    od = [r for r in rows if r["id"] in overdue_ids]
    return PortfolioReport(branch_id=branch, loans_active=len(rows), outstanding_total=sum(r["outstanding_balance"] for r in rows),
                           overdue_loans=len(od), overdue_amount=sum(r["outstanding_balance"] for r in od))
