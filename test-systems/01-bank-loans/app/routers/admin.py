"""Administration and session management. Secure (admin-only, validated)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .. import db, schemas
from ..deps import Conn, Row, User, audit, err, require_roles
from .accounts import user_out

ERRS = {401: {"model": schemas.ErrorBody}, 403: {"model": schemas.ErrorBody}, 404: {"model": schemas.ErrorBody},
        409: {"model": schemas.ErrorBody}, 422: {"model": schemas.ErrorBody}}
router = APIRouter(prefix="/api/v1")
ADMIN = Annotated[Row, require_roles("admin")]


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=10, max_length=100)


class SessionOut(BaseModel):
    token_suffix: str
    expires_at: str


class UserCreate(BaseModel):
    username: str = Field(pattern=r"^[a-z][a-z0-9_]{3,30}$")
    password: str = Field(min_length=10, max_length=100)
    role: schemas.Role
    national_id: str = Field(pattern=r"^\d{10}$")
    full_name: str = Field(min_length=2, max_length=80)
    phone: str = Field(default="", pattern=r"^(09\d{9})?$")
    branch_id: int = Field(ge=1, le=2)


class CeilingOut(BaseModel):
    rating: Literal["A", "B", "C", "D"]
    ceiling: int


class CeilingSet(BaseModel):
    ceiling: int = Field(ge=0, le=10_000_000_000)


class RateSet(BaseModel):
    annual_rate: float = Field(ge=0.05, le=0.40)


class ConfigOut(BaseModel):
    ceilings: list[CeilingOut]
    rates: dict[str, float]
    branch_manager_limit: int
    collateral_threshold: int


# ---------- sessions ----------
@router.post("/auth/logout", tags=["auth"], operation_id="logout", summary="خروج", responses=ERRS)
def logout(user: User, conn: Conn):
    """همه‌ی توکن‌های کاربر جاری را باطل می‌کند."""
    conn.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
    audit(conn, user, "logout", "user", user["id"])
    return {"logged_out": True}


@router.get("/auth/sessions", tags=["auth"], operation_id="list_my_sessions", summary="نشست‌های فعال من",
            response_model=list[SessionOut], responses=ERRS)
def my_sessions(user: User, conn: Conn):
    return [SessionOut(token_suffix=r["token"][-6:], expires_at=r["expires_at"])
            for r in conn.execute("SELECT * FROM sessions WHERE user_id=? ORDER BY expires_at", (user["id"],))]


@router.post("/auth/change-password", tags=["auth"], operation_id="change_password", summary="تغییر رمز عبور", responses=ERRS)
def change_password(body: PasswordChange, user: User, conn: Conn):
    """رمز فعلی باید درست باشد. پس از تغییر، همه‌ی توکن‌های قبلی باطل می‌شوند."""
    if not db.verify_password(body.current_password, user["password_hash"]):
        raise err(403, "رمز فعلی اشتباه است", "BAD_CREDENTIALS")
    conn.execute("UPDATE users SET password_hash=? WHERE id=?", (db.hash_password(body.new_password), user["id"]))
    conn.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
    audit(conn, user, "change_password", "user", user["id"])
    return {"changed": True}


# ---------- users ----------
@router.post("/admin/users", status_code=201, tags=["admin"], operation_id="create_user", summary="ایجاد کاربر",
             response_model=schemas.UserOut, responses=ERRS)
def create_user(body: UserCreate, user: ADMIN, conn: Conn):
    """فقط مدیر سامانه. نقش در لحظه‌ی ایجاد تعیین می‌شود و بعداً توسط خود کاربر قابل تغییر نیست."""
    if conn.execute("SELECT 1 FROM users WHERE username=?", (body.username,)).fetchone():
        raise err(409, "نام کاربری تکراری است", "DUPLICATE")
    cur = conn.execute("INSERT INTO users (username, password_hash, role, national_id, full_name, phone, branch_id) VALUES (?,?,?,?,?,?,?)",
                       (body.username, db.hash_password(body.password), body.role, body.national_id, body.full_name, body.phone, body.branch_id))
    audit(conn, user, "create_user", "user", cur.lastrowid, body.role)
    return user_out(conn.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone(), "admin")


@router.get("/admin/users/{user_id}", tags=["admin"], operation_id="get_user", summary="مشاهده‌ی کاربر",
            response_model=schemas.UserOut, responses=ERRS)
def get_user(user_id: int, user: ADMIN, conn: Conn):
    row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if row is None:
        raise err(404, "کاربر یافت نشد", "NOT_FOUND")
    return user_out(row, "admin")


@router.post("/admin/users/{user_id}/deactivate", tags=["admin"], operation_id="deactivate_user", summary="غیرفعال‌سازی کاربر",
             response_model=schemas.UserOut, responses=ERRS)
def deactivate_user(user_id: int, user: ADMIN, conn: Conn):
    """کاربر غیرفعال و همه‌ی توکن‌هایش باطل می‌شود. مدیر نمی‌تواند خودش را غیرفعال کند."""
    row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if row is None:
        raise err(404, "کاربر یافت نشد", "NOT_FOUND")
    if row["id"] == user["id"]:
        raise err(409, "غیرفعال‌سازی خود مجاز نیست", "SELF_DEACTIVATION")
    conn.execute("UPDATE users SET is_active=0 WHERE id=?", (user_id,))
    conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
    audit(conn, user, "deactivate_user", "user", user_id)
    return user_out(conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone(), "admin")


@router.post("/admin/users/{user_id}/reactivate", tags=["admin"], operation_id="reactivate_user", summary="فعال‌سازی دوباره‌ی کاربر",
             response_model=schemas.UserOut, responses=ERRS)
def reactivate_user(user_id: int, user: ADMIN, conn: Conn):
    row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if row is None:
        raise err(404, "کاربر یافت نشد", "NOT_FOUND")
    conn.execute("UPDATE users SET is_active=1 WHERE id=?", (user_id,))
    audit(conn, user, "reactivate_user", "user", user_id)
    return user_out(conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone(), "admin")


# ---------- configuration ----------
@router.get("/admin/config", tags=["admin"], operation_id="get_config", summary="پیکربندی سامانه",
            response_model=ConfigOut, responses=ERRS)
def get_config(user: ADMIN, conn: Conn):
    return ConfigOut(ceilings=[CeilingOut(rating=r, ceiling=db.ceiling_for(conn, r)) for r in "ABCD"],
                     rates={c: db.product_rate(conn, c) for c in db.PRODUCTS}, branch_manager_limit=db.BRANCH_MANAGER_LIMIT,
                     collateral_threshold=db.COLLATERAL_THRESHOLD)


@router.put("/admin/ceilings/{rating}", tags=["admin"], operation_id="set_credit_ceiling", summary="تنظیم سقف اعتبار یک رتبه",
            response_model=CeilingOut, responses=ERRS)
def set_ceiling(rating: Literal["A", "B", "C", "D"], body: CeilingSet, user: ADMIN, conn: Conn):
    """سقف رتبه‌ها باید نزولی بماند (A ≥ B ≥ C ≥ D) و سقف D صفر بماند."""
    ceilings = {r: db.ceiling_for(conn, r) for r in "ABCD"}
    ceilings[rating] = body.ceiling
    if ceilings["D"] != 0 or not (ceilings["A"] >= ceilings["B"] >= ceilings["C"] >= ceilings["D"]):
        raise err(422, "ترتیب یا مقدار سقف‌ها نامعتبر است", "INVALID_CEILINGS")
    conn.execute("INSERT INTO config (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (f"ceiling_{rating}", str(body.ceiling)))
    audit(conn, user, "set_ceiling", "config", None, f"{rating}={body.ceiling}")
    return CeilingOut(rating=rating, ceiling=body.ceiling)


@router.put("/admin/products/{code}/rate", tags=["admin"], operation_id="set_product_rate", summary="تنظیم نرخ سود محصول",
            responses=ERRS)
def set_rate(code: schemas.ProductCode, body: RateSet, user: ADMIN, conn: Conn):
    """نرخ جدید فقط روی درخواست‌های بعدی اثر دارد و بین ۵٪ و ۴۰٪ است."""
    conn.execute("INSERT INTO config (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (f"rate_{code}", str(body.annual_rate)))
    audit(conn, user, "set_rate", "config", None, f"{code}={body.annual_rate}")
    return {"code": code, "annual_rate": body.annual_rate}
