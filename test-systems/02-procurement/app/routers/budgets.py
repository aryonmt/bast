from __future__ import annotations

import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from ..db import now_iso
from ..deps import Conn, PageDep, User, allow, audit, ensure_role, envelope, err
from ..rules import REJECT_MIN_REASON, Role

router = APIRouter(tags=["budgets"])

BUDGET_SELECT = (
    "SELECT b.*, d.code AS department_code, d.name AS department_name "
    "FROM budgets b JOIN departments d ON d.id = b.department_id"
)


class BudgetCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_code: str = Field(min_length=1, max_length=20)
    fiscal_year: int = Field(ge=1300, le=1500)
    allocated: int = Field(gt=0)


class BudgetTransferBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to_budget_id: int = Field(ge=1)
    amount: int = Field(gt=0)
    reason: str = Field(min_length=REJECT_MIN_REASON, max_length=500)


def budget_view(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "department_id": row["department_id"],
        "department_code": row["department_code"],
        "department_name": row["department_name"],
        "fiscal_year": row["fiscal_year"],
        "allocated": row["allocated"],
        "committed": row["committed"],
        "spent": row["spent"],
        "remaining": row["allocated"] - row["committed"] - row["spent"],
    }


def load_budget(conn: sqlite3.Connection, budget_id: int) -> sqlite3.Row:
    row = conn.execute(f"{BUDGET_SELECT} WHERE b.id = ?", (budget_id,)).fetchone()
    if row is None:
        raise err(404, "بودجه یافت نشد", "NOT_FOUND")
    return row


def load_visible_budget(conn: sqlite3.Connection, user: sqlite3.Row, budget_id: int) -> sqlite3.Row:
    row = load_budget(conn, budget_id)
    if user["role"] == Role.DEPT_MANAGER and row["department_id"] != user["department_id"]:
        raise err(404, "بودجه یافت نشد", "NOT_FOUND")
    return row


def add_ledger(
    conn: sqlite3.Connection,
    budget_id: int,
    entry_type: str,
    amount: int,
    ref_type: str,
    ref_id: int,
    actor_id: int,
) -> None:
    conn.execute(
        "INSERT INTO budget_ledger (budget_id, entry_type, amount, ref_type, ref_id, actor_id, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (budget_id, entry_type, amount, ref_type, ref_id, actor_id, now_iso()),
    )


@router.get(
    "/api/v1/budgets",
    operation_id="list_budgets",
    summary="فهرست بودجه‌ها",
    description="بودجه‌ی واحدها را با تخصیص، تعهد، هزینه و مانده برمی‌گرداند. فیلتر سال مالی و کد واحد اختیاری است.",
)
def list_budgets(
    actor: Annotated[sqlite3.Row, allow(Role.FINANCE_MANAGER, Role.PROCUREMENT_MANAGER, Role.AUDITOR)],
    conn: Conn,
    page: PageDep,
    fiscal_year: Annotated[int | None, Query(ge=1300, le=1500)] = None,
    department_code: Annotated[str | None, Query(max_length=20)] = None,
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []
    if fiscal_year is not None:
        clauses.append("b.fiscal_year = ?")
        params.append(fiscal_year)
    if department_code:
        clauses.append("d.code = ?")
        params.append(department_code)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    total = conn.execute(
        f"SELECT COUNT(*) FROM budgets b JOIN departments d ON d.id = b.department_id{where}", params
    ).fetchone()[0]
    rows = conn.execute(
        f"{BUDGET_SELECT}{where} ORDER BY b.fiscal_year DESC, b.id LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    ).fetchall()
    return envelope([budget_view(row) for row in rows], total, page)


@router.post(
    "/api/v1/budgets",
    operation_id="create_budget",
    summary="ایجاد بودجه",
    description="بودجه‌ی سالانه‌ی یک واحد را با مبلغ تخصیص ایجاد می‌کند. برای هر واحد در هر سال فقط یک بودجه مجاز است و تخصیص در دفتر بودجه ثبت می‌شود.",
    status_code=201,
)
def create_budget(
    body: BudgetCreateBody,
    actor: Annotated[sqlite3.Row, allow(Role.FINANCE_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    dept = conn.execute("SELECT id FROM departments WHERE code = ?", (body.department_code,)).fetchone()
    if dept is None:
        raise err(404, "واحد یافت نشد", "NOT_FOUND")
    exists = conn.execute(
        "SELECT 1 FROM budgets WHERE department_id = ? AND fiscal_year = ?", (dept["id"], body.fiscal_year)
    ).fetchone()
    if exists:
        raise err(409, "برای این واحد در این سال بودجه تعریف شده است", "DUPLICATE")
    cur = conn.execute(
        "INSERT INTO budgets (department_id, fiscal_year, allocated, committed, spent) VALUES (?, ?, ?, 0, 0)",
        (dept["id"], body.fiscal_year, body.allocated),
    )
    budget_id = cur.lastrowid
    add_ledger(conn, budget_id, "allocate", body.allocated, "budget", budget_id, actor["id"])
    audit(conn, actor, "budget.create", "budget", budget_id, f"{body.department_code} {body.fiscal_year}: {body.allocated}")
    conn.commit()
    return budget_view(load_budget(conn, budget_id))


@router.get(
    "/api/v1/budgets/{budget_id}",
    operation_id="get_budget",
    summary="جزئیات بودجه",
    description="جزئیات یک بودجه و مانده‌ی آن را برمی‌گرداند. مدیر واحد فقط بودجه‌ی واحد خودش را می‌بیند.",
)
def get_budget(budget_id: int, user: User, conn: Conn) -> dict[str, Any]:
    ensure_role(user, Role.FINANCE_MANAGER, Role.PROCUREMENT_MANAGER, Role.AUDITOR, Role.DEPT_MANAGER)
    return budget_view(load_visible_budget(conn, user, budget_id))


@router.post(
    "/api/v1/budgets/{budget_id}/transfer",
    operation_id="transfer_budget",
    summary="انتقال بودجه",
    description="بخشی از مانده‌ی یک بودجه را به بودجه‌ی واحد دیگری در همان سال مالی منتقل می‌کند. مبلغ نباید از مانده‌ی مبدا بیشتر باشد و هر دو طرف در دفتر بودجه ثبت می‌شوند.",
)
def transfer_budget(
    budget_id: int,
    body: BudgetTransferBody,
    actor: Annotated[sqlite3.Row, allow(Role.FINANCE_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    source = load_budget(conn, budget_id)
    target = load_budget(conn, body.to_budget_id)
    if source["id"] == target["id"]:
        raise err(422, "بودجه‌ی مبدا و مقصد نباید یکسان باشند", "VALIDATION_ERROR")
    if source["fiscal_year"] != target["fiscal_year"]:
        raise err(409, "انتقال فقط بین بودجه‌های یک سال مالی مجاز است", "INVALID_STATE")
    remaining = source["allocated"] - source["committed"] - source["spent"]
    if body.amount > remaining:
        raise err(409, "مانده‌ی بودجه‌ی مبدا کافی نیست", "BUDGET_INSUFFICIENT")
    conn.execute("UPDATE budgets SET allocated = allocated - ? WHERE id = ?", (body.amount, source["id"]))
    conn.execute("UPDATE budgets SET allocated = allocated + ? WHERE id = ?", (body.amount, target["id"]))
    add_ledger(conn, source["id"], "transfer_out", -body.amount, "budget", target["id"], actor["id"])
    add_ledger(conn, target["id"], "transfer_in", body.amount, "budget", source["id"], actor["id"])
    audit(
        conn,
        actor,
        "budget.transfer",
        "budget",
        source["id"],
        f"{body.amount} به بودجه‌ی {target['id']}: {body.reason}",
    )
    conn.commit()
    return {
        "from_budget": budget_view(load_budget(conn, source["id"])),
        "to_budget": budget_view(load_budget(conn, target["id"])),
        "amount": body.amount,
        "reason": body.reason,
    }


@router.get(
    "/api/v1/budgets/{budget_id}/ledger",
    operation_id="budget_ledger",
    summary="دفتر بودجه",
    description="ردیف‌های دفتر یک بودجه شامل تخصیص، تعهد، هزینه و انتقال را برمی‌گرداند. مدیر واحد فقط دفتر بودجه‌ی واحد خودش را می‌بیند.",
)
def budget_ledger(budget_id: int, user: User, conn: Conn, page: PageDep) -> dict[str, Any]:
    ensure_role(user, Role.FINANCE_MANAGER, Role.AUDITOR, Role.DEPT_MANAGER)
    budget = load_visible_budget(conn, user, budget_id)
    total = conn.execute("SELECT COUNT(*) FROM budget_ledger WHERE budget_id = ?", (budget["id"],)).fetchone()[0]
    rows = conn.execute(
        "SELECT l.*, u.username AS actor_username FROM budget_ledger l "
        "LEFT JOIN users u ON u.id = l.actor_id WHERE l.budget_id = ? "
        "ORDER BY l.created_at, l.id LIMIT ? OFFSET ?",
        (budget["id"], page.limit, page.offset),
    ).fetchall()
    items = [
        {
            "id": row["id"],
            "entry_type": row["entry_type"],
            "amount": row["amount"],
            "ref_type": row["ref_type"],
            "ref_id": row["ref_id"],
            "actor_username": row["actor_username"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]
    return envelope(items, total, page)
