from __future__ import annotations

import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter, Query

from ..deps import Conn, PageDep, allow, envelope, err
from ..rules import Role

router = APIRouter(tags=["audit"])

EVENT_SELECT = (
    "SELECT e.id, e.ts, e.actor_id, u.username AS actor_username, e.action, e.entity, e.entity_id, e.detail "
    "FROM audit_events e LEFT JOIN users u ON u.id = e.actor_id"
)


def _event_item(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "ts": row["ts"],
        "actor_id": row["actor_id"],
        "actor_username": row["actor_username"],
        "action": row["action"],
        "entity": row["entity"],
        "entity_id": row["entity_id"],
        "detail": row["detail"],
    }


@router.get(
    "/api/v1/audit/events",
    operation_id="list_audit_events",
    summary="فهرست رویدادها",
    description="رویدادهای دفتر ممیزی، جدیدترین اول، با فیلتر موجودیت، شناسه‌ی موجودیت و نام کاربری انجام‌دهنده.",
)
def list_audit_events(
    actor: Annotated[sqlite3.Row, allow(Role.AUDITOR, Role.SYSTEM_ADMIN)],
    conn: Conn,
    page: PageDep,
    entity: Annotated[str | None, Query(max_length=50)] = None,
    entity_id: Annotated[int | None, Query(ge=1)] = None,
    actor_username: Annotated[str | None, Query(max_length=50)] = None,
) -> dict[str, Any]:
    where = (
        " WHERE (? IS NULL OR e.entity = ?) AND (? IS NULL OR e.entity_id = ?) AND (? IS NULL OR u.username = ?)"
    )
    params = (entity, entity, entity_id, entity_id, actor_username, actor_username)
    total = conn.execute(
        "SELECT COUNT(*) FROM audit_events e LEFT JOIN users u ON u.id = e.actor_id" + where, params
    ).fetchone()[0]
    rows = conn.execute(
        EVENT_SELECT + where + " ORDER BY e.id DESC LIMIT ? OFFSET ?",
        (*params, page.limit, page.offset),
    ).fetchall()
    return envelope([_event_item(r) for r in rows], total, page)


@router.get(
    "/api/v1/audit/events/{event_id}",
    operation_id="get_audit_event",
    summary="جزئیات رویداد",
    description="جزئیات یک رویداد دفتر ممیزی شامل زمان، انجام‌دهنده، عمل و موجودیت.",
)
def get_audit_event(
    event_id: int,
    actor: Annotated[sqlite3.Row, allow(Role.AUDITOR, Role.SYSTEM_ADMIN)],
    conn: Conn,
) -> dict[str, Any]:
    row = conn.execute(EVENT_SELECT + " WHERE e.id = ?", (event_id,)).fetchone()
    if row is None:
        raise err(404, "رویداد یافت نشد", "NOT_FOUND")
    return _event_item(row)
