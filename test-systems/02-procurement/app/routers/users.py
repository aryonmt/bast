from __future__ import annotations

import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from ..db import now_iso
from ..deps import Conn, PageDep, User, allow, audit, envelope, err, mask_national_id
from ..rules import ALL_ROLES, NATIONAL_ID_PATTERN, PASSWORD_MIN_LENGTH, Role
from ..security import hash_password

router = APIRouter(tags=["users"])

DEPARTMENT_ROLES = (Role.REQUESTER, Role.DEPT_MANAGER)
STAFF_ROLES = tuple(role for role in ALL_ROLES if role != Role.VENDOR)
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
PHONE_PATTERN = r"^\+?[0-9\-]{6,20}$"


class ProfileUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str | None = Field(default=None, max_length=120, pattern=EMAIL_PATTERN)
    phone: str | None = Field(default=None, max_length=20, pattern=PHONE_PATTERN)


class UserCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.\-]+$")
    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=200)
    full_name: str = Field(min_length=2, max_length=120)
    role: str = Field(min_length=1, max_length=40)
    department_code: str | None = Field(default=None, min_length=1, max_length=20)
    vendor_id: int | None = Field(default=None, ge=1)
    email: str = Field(max_length=120, pattern=EMAIL_PATTERN)
    phone: str = Field(max_length=20, pattern=PHONE_PATTERN)
    national_id: str = Field(pattern=NATIONAL_ID_PATTERN)
    personnel_code: str = Field(min_length=1, max_length=30)
    grade: int = Field(ge=1, le=12)


class UserUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    email: str | None = Field(default=None, max_length=120, pattern=EMAIL_PATTERN)
    phone: str | None = Field(default=None, max_length=20, pattern=PHONE_PATTERN)
    department_code: str | None = Field(default=None, min_length=1, max_length=20)
    grade: int | None = Field(default=None, ge=1, le=12)
    personnel_code: str | None = Field(default=None, min_length=1, max_length=30)
    is_active: bool | None = None


class ResetPasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=200)


def _department_code(conn: sqlite3.Connection, department_id: int | None) -> str | None:
    if department_id is None:
        return None
    row = conn.execute("SELECT code FROM departments WHERE id = ?", (department_id,)).fetchone()
    return row["code"] if row else None


def _department_id(conn: sqlite3.Connection, code: str) -> int:
    row = conn.execute("SELECT id FROM departments WHERE code = ?", (code,)).fetchone()
    if row is None:
        raise err(422, "واحد سازمانی معتبر نیست", "VALIDATION_ERROR")
    return row["id"]


def _full_user(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "username": row["username"],
        "full_name": row["full_name"],
        "role": row["role"],
        "department_code": _department_code(conn, row["department_id"]),
        "vendor_id": row["vendor_id"],
        "email": row["email"],
        "phone": row["phone"],
        "national_id": row["national_id"],
        "personnel_code": row["personnel_code"],
        "grade": row["grade"],
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"],
    }


def _load_user(conn: sqlite3.Connection, user_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise err(404, "کاربر یافت نشد", "NOT_FOUND")
    return row


def _my_profile(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "username": row["username"],
        "full_name": row["full_name"],
        "role": row["role"],
        "department_code": _department_code(conn, row["department_id"]),
        "email": row["email"],
        "phone": row["phone"],
        "national_id_masked": mask_national_id(row["national_id"]),
    }


@router.get(
    "/api/v1/users/me",
    operation_id="get_my_profile",
    summary="پروفایل من",
    description="پروفایل کاربر جاری را با کد ملی ماسک‌شده برمی‌گرداند.",
)
def get_my_profile(user: User, conn: Conn) -> dict[str, Any]:
    return _my_profile(conn, user)


@router.patch(
    "/api/v1/users/me",
    operation_id="update_my_profile",
    summary="ویرایش پروفایل من",
    description="فقط ایمیل و تلفن کاربر جاری قابل ویرایش است. هر فیلد دیگری خطای اعتبارسنجی می‌دهد.",
)
def update_my_profile(body: ProfileUpdateBody, user: User, conn: Conn) -> dict[str, Any]:
    changes: list[str] = []
    if body.email is not None:
        conn.execute("UPDATE users SET email = ? WHERE id = ?", (body.email, user["id"]))
        changes.append("email")
    if body.phone is not None:
        conn.execute("UPDATE users SET phone = ? WHERE id = ?", (body.phone, user["id"]))
        changes.append("phone")
    audit(conn, user, "user.update_profile", "user", user["id"], ",".join(changes))
    row = _load_user(conn, user["id"])
    conn.commit()
    return _my_profile(conn, row)


@router.get(
    "/api/v1/users",
    operation_id="list_users",
    summary="فهرست کاربران",
    description="فهرست صفحه‌بندی‌شده‌ی کاربران برای مدیر سامانه، بدون کد ملی.",
)
def list_users(
    actor: Annotated[sqlite3.Row, allow(Role.SYSTEM_ADMIN)],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    total = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    rows = conn.execute(
        "SELECT u.id, u.username, u.full_name, u.role, d.code AS department_code, u.is_active "
        "FROM users u LEFT JOIN departments d ON d.id = u.department_id "
        "ORDER BY u.id LIMIT ? OFFSET ?",
        (page.limit, page.offset),
    ).fetchall()
    items = [
        {
            "id": r["id"],
            "username": r["username"],
            "full_name": r["full_name"],
            "role": r["role"],
            "department_code": r["department_code"],
            "is_active": bool(r["is_active"]),
        }
        for r in rows
    ]
    return envelope(items, total, page)


@router.post(
    "/api/v1/users",
    operation_id="create_user",
    summary="ایجاد کاربر",
    description="کاربر جدید با نقش، واحد یا تأمین‌کننده‌ی مربوط ایجاد می‌کند. نام کاربری تکراری پذیرفته نمی‌شود.",
    status_code=201,
)
def create_user(
    body: UserCreateBody,
    actor: Annotated[sqlite3.Row, allow(Role.SYSTEM_ADMIN)],
    conn: Conn,
) -> dict[str, Any]:
    if body.role not in ALL_ROLES:
        raise err(422, "نقش معتبر نیست", "VALIDATION_ERROR")
    department_id = None
    vendor_id = None
    if body.role in DEPARTMENT_ROLES:
        if not body.department_code:
            raise err(422, "برای این نقش، واحد سازمانی الزامی است", "VALIDATION_ERROR")
        department_id = _department_id(conn, body.department_code)
    elif body.department_code is not None:
        raise err(422, "این نقش به واحد سازمانی تعلق ندارد", "VALIDATION_ERROR")
    if body.role == Role.VENDOR:
        if body.vendor_id is None:
            raise err(422, "برای کاربر تأمین‌کننده، شناسه‌ی تأمین‌کننده الزامی است", "VALIDATION_ERROR")
        if conn.execute("SELECT 1 FROM vendors WHERE id = ?", (body.vendor_id,)).fetchone() is None:
            raise err(422, "تأمین‌کننده معتبر نیست", "VALIDATION_ERROR")
        vendor_id = body.vendor_id
    elif body.vendor_id is not None:
        raise err(422, "این نقش به تأمین‌کننده متصل نمی‌شود", "VALIDATION_ERROR")
    if conn.execute("SELECT 1 FROM users WHERE username = ?", (body.username,)).fetchone() is not None:
        raise err(409, "نام کاربری تکراری است", "DUPLICATE")
    cur = conn.execute(
        "INSERT INTO users (username, password_hash, full_name, role, department_id, vendor_id, email, phone, "
        "national_id, personnel_code, grade, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
        (
            body.username,
            hash_password(body.password),
            body.full_name,
            body.role,
            department_id,
            vendor_id,
            body.email,
            body.phone,
            body.national_id,
            body.personnel_code,
            body.grade,
            now_iso(),
        ),
    )
    new_id = cur.lastrowid
    audit(conn, actor, "user.create", "user", new_id, f"{body.username} ({body.role})")
    row = _load_user(conn, new_id)
    conn.commit()
    return _full_user(conn, row)


@router.get(
    "/api/v1/users/directory",
    operation_id="staff_directory",
    summary="دفترچه‌ی کارکنان",
    description="فهرست کارکنان فعال سازمان با نام، واحد، ایمیل و تلفن. کاربران تأمین‌کننده در آن نیستند.",
)
def staff_directory(
    actor: Annotated[sqlite3.Row, allow(*STAFF_ROLES)],
    conn: Conn,
    page: PageDep,
    department_code: Annotated[str | None, Query(max_length=20)] = None,
) -> dict[str, Any]:
    params = (Role.VENDOR, department_code or None, department_code or None)
    base = (
        "FROM users u LEFT JOIN departments d ON d.id = u.department_id "
        "WHERE u.is_active = 1 AND u.role <> ? AND (? IS NULL OR d.code = ?)"
    )
    total = conn.execute("SELECT COUNT(*) " + base, params).fetchone()[0]
    rows = conn.execute(
        "SELECT u.id, u.full_name, d.code AS department_code, u.email, u.phone "
        + base
        + " ORDER BY u.id LIMIT ? OFFSET ?",
        (*params, page.limit, page.offset),
    ).fetchall()
    items = [
        {
            "id": r["id"],
            "full_name": r["full_name"],
            "department_code": r["department_code"],
            "email": r["email"],
            "phone": r["phone"],
        }
        for r in rows
    ]
    return envelope(items, total, page)


@router.get(
    "/api/v1/users/{user_id}",
    operation_id="get_user",
    summary="پروفایل کامل کاربر",
    description="پروفایل کامل یک کاربر شامل کد ملی، شماره‌ی پرسنلی و پایه‌ی حقوقی را برمی‌گرداند.",
)
def get_user(user_id: int, user: User, conn: Conn) -> dict[str, Any]:
    row = _load_user(conn, user_id)
    return _full_user(conn, row)


@router.patch(
    "/api/v1/users/{user_id}",
    operation_id="update_user",
    summary="ویرایش کاربر",
    description="مدیر سامانه مشخصات کاربر را ویرایش می‌کند. نقش و نام کاربری قابل تغییر نیستند.",
)
def update_user(
    user_id: int,
    body: UserUpdateBody,
    actor: Annotated[sqlite3.Row, allow(Role.SYSTEM_ADMIN)],
    conn: Conn,
) -> dict[str, Any]:
    target = _load_user(conn, user_id)
    updates: list[tuple[str, Any]] = []
    if body.department_code is not None:
        if target["role"] not in DEPARTMENT_ROLES:
            raise err(422, "این نقش به واحد سازمانی تعلق ندارد", "VALIDATION_ERROR")
        updates.append(("department_id", _department_id(conn, body.department_code)))
    if body.is_active is False and target["id"] == actor["id"]:
        raise err(409, "غیرفعال‌کردن حساب خود مجاز نیست", "INVALID_STATE")
    if body.full_name is not None:
        updates.append(("full_name", body.full_name))
    if body.email is not None:
        updates.append(("email", body.email))
    if body.phone is not None:
        updates.append(("phone", body.phone))
    if body.grade is not None:
        updates.append(("grade", body.grade))
    if body.personnel_code is not None:
        updates.append(("personnel_code", body.personnel_code))
    if body.is_active is not None:
        updates.append(("is_active", 1 if body.is_active else 0))
    statements = {
        "department_id": "UPDATE users SET department_id = ? WHERE id = ?",
        "full_name": "UPDATE users SET full_name = ? WHERE id = ?",
        "email": "UPDATE users SET email = ? WHERE id = ?",
        "phone": "UPDATE users SET phone = ? WHERE id = ?",
        "grade": "UPDATE users SET grade = ? WHERE id = ?",
        "personnel_code": "UPDATE users SET personnel_code = ? WHERE id = ?",
        "is_active": "UPDATE users SET is_active = ? WHERE id = ?",
    }
    for column, value in updates:
        conn.execute(statements[column], (value, user_id))
    if body.is_active is False:
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    audit(conn, actor, "user.update", "user", user_id, ",".join(column for column, _ in updates))
    row = _load_user(conn, user_id)
    conn.commit()
    return _full_user(conn, row)


@router.post(
    "/api/v1/users/{user_id}/deactivate",
    operation_id="deactivate_user",
    summary="غیرفعال‌کردن کاربر",
    description="حساب کاربر را غیرفعال و همه‌ی نشست‌های او را حذف می‌کند. مدیر سامانه نمی‌تواند حساب خودش را غیرفعال کند.",
)
def deactivate_user(
    user_id: int,
    actor: Annotated[sqlite3.Row, allow(Role.SYSTEM_ADMIN)],
    conn: Conn,
) -> dict[str, Any]:
    target = _load_user(conn, user_id)
    if target["id"] == actor["id"]:
        raise err(409, "غیرفعال‌کردن حساب خود مجاز نیست", "INVALID_STATE")
    conn.execute("UPDATE users SET is_active = 0 WHERE id = ?", (user_id,))
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    audit(conn, actor, "user.deactivate", "user", user_id, target["username"])
    conn.commit()
    return {"id": user_id, "is_active": False}


@router.post(
    "/api/v1/users/{user_id}/reset-password",
    operation_id="reset_user_password",
    summary="بازنشانی رمز کاربر",
    description="مدیر سامانه رمز تازه‌ای برای کاربر تعیین می‌کند و همه‌ی نشست‌های او حذف می‌شوند.",
)
def reset_user_password(
    user_id: int,
    body: ResetPasswordBody,
    actor: Annotated[sqlite3.Row, allow(Role.SYSTEM_ADMIN)],
    conn: Conn,
) -> dict[str, str]:
    target = _load_user(conn, user_id)
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(body.new_password), user_id))
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    audit(conn, actor, "user.reset_password", "user", user_id, target["username"])
    conn.commit()
    return {"status": "ok"}
