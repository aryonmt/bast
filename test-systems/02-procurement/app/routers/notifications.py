from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter

from ..deps import Conn, PageDep, User, audit, envelope, err

router = APIRouter(tags=["notifications"])


def _notification_item(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "body": row["body"],
        "is_read": bool(row["is_read"]),
        "created_at": row["created_at"],
    }


@router.get(
    "/api/v1/notifications",
    operation_id="list_notifications",
    summary="اعلان‌های من",
    description="اعلان‌های کاربر جاری؛ خوانده‌نشده‌ها اول و سپس جدیدترین‌ها.",
)
def list_notifications(user: User, conn: Conn, page: PageDep) -> dict[str, Any]:
    total = conn.execute("SELECT COUNT(*) FROM notifications WHERE user_id = ?", (user["id"],)).fetchone()[0]
    rows = conn.execute(
        "SELECT * FROM notifications WHERE user_id = ? ORDER BY is_read ASC, created_at DESC, id DESC "
        "LIMIT ? OFFSET ?",
        (user["id"], page.limit, page.offset),
    ).fetchall()
    return envelope([_notification_item(r) for r in rows], total, page)


@router.post(
    "/api/v1/notifications/read-all",
    operation_id="mark_all_notifications_read",
    summary="خواندن همه‌ی اعلان‌ها",
    description="همه‌ی اعلان‌های خوانده‌نشده‌ی کاربر جاری را خوانده‌شده علامت می‌زند و تعداد آن‌ها را برمی‌گرداند.",
)
def mark_all_notifications_read(user: User, conn: Conn) -> dict[str, int]:
    cur = conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0", (user["id"],))
    updated = cur.rowcount
    audit(conn, user, "notification.read_all", "notification", None, str(updated))
    conn.commit()
    return {"updated": updated}


@router.post(
    "/api/v1/notifications/{notification_id}/read",
    operation_id="mark_notification_read",
    summary="خواندن اعلان",
    description="یک اعلان کاربر جاری را خوانده‌شده علامت می‌زند. اعلان دیگران یافت‌نشده تلقی می‌شود.",
)
def mark_notification_read(notification_id: int, user: User, conn: Conn) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM notifications WHERE id = ? AND user_id = ?", (notification_id, user["id"])
    ).fetchone()
    if row is None:
        raise err(404, "اعلان یافت نشد", "NOT_FOUND")
    conn.execute("UPDATE notifications SET is_read = 1 WHERE id = ?", (notification_id,))
    audit(conn, user, "notification.read", "notification", notification_id, "")
    updated = conn.execute("SELECT * FROM notifications WHERE id = ?", (notification_id,)).fetchone()
    conn.commit()
    return _notification_item(updated)
