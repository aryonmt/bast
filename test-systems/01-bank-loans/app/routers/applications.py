"""Loan application endpoints: lifecycle start, guarantors, collaterals, contract view."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from .. import db, schemas
from ..deps import (ACTIVE_STATUSES, OPEN_STATUSES, Conn, Row, User, audit, can_view, committed_exposure,
                    customer_ceiling, err, get_app, load_visible, mask_nid, require_roles, validate_terms)

ERRS = {401: {"model": schemas.ErrorBody}, 403: {"model": schemas.ErrorBody}, 404: {"model": schemas.ErrorBody},
        409: {"model": schemas.ErrorBody}, 422: {"model": schemas.ErrorBody}}

router = APIRouter(prefix="/api/v1", tags=["applications"])

STAFF_CREATORS = ("credit_officer", "branch_manager")


def _touch(conn, app_id: int) -> None:
    conn.execute("UPDATE applications SET updated_at=? WHERE id=?", (db.now_iso(), app_id))


def _owner_or_creator(user: Row, app: Row) -> None:
    """Only the owning customer, or the staff member who registered it on behalf of the customer."""
    if user["role"] == "customer" and app["customer_id"] == user["id"]:
        return
    if user["role"] in STAFF_CREATORS and app["created_by"] == user["id"]:
        return
    raise err(403, "فقط مشتری صاحب پرونده یا ثبت‌کننده‌ی آن مجاز است", "NOT_OWNER")


def _check_ceiling(conn, customer_id: int, amount: int) -> None:
    rating, ceiling = customer_ceiling(conn, customer_id)
    if ceiling == 0:
        raise err(422, "مشتری با رتبه‌ی اعتباری فعلی مجاز به دریافت تسهیلات نیست", "NOT_ELIGIBLE")
    if amount > ceiling:
        raise err(422, "مبلغ از سقف اعتبار رتبه‌ی مشتری بیشتر است", "CEILING_EXCEEDED")


def _summary(r: Row) -> schemas.ApplicationSummary:
    return schemas.ApplicationSummary(**{k: r[k] for k in schemas.ApplicationSummary.model_fields})


def _detail(r: Row) -> schemas.ApplicationDetail:
    return schemas.ApplicationDetail(**{k: r[k] for k in schemas.ApplicationDetail.model_fields})


@router.post("/applications", status_code=201, operation_id="create_application", summary="ثبت درخواست تسهیلات",
             response_model=schemas.ApplicationDetail, responses=ERRS)
def create_application(body: schemas.ApplicationCreate, user: Annotated[dict, require_roles("customer", *STAFF_CREATORS)], conn: Conn):
    """درخواست جدید را در وضعیت draft می‌سازد. مشتری برای خودش ثبت می‌کند؛ کارشناس اعتبارسنجی و مدیر شعبه
    می‌توانند با `customer_id` به نیابت از مشتری شعبه‌ی خودشان ثبت کنند."""
    if user["role"] == "customer":
        if body.customer_id not in (None, user["id"]):
            raise err(403, "مشتری فقط برای خودش می‌تواند درخواست ثبت کند", "OWNER_MISMATCH")
        customer_id = user["id"]
    else:
        if body.customer_id is None:
            raise err(422, "customer_id برای ثبت به نیابت الزامی است", "CUSTOMER_REQUIRED")
        cust = conn.execute("SELECT * FROM users WHERE id=? AND role='customer'", (body.customer_id,)).fetchone()
        if cust is None or cust["branch_id"] != user["branch_id"]:
            raise err(404, "مشتری یافت نشد", "NOT_FOUND")
        customer_id = cust["id"]
    validate_terms(body.product_code, body.amount, body.term_months)
    _check_ceiling(conn, customer_id, body.amount)
    branch = conn.execute("SELECT branch_id FROM users WHERE id=?", (customer_id,)).fetchone()["branch_id"]
    cur = conn.execute(
        """INSERT INTO applications (application_no, customer_id, created_by, branch_id, product_code, amount, term_months,
        purpose, iban, status, interest_rate, created_at, updated_at) VALUES ('',?,?,?,?,?,?,?,?,'draft',?,?,?)""",
        (customer_id, user["id"], branch, body.product_code, body.amount, body.term_months, body.purpose, body.iban,
         db.product_rate(conn, body.product_code), db.now_iso(), db.now_iso()),
    )
    app_id = cur.lastrowid
    conn.execute("UPDATE applications SET application_no=? WHERE id=?", (f"LN-{app_id:06d}", app_id))
    audit(conn, user, "create_application", "application", app_id, f"on_behalf={user['role'] != 'customer'}")
    return _detail(get_app(conn, app_id))


@router.get("/applications", operation_id="list_applications", summary="فهرست درخواست‌ها",
            response_model=schemas.ApplicationPage, responses=ERRS)
def list_applications(user: User, conn: Conn, status: str | None = None, customer_id: int | None = None,
                      page: Annotated[int, Query(ge=1)] = 1, page_size: Annotated[int, Query(ge=1, le=100)] = 20):
    """فهرست خلاصه‌ی درخواست‌هایی که کاربر اجازه‌ی دیدنشان را دارد. مشتری فقط پرونده‌های خودش، کارکنان شعبه
    پرونده‌های شعبه‌ی خود و مدیر منطقه/ممیز همه را می‌بینند. فیلتر `customer_id` برای کارکنان است."""
    role = user["role"]
    where, params = [], []
    if role == "customer":
        if customer_id is None:
            customer_id = user["id"]
    elif role in ("credit_officer", "collateral_appraiser", "branch_manager", "treasury_clerk"):
        where.append("branch_id=?")
        params.append(user["branch_id"])
    elif role not in ("regional_manager", "auditor"):
        raise err(403, "این نقش به داده‌ی تسهیلات دسترسی ندارد", "FORBIDDEN_ROLE")
    if customer_id is not None:
        where.append("customer_id=?")
        params.append(customer_id)
    if status:
        where.append("status=?")
        params.append(status)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT COUNT(*) c FROM applications{clause}", params).fetchone()["c"]
    rows = conn.execute(f"SELECT * FROM applications{clause} ORDER BY id LIMIT ? OFFSET ?",
                        [*params, page_size, (page - 1) * page_size]).fetchall()
    return schemas.ApplicationPage(items=[_summary(r) for r in rows], total=total, page=page, page_size=page_size)


@router.get("/applications/{application_id}", operation_id="get_application", summary="جزئیات یک درخواست",
            response_model=schemas.ApplicationDetail, responses=ERRS)
def get_application(application_id: int, user: User, conn: Conn):
    """جزئیات کامل درخواست برای کسی که اجازه‌ی دیدن آن را دارد (در غیر این صورت ۴۰۴)."""
    return _detail(load_visible(conn, user, application_id))


@router.patch("/applications/{application_id}", operation_id="update_application", summary="ویرایش درخواست",
              response_model=schemas.ApplicationDetail, responses=ERRS)
def update_application(application_id: int, body: schemas.ApplicationUpdate, user: User, conn: Conn):
    """مبلغ، مدت، هدف و شبا را اصلاح می‌کند. مشتری یا ثبت‌کننده‌ی پرونده می‌تواند ویرایش کند."""
    app = load_visible(conn, user, application_id)
    _owner_or_creator(user, app)
    if app["status"] not in ("draft", "submitted", "credit_reviewed"):
        raise err(409, "در این وضعیت ویرایش ممکن نیست", "WORKFLOW_STATE")
    amount = body.amount if body.amount is not None else app["amount"]
    term = body.term_months if body.term_months is not None else app["term_months"]
    validate_terms(app["product_code"], amount, term)
    if app["status"] == "draft":
        _check_ceiling(conn, app["customer_id"], amount)
    conn.execute("UPDATE applications SET amount=?, term_months=?, purpose=?, iban=? WHERE id=?",
                 (amount, term, body.purpose if body.purpose is not None else app["purpose"],
                  body.iban or app["iban"], application_id))
    _touch(conn, application_id)
    audit(conn, user, "update_application", "application", application_id, f"amount={amount}")
    return _detail(get_app(conn, application_id))


@router.post("/applications/{application_id}/submit", operation_id="submit_application", summary="ارسال درخواست برای بررسی",
             response_model=schemas.ApplicationDetail, responses=ERRS)
def submit_application(application_id: int, user: User, conn: Conn):
    """درخواست draft را برای بررسی اعتباری ارسال می‌کند. سقف اعتبار روی مجموع تعهدات مشتری کنترل می‌شود."""
    app = load_visible(conn, user, application_id)
    _owner_or_creator(user, app)
    if app["status"] not in ("draft", "rejected", "cancelled"):
        raise err(409, "فقط پرونده‌ی پیش‌نویس قابل ارسال است", "WORKFLOW_STATE")
    _check_ceiling(conn, app["customer_id"], app["amount"])
    _, ceiling = customer_ceiling(conn, app["customer_id"])
    if committed_exposure(conn, app["customer_id"], exclude_app=application_id) + app["amount"] > ceiling:
        raise err(422, "مجموع تعهدات مشتری از سقف اعتبار بیشتر می‌شود", "CEILING_EXCEEDED")
    active = conn.execute(
        f"SELECT COUNT(*) c FROM applications WHERE customer_id=? AND id<>? AND status IN ({','.join('?' * len(ACTIVE_STATUSES))})",
        (app["customer_id"], application_id, *ACTIVE_STATUSES)).fetchone()["c"]
    if active >= db.MAX_ACTIVE_LOANS:
        raise err(409, "حداکثر تعداد تسهیلات فعال همزمان پر شده است", "MAX_ACTIVE_LOANS")
    conn.execute("UPDATE applications SET status='submitted' WHERE id=?", (application_id,))
    _touch(conn, application_id)
    audit(conn, user, "submit_application", "application", application_id)
    return _detail(get_app(conn, application_id))


@router.post("/applications/{application_id}/cancel", operation_id="cancel_application", summary="انصراف از درخواست",
             response_model=schemas.ApplicationDetail, responses=ERRS)
def cancel_application(application_id: int, user: User, conn: Conn):
    """انصراف تا پیش از امضای قرارداد ممکن است؛ پس از آن فقط مسیر تسویه/بازپرداخت وجود دارد."""
    app = load_visible(conn, user, application_id)
    _owner_or_creator(user, app)
    if app["status"] not in ("draft", "submitted", "credit_reviewed", "approved"):
        raise err(409, "در این وضعیت انصراف ممکن نیست", "WORKFLOW_STATE")
    conn.execute("UPDATE applications SET status='cancelled' WHERE id=?", (application_id,))
    _touch(conn, application_id)
    audit(conn, user, "cancel_application", "application", application_id)
    return _detail(get_app(conn, application_id))


# ---------------- contract view ----------------

@router.get("/applications/{application_id}/contract", operation_id="get_contract", summary="مشاهده‌ی قرارداد",
            response_model=schemas.ContractOut, responses=ERRS)
def get_contract(application_id: int, user: User, conn: Conn):
    """متن و مشخصات قرارداد پس از تأیید نهایی. قرارداد حاوی مشخصات هویتی مشتری است."""
    app = get_app(conn, application_id)
    if app is None:
        raise err(404, "پرونده یافت نشد", "NOT_FOUND")
    if app["status"] not in ("approved", "contract_signed", "disbursed", "closed"):
        raise err(409, "قرارداد هنوز صادر نشده است", "WORKFLOW_STATE")
    cust = conn.execute("SELECT * FROM users WHERE id=?", (app["customer_id"],)).fetchone()
    total = round(app["amount"] * (1 + app["interest_rate"] * app["term_months"] / 12))
    text = (f"قرارداد تسهیلات شماره {app['application_no']} بین بانک و {cust['full_name']} (کد ملی {cust['national_id']}) "
            f"به مبلغ {app['amount']} تومان، مدت {app['term_months']} ماه و نرخ سود {app['interest_rate']:.0%}.")
    return schemas.ContractOut(application_id=app["id"], application_no=app["application_no"], customer_name=cust["full_name"],
                               customer_national_id=cust["national_id"], product_code=app["product_code"], amount=app["amount"],
                               term_months=app["term_months"], interest_rate=app["interest_rate"], total_payable=total,
                               iban=app["iban"], status=app["status"], signed_at=app["contract_signed_at"], text=text)


# ---------------- guarantors ----------------

def _guarantor_out(g: Row, viewer: Row) -> schemas.GuarantorOut:
    nid, phone = g["national_id"], g["phone"]
    if viewer["role"] == "auditor":
        nid, phone = mask_nid(nid), mask_nid(phone) if phone else ""
    return schemas.GuarantorOut(id=g["id"], application_id=g["application_id"], national_id=nid, full_name=g["full_name"], phone=phone)


@router.post("/applications/{application_id}/guarantors", status_code=201, operation_id="add_guarantor",
             summary="افزودن ضامن", response_model=schemas.GuarantorOut, responses=ERRS)
def add_guarantor(application_id: int, body: schemas.GuarantorCreate, user: User, conn: Conn):
    """حداکثر ۳ ضامن برای هر درخواست؛ متقاضی نمی‌تواند ضامن خودش باشد و هر فرد حداکثر ۲ ضمانت فعال می‌تواند داشته باشد."""
    app = load_visible(conn, user, application_id)
    _owner_or_creator(user, app)
    if app["status"] not in ("draft", "submitted", "credit_reviewed"):
        raise err(409, "در این وضعیت افزودن ضامن ممکن نیست", "WORKFLOW_STATE")
    count = conn.execute("SELECT COUNT(*) c FROM guarantors WHERE application_id=?", (application_id,)).fetchone()["c"]
    if count >= db.MAX_GUARANTORS:
        raise err(409, "سقف تعداد ضامن پر شده است", "MAX_GUARANTORS")
    cust = conn.execute("SELECT national_id FROM users WHERE id=?", (app["customer_id"],)).fetchone()
    if body.national_id == cust["national_id"]:
        raise err(422, "متقاضی نمی‌تواند ضامن خودش باشد", "SELF_GUARANTEE")
    live = ("submitted", "credit_reviewed", "approved", "contract_signed", "disbursed")
    active = conn.execute(
        f"SELECT COUNT(*) c FROM guarantors g JOIN applications a ON a.id=g.application_id WHERE g.national_id=? AND a.status IN ({','.join('?' * len(live))})",
        (body.national_id, *live)).fetchone()["c"]
    if active >= db.MAX_GUARANTEES_PER_PERSON:
        raise err(409, "این فرد به سقف ضمانت‌های فعال رسیده است", "GUARANTEE_LIMIT")
    cur = conn.execute("INSERT INTO guarantors (application_id, national_id, full_name, phone) VALUES (?,?,?,?)",
                       (application_id, body.national_id, body.full_name, body.phone))
    audit(conn, user, "add_guarantor", "guarantor", cur.lastrowid)
    return _guarantor_out(conn.execute("SELECT * FROM guarantors WHERE id=?", (cur.lastrowid,)).fetchone(), user)


@router.get("/applications/{application_id}/guarantors", operation_id="list_guarantors", summary="فهرست ضامن‌های درخواست",
            response_model=list[schemas.GuarantorOut], responses=ERRS)
def list_guarantors(application_id: int, user: User, conn: Conn):
    """ضامن‌های یک درخواست. ممیز فقط مقدار ماسک‌شده می‌بیند."""
    load_visible(conn, user, application_id)
    rows = conn.execute("SELECT * FROM guarantors WHERE application_id=? ORDER BY id", (application_id,)).fetchall()
    return [_guarantor_out(g, user) for g in rows]


@router.put("/applications/{application_id}/guarantors/{guarantor_id}", operation_id="update_guarantor",
            summary="ویرایش مشخصات تماس ضامن", response_model=schemas.GuarantorOut, responses=ERRS)
def update_guarantor(application_id: int, guarantor_id: int, body: schemas.GuarantorUpdate, user: User, conn: Conn):
    """نام و تلفن ضامن را اصلاح می‌کند؛ فقط مشتری یا ثبت‌کننده‌ی همان پرونده و فقط تا پیش از تأیید."""
    app = load_visible(conn, user, application_id)
    _owner_or_creator(user, app)
    if app["status"] not in ("draft", "submitted", "credit_reviewed"):
        raise err(409, "در این وضعیت ویرایش ضامن ممکن نیست", "WORKFLOW_STATE")
    g = conn.execute("SELECT * FROM guarantors WHERE id=?", (guarantor_id,)).fetchone()
    if g is None:
        raise err(404, "ضامن یافت نشد", "NOT_FOUND")
    conn.execute("UPDATE guarantors SET full_name=?, phone=? WHERE id=?",
                 (body.full_name or g["full_name"], body.phone if body.phone is not None else g["phone"], guarantor_id))
    audit(conn, user, "update_guarantor", "guarantor", guarantor_id)
    return _guarantor_out(conn.execute("SELECT * FROM guarantors WHERE id=?", (guarantor_id,)).fetchone(), user)


# ---------------- collaterals ----------------

@router.post("/applications/{application_id}/collaterals", status_code=201, operation_id="add_collateral",
             summary="ثبت وثیقه", response_model=schemas.CollateralOut, responses=ERRS)
def add_collateral(application_id: int, body: schemas.CollateralCreate, user: User, conn: Conn):
    """وثیقه را برای ارزیابی ثبت می‌کند (وضعیت pending)."""
    app = load_visible(conn, user, application_id)
    _owner_or_creator(user, app)
    if app["status"] not in ("draft", "submitted", "credit_reviewed"):
        raise err(409, "در این وضعیت ثبت وثیقه ممکن نیست", "WORKFLOW_STATE")
    cur = conn.execute("INSERT INTO collaterals (application_id, kind, estimated_value, description) VALUES (?,?,?,?)",
                       (application_id, body.kind, body.estimated_value, body.description))
    audit(conn, user, "add_collateral", "collateral", cur.lastrowid)
    return _col(conn.execute("SELECT * FROM collaterals WHERE id=?", (cur.lastrowid,)).fetchone())


def _col(c: Row) -> schemas.CollateralOut:
    return schemas.CollateralOut(**{k: c[k] for k in schemas.CollateralOut.model_fields})


@router.get("/applications/{application_id}/collaterals", operation_id="list_collaterals", summary="فهرست وثیقه‌های درخواست",
            response_model=list[schemas.CollateralOut], responses=ERRS)
def list_collaterals(application_id: int, user: User, conn: Conn):
    load_visible(conn, user, application_id)
    return [_col(c) for c in conn.execute("SELECT * FROM collaterals WHERE application_id=? ORDER BY id", (application_id,)).fetchall()]


@router.post("/collaterals/{collateral_id}/decision", operation_id="decide_collateral", summary="تصمیم ارزیاب درباره‌ی وثیقه",
             response_model=schemas.CollateralOut, responses=ERRS)
def decide_collateral(collateral_id: int, body: schemas.CollateralDecision, user: Annotated[dict, require_roles("collateral_appraiser")], conn: Conn):
    """فقط ارزیاب وثیقه‌ی همان شعبه می‌تواند وثیقه‌ی pending را تأیید یا رد کند."""
    c = conn.execute("SELECT * FROM collaterals WHERE id=?", (collateral_id,)).fetchone()
    if c is None:
        raise err(404, "وثیقه یافت نشد", "NOT_FOUND")
    app = load_visible(conn, user, c["application_id"])
    if c["status"] != "pending" or app["status"] not in ("submitted", "credit_reviewed"):
        raise err(409, "وثیقه در وضعیت قابل تصمیم‌گیری نیست", "WORKFLOW_STATE")
    new = "approved" if body.decision == "approve" else "rejected"
    conn.execute("UPDATE collaterals SET status=?, appraiser_id=?, decision_note=? WHERE id=?", (new, user["id"], body.note, collateral_id))
    audit(conn, user, "decide_collateral", "collateral", collateral_id, new)
    return _col(conn.execute("SELECT * FROM collaterals WHERE id=?", (collateral_id,)).fetchone())
