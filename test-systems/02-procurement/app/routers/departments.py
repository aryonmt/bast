from __future__ import annotations

import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from ..deps import Conn, PageDep, allow, audit, envelope, err
from ..rules import ALL_ROLES, Role

router = APIRouter(tags=["departments"])

STAFF_ROLES = tuple(role for role in ALL_ROLES if role != Role.VENDOR)


class DepartmentCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=2, max_length=10, pattern=r"^[A-Z0-9]+$")
    name: str = Field(min_length=2, max_length=120)
    cost_center: str = Field(min_length=1, max_length=20)
    manager_username: str | None = Field(default=None, min_length=1, max_length=50)


class DepartmentUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    cost_center: str | None = Field(default=None, min_length=1, max_length=20)
    manager_username: str | None = Field(default=None, min_length=1, max_length=50)


DEPARTMENT_SELECT = (
    "SELECT d.id, d.code, d.name, d.cost_center, d.manager_id, m.full_name AS manager_full_name, "
    "m.username AS manager_username FROM departments d LEFT JOIN users m ON m.id = d.manager_id"
)


def _department_item(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "cost_center": row["cost_center"],
        "manager_full_name": row["manager_full_name"],
    }


def _load_department(conn: sqlite3.Connection, dept_id: int) -> sqlite3.Row:
    row = conn.execute(DEPARTMENT_SELECT + " WHERE d.id = ?", (dept_id,)).fetchone()
    if row is None:
        raise err(404, "واحد سازمانی یافت نشد", "NOT_FOUND")
    return row


def _department_detail(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    member_count = conn.execute(
        "SELECT COUNT(*) FROM users WHERE department_id = ? AND is_active = 1", (row["id"],)
    ).fetchone()[0]
    data = _department_item(row)
    data["manager_username"] = row["manager_username"]
    data["member_count"] = member_count
    return data


def _manager_id(conn: sqlite3.Connection, username: str) -> int:
    row = conn.execute(
        "SELECT id FROM users WHERE username = ? AND role = ? AND is_active = 1",
        (username, Role.DEPT_MANAGER),
    ).fetchone()
    if row is None:
        raise err(422, "مدیر واحد باید کاربر فعال با نقش مدیر واحد باشد", "VALIDATION_ERROR")
    return row["id"]


def _ensure_own_department(actor: sqlite3.Row, dept_id: int) -> None:
    if actor["role"] == Role.DEPT_MANAGER and actor["department_id"] != dept_id:
        raise err(404, "واحد سازمانی یافت نشد", "NOT_FOUND")


@router.get(
    "/api/v1/departments",
    operation_id="list_departments",
    summary="فهرست واحدها",
    description="فهرست واحدهای سازمانی با کد، نام، مرکز هزینه و نام مدیر واحد.",
)
def list_departments(
    actor: Annotated[sqlite3.Row, allow(*STAFF_ROLES)],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    total = conn.execute("SELECT COUNT(*) FROM departments").fetchone()[0]
    rows = conn.execute(DEPARTMENT_SELECT + " ORDER BY d.id LIMIT ? OFFSET ?", (page.limit, page.offset)).fetchall()
    return envelope([_department_item(r) for r in rows], total, page)


@router.post(
    "/api/v1/departments",
    operation_id="create_department",
    summary="ایجاد واحد",
    description="مدیر سامانه واحد سازمانی جدید با کد یکتا تعریف می‌کند. کد تکراری پذیرفته نمی‌شود.",
    status_code=201,
)
def create_department(
    body: DepartmentCreateBody,
    actor: Annotated[sqlite3.Row, allow(Role.SYSTEM_ADMIN)],
    conn: Conn,
) -> dict[str, Any]:
    manager_id = _manager_id(conn, body.manager_username) if body.manager_username else None
    if conn.execute("SELECT 1 FROM departments WHERE code = ?", (body.code,)).fetchone() is not None:
        raise err(409, "کد واحد تکراری است", "DUPLICATE")
    cur = conn.execute(
        "INSERT INTO departments (code, name, cost_center, manager_id) VALUES (?, ?, ?, ?)",
        (body.code, body.name, body.cost_center, manager_id),
    )
    dept_id = cur.lastrowid
    audit(conn, actor, "department.create", "department", dept_id, body.code)
    row = _load_department(conn, dept_id)
    conn.commit()
    return _department_detail(conn, row)


@router.get(
    "/api/v1/departments/{dept_id}",
    operation_id="get_department",
    summary="جزئیات واحد",
    description="جزئیات یک واحد سازمانی به‌همراه تعداد اعضای فعال آن.",
)
def get_department(
    dept_id: int,
    actor: Annotated[sqlite3.Row, allow(*STAFF_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    return _department_detail(conn, _load_department(conn, dept_id))


@router.patch(
    "/api/v1/departments/{dept_id}",
    operation_id="update_department",
    summary="ویرایش واحد",
    description="مدیر سامانه نام، مرکز هزینه یا مدیر واحد را تغییر می‌دهد.",
)
def update_department(
    dept_id: int,
    body: DepartmentUpdateBody,
    actor: Annotated[sqlite3.Row, allow(Role.SYSTEM_ADMIN)],
    conn: Conn,
) -> dict[str, Any]:
    _load_department(conn, dept_id)
    manager_id = _manager_id(conn, body.manager_username) if body.manager_username else None
    changes: list[str] = []
    if body.name is not None:
        conn.execute("UPDATE departments SET name = ? WHERE id = ?", (body.name, dept_id))
        changes.append("name")
    if body.cost_center is not None:
        conn.execute("UPDATE departments SET cost_center = ? WHERE id = ?", (body.cost_center, dept_id))
        changes.append("cost_center")
    if manager_id is not None:
        conn.execute("UPDATE departments SET manager_id = ? WHERE id = ?", (manager_id, dept_id))
        changes.append("manager")
    audit(conn, actor, "department.update", "department", dept_id, ",".join(changes))
    row = _load_department(conn, dept_id)
    conn.commit()
    return _department_detail(conn, row)


@router.get(
    "/api/v1/departments/{dept_id}/members",
    operation_id="list_department_members",
    summary="اعضای واحد",
    description="فهرست اعضای یک واحد با نام کاربری، نام، نقش، ایمیل و تلفن. مدیر واحد فقط اعضای واحد خودش را می‌بیند.",
)
def list_department_members(
    dept_id: int,
    actor: Annotated[
        sqlite3.Row,
        allow(Role.DEPT_MANAGER, Role.PROCUREMENT_MANAGER, Role.AUDITOR, Role.SYSTEM_ADMIN),
    ],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    _ensure_own_department(actor, dept_id)
    _load_department(conn, dept_id)
    total = conn.execute("SELECT COUNT(*) FROM users WHERE department_id = ?", (dept_id,)).fetchone()[0]
    rows = conn.execute(
        "SELECT username, full_name, role, email, phone FROM users WHERE department_id = ? "
        "ORDER BY id LIMIT ? OFFSET ?",
        (dept_id, page.limit, page.offset),
    ).fetchall()
    items = [
        {
            "username": r["username"],
            "full_name": r["full_name"],
            "role": r["role"],
            "email": r["email"],
            "phone": r["phone"],
        }
        for r in rows
    ]
    return envelope(items, total, page)


@router.get(
    "/api/v1/departments/{dept_id}/requisition-summary",
    operation_id="department_requisition_summary",
    summary="خلاصه‌ی درخواست‌های واحد",
    description="تعداد درخواست‌های خرید واحد به تفکیک وضعیت و جمع مبالغ برآوردی. مدیر واحد فقط واحد خودش را می‌بیند.",
)
def department_requisition_summary(
    dept_id: int,
    actor: Annotated[sqlite3.Row, allow(Role.DEPT_MANAGER, Role.FINANCE_MANAGER, Role.AUDITOR)],
    conn: Conn,
) -> dict[str, Any]:
    _ensure_own_department(actor, dept_id)
    dept = _load_department(conn, dept_id)
    rows = conn.execute(
        "SELECT status, COUNT(*) AS cnt, COALESCE(SUM(estimated_total), 0) AS total "
        "FROM requisitions WHERE department_id = ? GROUP BY status ORDER BY status",
        (dept_id,),
    ).fetchall()
    by_status = [{"status": r["status"], "count": r["cnt"], "estimated_total": r["total"]} for r in rows]
    return {
        "department_id": dept["id"],
        "department_code": dept["code"],
        "by_status": by_status,
        "total_count": sum(item["count"] for item in by_status),
        "total_estimated": sum(item["estimated_total"] for item in by_status),
    }
