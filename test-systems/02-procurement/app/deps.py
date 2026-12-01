"""Shared FastAPI dependencies, role guards, visibility rules and audit helpers.

Import these names in routers; do not re-implement them locally.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import db
from .rules import BUSINESS_VIEW_ROLES, PAGE_DEFAULT, PAGE_MAX, PROCUREMENT_VIEW_ROLES, TOKEN_TTL_SECONDS, Role
from .security import new_token

bearer = HTTPBearer(auto_error=False, description="توکن دریافتی از POST /api/v1/auth/login")


def err(status: int, detail: str, code: str) -> HTTPException:
    """Build the standard error response: {"detail": <Persian message>, "code": <CODE>}."""
    return HTTPException(status_code=status, detail={"detail": detail, "code": code})


def get_db() -> Iterator[sqlite3.Connection]:
    conn = db.connect()
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


Conn = Annotated[sqlite3.Connection, Depends(get_db)]


def current_user(
    conn: Conn,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> sqlite3.Row:
    if creds is None:
        raise err(401, "توکن ارسال نشده است", "UNAUTHENTICATED")
    row = conn.execute(
        "SELECT u.*, s.expires_at AS session_expires_at FROM sessions s "
        "JOIN users u ON u.id = s.user_id WHERE s.token = ?",
        (creds.credentials,),
    ).fetchone()
    if row is None or row["session_expires_at"] < db.now_iso():
        raise err(401, "توکن نامعتبر یا منقضی است", "UNAUTHENTICATED")
    if not row["is_active"]:
        raise err(403, "حساب کاربری غیرفعال است", "ACCOUNT_DISABLED")
    return row


User = Annotated[sqlite3.Row, Depends(current_user)]


def ensure_role(user: sqlite3.Row, *roles: str) -> None:
    if user["role"] not in roles:
        raise err(403, "نقش شما مجاز به این عملیات نیست", "FORBIDDEN_ROLE")


def allow(*roles: str) -> Any:
    """Dependency that returns the current user only when its role is in ``roles``."""

    def _guard(user: User) -> sqlite3.Row:
        ensure_role(user, *roles)
        return user

    return Depends(_guard)


def issue_session(conn: sqlite3.Connection, user_id: int) -> tuple[str, int]:
    token = new_token()
    expires = (datetime.now(timezone.utc) + timedelta(seconds=TOKEN_TTL_SECONDS)).isoformat(timespec="seconds")
    conn.execute("INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)", (token, user_id, expires))
    return token, TOKEN_TTL_SECONDS


def row_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {key: row[key] for key in row.keys()}


def user_summary(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    department_code = None
    if row["department_id"] is not None:
        dept = conn.execute("SELECT code FROM departments WHERE id = ?", (row["department_id"],)).fetchone()
        department_code = dept["code"] if dept else None
    return {
        "id": row["id"],
        "username": row["username"],
        "full_name": row["full_name"],
        "role": row["role"],
        "department_code": department_code,
        "vendor_id": row["vendor_id"],
    }


def audit(
    conn: sqlite3.Connection,
    actor: sqlite3.Row | None,
    action: str,
    entity: str,
    entity_id: int | None,
    detail: str = "",
) -> None:
    conn.execute(
        "INSERT INTO audit_events (ts, actor_id, action, entity, entity_id, detail) VALUES (?, ?, ?, ?, ?, ?)",
        (db.now_iso(), actor["id"] if actor is not None else None, action, entity, entity_id, detail),
    )


def notify(conn: sqlite3.Connection, user_id: int, title: str, body: str) -> None:
    conn.execute(
        "INSERT INTO notifications (user_id, title, body, is_read, created_at) VALUES (?, ?, ?, 0, ?)",
        (user_id, title, body, db.now_iso()),
    )


def notify_role(conn: sqlite3.Connection, role: str, title: str, body: str) -> None:
    for row in conn.execute("SELECT id FROM users WHERE role = ? AND is_active = 1", (role,)).fetchall():
        notify(conn, row["id"], title, body)


def notify_vendor_users(conn: sqlite3.Connection, vendor_id: int, title: str, body: str) -> None:
    rows = conn.execute(
        "SELECT id FROM users WHERE role = 'vendor' AND vendor_id = ? AND is_active = 1",
        (vendor_id,),
    ).fetchall()
    for row in rows:
        notify(conn, row["id"], title, body)


def mask_national_id(value: str | None) -> str | None:
    if not value:
        return value
    return "*" * max(len(value) - 3, 0) + value[-3:]


def mask_tax_id(value: str | None) -> str | None:
    if not value:
        return value
    return "*" * max(len(value) - 3, 0) + value[-3:]


def mask_iban(value: str | None) -> str | None:
    if not value:
        return value
    return value[:2] + "*" * max(len(value) - 6, 0) + value[-4:]


@dataclass(frozen=True)
class Page:
    limit: int
    offset: int


def get_page(
    limit: int = Query(PAGE_DEFAULT, ge=1, le=PAGE_MAX),
    offset: int = Query(0, ge=0),
) -> Page:
    return Page(limit=limit, offset=offset)


PageDep = Annotated[Page, Depends(get_page)]


def envelope(items: list[Any], total: int, page: Page) -> dict[str, Any]:
    return {"items": items, "total": total, "limit": page.limit, "offset": page.offset}


def active_delegation(conn: sqlite3.Connection, user_id: int, department_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM delegations WHERE delegate_id = ? AND department_id = ? AND is_active = 1 AND valid_until > ?",
        (user_id, department_id, db.now_iso()),
    ).fetchone()


def can_view_requisition(conn: sqlite3.Connection, user: sqlite3.Row, req: sqlite3.Row) -> bool:
    """Visibility of a requisition for a user (BR-ROL, BR-REQ-06, BR-DLG-01)."""
    role = user["role"]
    if role == Role.REQUESTER:
        if req["requester_id"] == user["id"]:
            return True
        return active_delegation(conn, user["id"], req["department_id"]) is not None
    if role == Role.DEPT_MANAGER:
        return req["department_id"] == user["department_id"]
    if role in BUSINESS_VIEW_ROLES:
        return True
    return False


def is_procurement_viewer(user: sqlite3.Row) -> bool:
    return user["role"] in PROCUREMENT_VIEW_ROLES
