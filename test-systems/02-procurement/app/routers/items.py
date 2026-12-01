from __future__ import annotations

import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from ..db import now_iso
from ..deps import Conn, PageDep, allow, audit, envelope, err
from ..rules import ALL_ROLES, Role

router = APIRouter(tags=["items"])

ITEM_READ_ROLES = tuple(r for r in ALL_ROLES if r != Role.SYSTEM_ADMIN)
PRICE_VIEW_ROLES = (Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER, Role.FINANCE_MANAGER, Role.AUDITOR)
UPDATABLE_ITEM_COLUMNS = ("title", "unit", "category", "standard_price")


class ItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=2, max_length=200)
    unit: str = Field(min_length=1, max_length=30)
    category: str = Field(min_length=1, max_length=100)
    standard_price: int = Field(ge=0)


class ItemUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=2, max_length=200)
    unit: str | None = Field(default=None, min_length=1, max_length=30)
    category: str | None = Field(default=None, min_length=1, max_length=100)
    standard_price: int | None = Field(default=None, ge=0)


def _item_or_404(conn: sqlite3.Connection, item_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if row is None:
        raise err(404, "کالا یافت نشد", "NOT_FOUND")
    return row


def _item_dict(row: sqlite3.Row, role: str) -> dict[str, Any]:
    item = {
        "id": row["id"],
        "code": row["code"],
        "title": row["title"],
        "unit": row["unit"],
        "category": row["category"],
        "is_active": bool(row["is_active"]),
    }
    if role in PRICE_VIEW_ROLES:
        item["standard_price"] = row["standard_price"]
    return item


@router.get(
    "/api/v1/items",
    operation_id="list_items",
    summary="فهرست کالاها",
    description="فهرست صفحه‌بندی‌شده‌ی کالاها و خدمات. قیمت استاندارد فقط برای نقش‌های خرید، مدیر مالی و حسابرس نمایش داده می‌شود.",
)
def list_items(
    actor: Annotated[sqlite3.Row, allow(*ITEM_READ_ROLES)],
    conn: Conn,
    page: PageDep,
    category: Annotated[str | None, Query(max_length=100)] = None,
) -> dict[str, Any]:
    where = ""
    params: list[Any] = []
    if category is not None:
        where = " WHERE category = ?"
        params.append(category)
    total = conn.execute("SELECT COUNT(*) FROM items" + where, params).fetchone()[0]
    rows = conn.execute(
        "SELECT * FROM items" + where + " ORDER BY id LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    ).fetchall()
    return envelope([_item_dict(r, actor["role"]) for r in rows], total, page)


@router.post(
    "/api/v1/items",
    status_code=201,
    operation_id="create_item",
    summary="ثبت کالا",
    description="کارشناس یا مدیر خرید کالا یا خدمت جدید را با واحد، دسته و قیمت استاندارد ثبت می‌کند. کد کالا خودکار ساخته می‌شود.",
)
def create_item(
    body: ItemCreate,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    exists = conn.execute(
        "SELECT 1 FROM items WHERE title = ? AND unit = ?", (body.title, body.unit)
    ).fetchone()
    if exists:
        raise err(409, "کالا با این عنوان و واحد قبلاً ثبت شده است", "DUPLICATE")
    next_id = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM items").fetchone()[0]
    code = f"ITM-{next_id:04d}"
    cur = conn.execute(
        "INSERT INTO items (code, title, unit, category, standard_price, is_active, created_at) "
        "VALUES (?, ?, ?, ?, ?, 1, ?)",
        (code, body.title, body.unit, body.category, body.standard_price, now_iso()),
    )
    item_id = cur.lastrowid
    audit(conn, actor, "item.create", "item", item_id, code)
    result = _item_dict(_item_or_404(conn, item_id), actor["role"])
    conn.commit()
    return result


@router.get(
    "/api/v1/items/{item_id}",
    operation_id="get_item",
    summary="جزئیات کالا",
    description="جزئیات یک کالا با همان قواعد نمایش فهرست کالاها.",
)
def get_item(
    item_id: int,
    actor: Annotated[sqlite3.Row, allow(*ITEM_READ_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    return _item_dict(_item_or_404(conn, item_id), actor["role"])


@router.patch(
    "/api/v1/items/{item_id}",
    operation_id="update_item",
    summary="ویرایش کالا",
    description="کارشناس یا مدیر خرید عنوان، واحد، دسته یا قیمت استاندارد کالا را ویرایش می‌کند.",
)
def update_item(
    item_id: int,
    body: ItemUpdate,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    _item_or_404(conn, item_id)
    data = body.model_dump(exclude_none=True)
    columns = [c for c in UPDATABLE_ITEM_COLUMNS if c in data]
    if not columns:
        raise err(422, "هیچ فیلدی برای تغییر ارسال نشده است", "VALIDATION_ERROR")
    assignments = ", ".join(f"{c} = ?" for c in columns)
    conn.execute(
        "UPDATE items SET " + assignments + " WHERE id = ?",
        [*(data[c] for c in columns), item_id],
    )
    audit(conn, actor, "item.update", "item", item_id, ",".join(columns))
    result = _item_dict(_item_or_404(conn, item_id), actor["role"])
    conn.commit()
    return result


@router.post(
    "/api/v1/items/{item_id}/deactivate",
    operation_id="deactivate_item",
    summary="غیرفعال‌سازی کالا",
    description="مدیر خرید کالا را غیرفعال می‌کند تا در درخواست‌های جدید استفاده نشود.",
)
def deactivate_item(
    item_id: int,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    row = _item_or_404(conn, item_id)
    if not row["is_active"]:
        raise err(409, "کالا قبلاً غیرفعال شده است", "INVALID_STATE")
    conn.execute("UPDATE items SET is_active = 0 WHERE id = ?", (item_id,))
    audit(conn, actor, "item.deactivate", "item", item_id, row["code"])
    conn.commit()
    return _item_dict(_item_or_404(conn, item_id), actor["role"])
