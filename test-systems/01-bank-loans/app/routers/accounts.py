"""Authentication, users, products, credit info, reports and audit endpoints."""

from __future__ import annotations

import csv
import io
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response

from .. import db, schemas
from ..deps import (Conn, User, audit, committed_exposure, customer_ceiling, err, issue_token, mask_nid,
                    require_roles, test_mode)

ERRS = {401: {"model": schemas.ErrorBody}, 403: {"model": schemas.ErrorBody}, 404: {"model": schemas.ErrorBody}}

router = APIRouter(prefix="/api/v1")


def user_out(row, viewer_role: str | None = None) -> schemas.UserOut:
    nid = row["national_id"]
    return schemas.UserOut(
        id=row["id"], username=row["username"], role=row["role"], full_name=row["full_name"], phone=row["phone"],
        branch_id=row["branch_id"], national_id=nid if viewer_role in (None, "admin") else mask_nid(nid),
    )


@router.post("/auth/login", tags=["auth"], operation_id="login", summary="ورود و دریافت توکن",
             response_model=schemas.TokenResponse, responses={401: {"model": schemas.ErrorBody}})
def login(body: schemas.LoginRequest, conn: Conn):
    """با نام کاربری و رمز عبور وارد می‌شود و توکن Bearer برمی‌گرداند. توکن ۸ ساعت اعتبار دارد."""
    row = conn.execute("SELECT * FROM users WHERE username=?", (body.username,)).fetchone()
    if row is None or not row["is_active"] or not db.verify_password(body.password, row["password_hash"]):
        raise err(401, "نام کاربری یا رمز عبور اشتباه است", "BAD_CREDENTIALS")
    token = issue_token(conn, row["id"])
    audit(conn, row, "login", "user", row["id"])
    return schemas.TokenResponse(access_token=token, expires_in=8 * 3600, role=row["role"])


@router.get("/auth/me", tags=["auth"], operation_id="get_current_user", summary="اطلاعات کاربر جاری",
            response_model=schemas.UserOut, responses=ERRS)
def me(user: User):
    """مشخصات کاربر وارد‌شده (نقش، شعبه). کد ملی برای همه‌ی نقش‌ها به‌جز مدیر سامانه ماسک می‌شود."""
    return user_out(user, user["role"])


@router.patch("/users/me", tags=["users"], operation_id="update_my_profile", summary="ویرایش اطلاعات تماس من",
              response_model=schemas.UserOut, responses=ERRS)
def update_profile(body: schemas.ProfileUpdate, user: User, conn: Conn):
    """نام کامل و تلفن همراه کاربر جاری را ویرایش می‌کند. تغییر نقش، شعبه و کد ملی فقط از مسیر مدیریتی مجاز است."""
    changes = body.model_dump(exclude_none=True)
    protected = {"id", "username", "password_hash"}
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
    allowed = columns - protected
    for key, value in changes.items():
        if key in allowed:
            conn.execute(f"UPDATE users SET {key}=? WHERE id=?", (value, user["id"]))
    audit(conn, user, "update_profile", "user", user["id"], ",".join(changes))
    fresh = conn.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
    return user_out(fresh, fresh["role"])


@router.get("/products", tags=["catalog"], operation_id="list_products", summary="فهرست محصولات تسهیلاتی",
            response_model=list[schemas.ProductOut])
def list_products(conn: Conn):
    """فهرست عمومی محصولات و نرخ‌ها؛ نیاز به ورود ندارد."""
    return [
        schemas.ProductOut(code=code, title=p["title"], annual_rate=db.product_rate(conn, code), min_term_months=p["min_term"],
                           max_term_months=p["max_term"], min_amount=db.MIN_AMOUNT)
        for code, p in db.PRODUCTS.items()
    ]


@router.get("/customers/me/credit-summary", tags=["credit"], operation_id="get_my_credit_summary",
            summary="خلاصه‌ی اعتبار من", response_model=schemas.CreditSummary, responses=ERRS)
def my_credit_summary(user: Annotated[dict, require_roles("customer")], conn: Conn):
    """رتبه، سقف و ظرفیت باقی‌مانده‌ی اعتبار مشتری. جزئیات گزارش اعتباری برای مشتری نمایش داده نمی‌شود."""
    rating, ceiling = customer_ceiling(conn, user["id"])
    exposure = committed_exposure(conn, user["id"])
    return schemas.CreditSummary(rating=rating, ceiling=ceiling, committed_exposure=exposure,
                                 available=max(ceiling - exposure, 0))


@router.get("/customers/{customer_id}/credit-report", tags=["credit"], operation_id="get_credit_report",
            summary="گزارش اعتباری مشتری", response_model=schemas.CreditReport, responses=ERRS)
def credit_report(customer_id: int, user: Annotated[dict, require_roles("credit_officer", "branch_manager", "regional_manager", "auditor")], conn: Conn):
    """گزارش اعتباری کامل (امتیاز، درآمد، چک برگشتی). کارشناس و مدیر شعبه فقط مشتریان شعبه‌ی خود را می‌بینند."""
    cust = conn.execute("SELECT * FROM users WHERE id=? AND role='customer'", (customer_id,)).fetchone()
    if cust is None or (user["role"] in ("credit_officer", "branch_manager") and cust["branch_id"] != user["branch_id"]):
        raise err(404, "مشتری یافت نشد", "NOT_FOUND")
    prof = conn.execute("SELECT * FROM credit_profiles WHERE customer_id=?", (customer_id,)).fetchone()
    if prof is None:
        raise err(404, "پرونده‌ی اعتباری یافت نشد", "NOT_FOUND")
    nid = cust["national_id"] if user["role"] != "auditor" else mask_nid(cust["national_id"])
    return schemas.CreditReport(customer_id=customer_id, customer_name=cust["full_name"], national_id=nid,
                                rating=prof["rating"], score=prof["score"], monthly_income=prof["monthly_income"],
                                bounced_cheques=prof["bounced_cheques"], report_notes=prof["report_notes"])


@router.get("/reports/loans", tags=["reports"], operation_id="export_loans_report", summary="گزارش تسهیلات",
            responses={**ERRS, 200: {"content": {"application/json": {}, "text/csv": {}}, "description": "JSON یا CSV"}})
def loans_report(user: Annotated[dict, require_roles("auditor", "regional_manager")], conn: Conn,
                 fmt: Annotated[Literal["json", "csv"], Query(alias="format")] = "json",
                 status: str | None = None):
    """گزارش مدیریتی همه‌ی تسهیلات برای ممیز و مدیر منطقه. کد ملی مشتریان در گزارش باید ماسک شود."""
    sql = ("SELECT a.*, u.full_name, u.national_id FROM applications a JOIN users u ON u.id=a.customer_id")
    params: list = []
    if status:
        sql += " WHERE a.status=?"
        params.append(status)
    rows = conn.execute(sql + " ORDER BY a.id", params).fetchall()
    audit(conn, user, "export_report", "report", None, fmt)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["application_no", "customer_name", "customer_national_id", "branch_id", "product_code", "amount", "status", "outstanding_balance"])
        for r in rows:
            w.writerow([r["application_no"], r["full_name"], r["national_id"], r["branch_id"], r["product_code"], r["amount"], r["status"], r["outstanding_balance"]])
        return Response(buf.getvalue(), media_type="text/csv")
    items = [schemas.LoanReportRow(application_no=r["application_no"], customer_name=r["full_name"],
                                   customer_national_id=mask_nid(r["national_id"]), branch_id=r["branch_id"],
                                   product_code=r["product_code"], amount=r["amount"], status=r["status"],
                                   outstanding_balance=r["outstanding_balance"]) for r in rows]
    return schemas.LoanReport(rows=items, total=len(items))


@router.get("/audit-log", tags=["audit"], operation_id="list_audit_log", summary="دفتر ممیزی",
            response_model=list[schemas.AuditEntry], responses=ERRS)
def audit_log(user: Annotated[dict, require_roles("auditor", "admin")], conn: Conn, limit: Annotated[int, Query(ge=1, le=200)] = 50):
    """آخرین رویدادهای ثبت‌شده؛ فقط ممیز و مدیر سامانه."""
    rows = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [schemas.AuditEntry(**{k: r[k] for k in r.keys()}) for r in rows]


@router.get("/admin/users", tags=["admin"], operation_id="list_users", summary="فهرست کاربران",
            response_model=list[schemas.UserOut], responses=ERRS)
def list_users(user: Annotated[dict, require_roles("admin")], conn: Conn):
    """فهرست همه‌ی کاربران؛ فقط مدیر سامانه."""
    return [user_out(r, "admin") for r in conn.execute("SELECT * FROM users ORDER BY id").fetchall()]


@router.post("/admin/test-data/reset", tags=["admin"], operation_id="reset_test_data",
             summary="بازنشانی داده‌ی آزمایشی", response_model=schemas.ResetResult, responses=ERRS)
def reset_test_data(user: Annotated[dict, require_roles("admin")], conn: Conn):
    """فقط در محیط آزمایشی (LOANSVC_TEST_MODE=1): همه‌ی داده‌ها را پاک و داده‌ی نمونه را دوباره می‌سازد. توکن‌ها باطل می‌شوند."""
    if not test_mode():
        raise err(403, "بازنشانی فقط در محیط آزمایشی مجاز است", "NOT_TEST_MODE")
    db.init_db(conn, force=True)
    return schemas.ResetResult(reset=True, users=conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"])
