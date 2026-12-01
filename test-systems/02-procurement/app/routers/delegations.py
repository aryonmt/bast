from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from ..db import now_iso
from ..deps import Conn, PageDep, User, allow, audit, envelope, err, notify
from ..rules import DELEGATION_MAX_DAYS, Role

router = APIRouter(tags=["delegations"])

DELEGATION_SCOPE = "dept_approval"

DELEGATION_SELECT = (
    "SELECT dl.*, g.username AS grantor_username, g.full_name AS grantor_full_name, "
    "u.username AS delegate_username, u.full_name AS delegate_full_name, d.code AS department_code "
    "FROM delegations dl JOIN users g ON g.id = dl.grantor_id JOIN users u ON u.id = dl.delegate_id "
    "JOIN departments d ON d.id = dl.department_id"
)


class DelegationCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delegate_username: str = Field(min_length=1, max_length=50)
    valid_days: int = Field(ge=1, le=DELEGATION_MAX_DAYS)


def _delegation_item(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "grantor_username": row["grantor_username"],
        "grantor_full_name": row["grantor_full_name"],
        "delegate_username": row["delegate_username"],
        "delegate_full_name": row["delegate_full_name"],
        "department_code": row["department_code"],
        "scope": row["scope"],
        "valid_until": row["valid_until"],
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"],
    }


def _load_delegation(conn: sqlite3.Connection, delegation_id: int) -> sqlite3.Row | None:
    return conn.execute(DELEGATION_SELECT + " WHERE dl.id = ?", (delegation_id,)).fetchone()


@router.get(
    "/api/v1/delegations",
    operation_id="list_delegations",
    summary="فهرست تفویض‌ها",
    description="مدیر واحد تفویض‌های صادرشده‌ی خودش و درخواست‌کننده تفویض‌های دریافتی خودش را می‌بیند. مدیر خرید و حسابرس همه را می‌بینند.",
)
def list_delegations(
    actor: Annotated[
        sqlite3.Row,
        allow(Role.DEPT_MANAGER, Role.REQUESTER, Role.PROCUREMENT_MANAGER, Role.AUDITOR),
    ],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    if actor["role"] == Role.DEPT_MANAGER:
        where, params = " WHERE dl.grantor_id = ?", (actor["id"],)
    elif actor["role"] == Role.REQUESTER:
        where, params = " WHERE dl.delegate_id = ?", (actor["id"],)
    else:
        where, params = "", ()
    count_sql = "SELECT COUNT(*) FROM delegations dl" + where
    total = conn.execute(count_sql, params).fetchone()[0]
    rows = conn.execute(
        DELEGATION_SELECT + where + " ORDER BY dl.id DESC LIMIT ? OFFSET ?",
        (*params, page.limit, page.offset),
    ).fetchall()
    return envelope([_delegation_item(r) for r in rows], total, page)


@router.post(
    "/api/v1/delegations",
    operation_id="create_delegation",
    summary="ایجاد تفویض",
    description="مدیر واحد اختیار تأیید واحد را حداکثر برای ۳۰ روز به یک درخواست‌کننده‌ی فعال همان واحد می‌سپارد. هر مدیر در هر زمان فقط یک تفویض فعال دارد.",
    status_code=201,
)
def create_delegation(
    body: DelegationCreateBody,
    actor: Annotated[sqlite3.Row, allow(Role.DEPT_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    delegate = conn.execute("SELECT * FROM users WHERE username = ?", (body.delegate_username,)).fetchone()
    if (
        delegate is None
        or delegate["id"] == actor["id"]
        or delegate["role"] != Role.REQUESTER
        or not delegate["is_active"]
        or actor["department_id"] is None
        or delegate["department_id"] != actor["department_id"]
    ):
        raise err(422, "نامزد تفویض باید درخواست‌کننده‌ی فعال همان واحد باشد", "DELEGATE_NOT_ELIGIBLE")
    existing = conn.execute(
        "SELECT 1 FROM delegations WHERE grantor_id = ? AND is_active = 1 AND valid_until > ?",
        (actor["id"], now_iso()),
    ).fetchone()
    if existing is not None:
        raise err(409, "شما هم‌اکنون یک تفویض فعال دارید", "DUPLICATE")
    valid_until = (datetime.now(timezone.utc) + timedelta(days=body.valid_days)).isoformat(timespec="seconds")
    cur = conn.execute(
        "INSERT INTO delegations (grantor_id, delegate_id, department_id, scope, valid_until, is_active, created_at) "
        "VALUES (?, ?, ?, ?, ?, 1, ?)",
        (actor["id"], delegate["id"], actor["department_id"], DELEGATION_SCOPE, valid_until, now_iso()),
    )
    delegation_id = cur.lastrowid
    audit(conn, actor, "delegation.create", "delegation", delegation_id, f"به {delegate['username']} تا {valid_until}")
    notify(conn, delegate["id"], "تفویض اختیار تأیید", f"اختیار تأیید درخواست‌های واحد تا {valid_until} به شما تفویض شد.")
    row = _load_delegation(conn, delegation_id)
    conn.commit()
    return _delegation_item(row)


@router.delete(
    "/api/v1/delegations/{delegation_id}",
    operation_id="revoke_delegation",
    summary="لغو تفویض",
    description="صادرکننده‌ی تفویض یا مدیر سامانه تفویض را غیرفعال می‌کند. برای دیگران تفویض یافت‌نشده تلقی می‌شود.",
)
def revoke_delegation(delegation_id: int, user: User, conn: Conn) -> dict[str, Any]:
    row = _load_delegation(conn, delegation_id)
    is_grantor = row is not None and user["role"] == Role.DEPT_MANAGER and row["grantor_id"] == user["id"]
    if row is None or not (is_grantor or user["role"] == Role.SYSTEM_ADMIN):
        raise err(404, "تفویض یافت نشد", "NOT_FOUND")
    if not row["is_active"]:
        raise err(409, "تفویض قبلاً لغو شده است", "INVALID_STATE")
    conn.execute("UPDATE delegations SET is_active = 0 WHERE id = ?", (delegation_id,))
    audit(conn, user, "delegation.revoke", "delegation", delegation_id, row["delegate_username"])
    notify(conn, row["delegate_id"], "لغو تفویض", "تفویض اختیار تأیید واحد به شما لغو شد.")
    updated = _load_delegation(conn, delegation_id)
    conn.commit()
    return _delegation_item(updated)
