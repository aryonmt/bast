from __future__ import annotations

import sqlite3
from typing import Annotated, Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from ..db import next_number, now_iso
from ..deps import Conn, PageDep, allow, audit, envelope, err, row_dict
from ..rules import Role

router = APIRouter(tags=["goods-receipts"])

GR_VIEW_ROLES = (Role.WAREHOUSE, Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER, Role.AUDITOR)


class ReceiptLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    po_line_id: int = Field(ge=1)
    quantity: int = Field(gt=0)
    condition: Literal["ok", "damaged"]


class CreateReceiptBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    po_id: int = Field(ge=1)
    note: str | None = Field(default=None, max_length=2000)
    lines: list[ReceiptLineIn] = Field(min_length=1, max_length=200)


class QcBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    result: Literal["passed", "failed"]
    note: str | None = Field(default=None, max_length=2000)


class ReturnLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gr_line_id: int = Field(ge=1)
    quantity: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=1000)


class ReturnBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lines: list[ReturnLineIn] = Field(min_length=1, max_length=200)


def _load_gr(conn: sqlite3.Connection, gr_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM goods_receipts WHERE id = ?", (gr_id,)).fetchone()
    if row is None:
        raise err(404, "رسید کالا یافت نشد", "NOT_FOUND")
    return row


def _gr_detail(conn: sqlite3.Connection, gr_id: int) -> dict[str, Any]:
    gr = conn.execute(
        "SELECT g.*, po.number AS po_number, u.username AS received_by_username "
        "FROM goods_receipts g JOIN purchase_orders po ON po.id = g.po_id "
        "JOIN users u ON u.id = g.received_by WHERE g.id = ?",
        (gr_id,),
    ).fetchone()
    lines = conn.execute(
        "SELECT l.id, l.po_line_id, pl.item_id, pl.description, pl.unit, l.quantity, l.condition, l.returned_qty "
        "FROM goods_receipt_lines l JOIN po_lines pl ON pl.id = l.po_line_id WHERE l.gr_id = ? ORDER BY l.id",
        (gr_id,),
    ).fetchall()
    data = row_dict(gr)
    data["lines"] = [row_dict(r) for r in lines]
    return data


def _adjust_inventory(conn: sqlite3.Connection, item_id: int, delta: int, ts: str) -> None:
    conn.execute(
        "INSERT INTO inventory (item_id, on_hand, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(item_id) DO UPDATE SET on_hand = on_hand + excluded.on_hand, updated_at = excluded.updated_at",
        (item_id, delta, ts),
    )


@router.get(
    "/api/v1/goods-receipts",
    operation_id="list_goods_receipts",
    summary="فهرست رسیدهای کالا",
    description="رسیدهای کالای ثبت‌شده را به‌صورت صفحه‌بندی‌شده برمی‌گرداند. امکان فیلتر بر اساس سفارش وجود دارد.",
)
def list_goods_receipts(
    actor: Annotated[sqlite3.Row, allow(*GR_VIEW_ROLES)],
    conn: Conn,
    page: PageDep,
    po_id: int | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    where: list[str] = []
    params: list[Any] = []
    if po_id is not None:
        where.append("g.po_id = ?")
        params.append(po_id)
    if status is not None:
        where.append("g.status = ?")
        params.append(status)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute("SELECT COUNT(*) FROM goods_receipts g" + clause, params).fetchone()[0]
    rows = conn.execute(
        "SELECT g.id, g.number, g.po_id, po.number AS po_number, g.status, g.note, g.received_by, "
        "u.username AS received_by_username, g.created_at FROM goods_receipts g "
        "JOIN purchase_orders po ON po.id = g.po_id JOIN users u ON u.id = g.received_by"
        + clause
        + " ORDER BY g.id LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    ).fetchall()
    return envelope([row_dict(r) for r in rows], total, page)


@router.post(
    "/api/v1/goods-receipts",
    operation_id="create_goods_receipt",
    summary="ثبت رسید کالا",
    description="دریافت کالای سفارش را ثبت می‌کند و موجودی انبار و مقدار دریافت‌شده‌ی ردیف‌ها را برای اقلام سالم افزایش می‌دهد. وضعیت سفارش به دریافت جزئی یا کامل تغییر می‌کند.",
    status_code=201,
)
def create_goods_receipt(
    body: CreateReceiptBody,
    actor: Annotated[sqlite3.Row, allow(Role.WAREHOUSE)],
    conn: Conn,
) -> dict[str, Any]:
    po = conn.execute("SELECT * FROM purchase_orders WHERE id = ?", (body.po_id,)).fetchone()
    if po is None:
        raise err(404, "سفارش خرید یافت نشد", "NOT_FOUND")
    if po["status"] not in ("issued", "partially_received"):
        raise err(409, "رسید فقط برای سفارش صادرشده یا جزئی‌دریافت‌شده ثبت می‌شود", "INVALID_STATE")
    po_lines = {
        r["id"]: r for r in conn.execute("SELECT * FROM po_lines WHERE po_id = ?", (po["id"],)).fetchall()
    }
    pending: dict[int, int] = {}
    for line in body.lines:
        po_line = po_lines.get(line.po_line_id)
        if po_line is None:
            raise err(422, "ردیف به این سفارش تعلق ندارد", "VALIDATION_ERROR")
        if line.condition == "ok":
            open_qty = po_line["quantity"] - po_line["received_qty"] - pending.get(line.po_line_id, 0)
            if line.quantity > open_qty:
                raise err(422, "مقدار دریافت از مانده‌ی باز سفارش بیشتر است", "OVER_RECEIPT")
            pending[line.po_line_id] = pending.get(line.po_line_id, 0) + line.quantity

    ts = now_iso()
    number = next_number(conn, "GR")
    cur = conn.execute(
        "INSERT INTO goods_receipts (number, po_id, received_by, status, note, created_at) "
        "VALUES (?, ?, ?, 'received', ?, ?)",
        (number, po["id"], actor["id"], body.note, ts),
    )
    gr_id = cur.lastrowid
    for line in body.lines:
        conn.execute(
            "INSERT INTO goods_receipt_lines (gr_id, po_line_id, quantity, condition, returned_qty) "
            "VALUES (?, ?, ?, ?, 0)",
            (gr_id, line.po_line_id, line.quantity, line.condition),
        )
        if line.condition != "ok":
            continue
        conn.execute(
            "UPDATE po_lines SET received_qty = received_qty + ? WHERE id = ?",
            (line.quantity, line.po_line_id),
        )
        item_id = po_lines[line.po_line_id]["item_id"]
        if item_id is not None:
            _adjust_inventory(conn, item_id, line.quantity, ts)
            conn.execute(
                "INSERT INTO inventory_movements (item_id, qty_delta, movement_type, ref_type, ref_id, actor_id, "
                "created_at) VALUES (?, ?, 'receipt', 'goods_receipt', ?, ?, ?)",
                (item_id, line.quantity, gr_id, actor["id"], ts),
            )
    incomplete = conn.execute(
        "SELECT COUNT(*) FROM po_lines WHERE po_id = ? AND received_qty < quantity", (po["id"],)
    ).fetchone()[0]
    po_status = "partially_received" if incomplete else "received"
    conn.execute(
        "UPDATE purchase_orders SET status = ?, updated_at = ? WHERE id = ?",
        (po_status, ts, po["id"]),
    )
    if po_status == "received":
        conn.execute(
            "UPDATE requisitions SET status = 'received', updated_at = ? WHERE id = ?",
            (ts, po["requisition_id"]),
        )
        audit(conn, actor, "requisition.receive", "requisition", po["requisition_id"], f"دریافت کامل {po['number']}")
    audit(conn, actor, "gr.create", "goods_receipt", gr_id, f"رسید {number} برای سفارش {po['number']}")
    if po_status != po["status"]:
        audit(conn, actor, "po.receive", "purchase_order", po["id"], f"وضعیت {po_status}")
    result = _gr_detail(conn, gr_id)
    result["po_status"] = po_status
    conn.commit()
    return result


@router.get(
    "/api/v1/inventory",
    operation_id="list_inventory",
    summary="موجودی انبار",
    description="موجودی فعلی هر کالا در انبار را به‌صورت صفحه‌بندی‌شده برمی‌گرداند.",
    tags=["inventory"],
)
def list_inventory(
    actor: Annotated[sqlite3.Row, allow(*GR_VIEW_ROLES)],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    total = conn.execute("SELECT COUNT(*) FROM inventory").fetchone()[0]
    rows = conn.execute(
        "SELECT inv.item_id, i.code AS item_code, i.title AS item_title, i.unit, inv.on_hand, inv.updated_at "
        "FROM inventory inv JOIN items i ON i.id = inv.item_id ORDER BY inv.item_id LIMIT ? OFFSET ?",
        (page.limit, page.offset),
    ).fetchall()
    return envelope([row_dict(r) for r in rows], total, page)


@router.get(
    "/api/v1/inventory/{item_id}/movements",
    operation_id="inventory_movements",
    summary="حرکت‌های انبار یک کالا",
    description="حرکت‌های ورود و بازگشت یک کالا را به ترتیب زمان و به‌صورت صفحه‌بندی‌شده برمی‌گرداند.",
    tags=["inventory"],
)
def inventory_movements(
    item_id: int,
    actor: Annotated[sqlite3.Row, allow(*GR_VIEW_ROLES)],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    if conn.execute("SELECT 1 FROM items WHERE id = ?", (item_id,)).fetchone() is None:
        raise err(404, "کالا یافت نشد", "NOT_FOUND")
    total = conn.execute("SELECT COUNT(*) FROM inventory_movements WHERE item_id = ?", (item_id,)).fetchone()[0]
    rows = conn.execute(
        "SELECT m.id, m.item_id, m.qty_delta, m.movement_type, m.ref_type, m.ref_id, m.actor_id, "
        "u.username AS actor_username, m.created_at FROM inventory_movements m "
        "LEFT JOIN users u ON u.id = m.actor_id WHERE m.item_id = ? ORDER BY m.id LIMIT ? OFFSET ?",
        (item_id, page.limit, page.offset),
    ).fetchall()
    return envelope([row_dict(r) for r in rows], total, page)


@router.get(
    "/api/v1/goods-receipts/{gr_id}",
    operation_id="get_goods_receipt",
    summary="جزئیات رسید کالا",
    description="رسید کالا را همراه با ردیف‌ها، وضعیت هر ردیف و مقدار برگشتی برمی‌گرداند.",
)
def get_goods_receipt(
    gr_id: int,
    actor: Annotated[sqlite3.Row, allow(*GR_VIEW_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    _load_gr(conn, gr_id)
    return _gr_detail(conn, gr_id)


@router.post(
    "/api/v1/goods-receipts/{gr_id}/qc",
    operation_id="qc_goods_receipt",
    summary="کنترل کیفیت رسید",
    description="نتیجه‌ی کنترل کیفیت رسید را ثبت می‌کند. هر رسید فقط یک‌بار کنترل می‌شود.",
)
def qc_goods_receipt(
    gr_id: int,
    body: QcBody,
    actor: Annotated[sqlite3.Row, allow(Role.WAREHOUSE)],
    conn: Conn,
) -> dict[str, Any]:
    gr = _load_gr(conn, gr_id)
    if gr["status"] != "received":
        raise err(409, "کنترل کیفیت این رسید قبلاً انجام شده است", "INVALID_STATE")
    status = "qc_passed" if body.result == "passed" else "qc_failed"
    note = gr["note"]
    if body.note:
        note = f"{note}\n{body.note}" if note else body.note
    conn.execute("UPDATE goods_receipts SET status = ?, note = ? WHERE id = ?", (status, note, gr_id))
    audit(conn, actor, "gr.qc", "goods_receipt", gr_id, f"نتیجه {body.result}")
    conn.commit()
    return {"id": gr_id, "status": status}


@router.post(
    "/api/v1/goods-receipts/{gr_id}/returns",
    operation_id="return_goods",
    summary="بازگشت کالا",
    description="بازگشت بخشی از کالای سالم پذیرفته‌شده را ثبت می‌کند و موجودی و مقدار دریافت‌شده‌ی سفارش را کاهش می‌دهد. وضعیت سفارش بازمحاسبه می‌شود.",
)
def return_goods(
    gr_id: int,
    body: ReturnBody,
    actor: Annotated[sqlite3.Row, allow(Role.WAREHOUSE)],
    conn: Conn,
) -> dict[str, Any]:
    gr = _load_gr(conn, gr_id)
    gr_lines = {
        r["id"]: r
        for r in conn.execute(
            "SELECT l.*, pl.item_id FROM goods_receipt_lines l JOIN po_lines pl ON pl.id = l.po_line_id "
            "WHERE l.gr_id = ?",
            (gr_id,),
        ).fetchall()
    }
    pending: dict[int, int] = {}
    for line in body.lines:
        gr_line = gr_lines.get(line.gr_line_id)
        if gr_line is None:
            raise err(422, "ردیف به این رسید تعلق ندارد", "VALIDATION_ERROR")
        if gr_line["condition"] != "ok":
            raise err(422, "کالای معیوب قابل بازگشت از موجودی نیست", "OVER_RETURN")
        remaining = gr_line["quantity"] - gr_line["returned_qty"] - pending.get(line.gr_line_id, 0)
        if line.quantity > remaining:
            raise err(422, "مقدار بازگشت از مقدار سالم باقی‌مانده بیشتر است", "OVER_RETURN")
        pending[line.gr_line_id] = pending.get(line.gr_line_id, 0) + line.quantity

    ts = now_iso()
    for line in body.lines:
        gr_line = gr_lines[line.gr_line_id]
        conn.execute(
            "UPDATE goods_receipt_lines SET returned_qty = returned_qty + ? WHERE id = ?",
            (line.quantity, line.gr_line_id),
        )
        conn.execute(
            "UPDATE po_lines SET received_qty = received_qty - ? WHERE id = ?",
            (line.quantity, gr_line["po_line_id"]),
        )
        if gr_line["item_id"] is not None:
            _adjust_inventory(conn, gr_line["item_id"], -line.quantity, ts)
            conn.execute(
                "INSERT INTO inventory_movements (item_id, qty_delta, movement_type, ref_type, ref_id, actor_id, "
                "created_at) VALUES (?, ?, 'return', 'goods_receipt', ?, ?, ?)",
                (gr_line["item_id"], -line.quantity, gr_id, actor["id"], ts),
            )
    po = conn.execute("SELECT * FROM purchase_orders WHERE id = ?", (gr["po_id"],)).fetchone()
    po_status = po["status"]
    if po_status == "received":
        incomplete = conn.execute(
            "SELECT COUNT(*) FROM po_lines WHERE po_id = ? AND received_qty < quantity", (po["id"],)
        ).fetchone()[0]
        if incomplete:
            po_status = "partially_received"
            conn.execute(
                "UPDATE purchase_orders SET status = 'partially_received', updated_at = ? WHERE id = ?",
                (ts, po["id"]),
            )
            conn.execute(
                "UPDATE requisitions SET status = 'ordered', updated_at = ? WHERE id = ?",
                (ts, po["requisition_id"]),
            )
            audit(conn, actor, "po.reopen", "purchase_order", po["id"], "بازگشت کالا")
            audit(conn, actor, "requisition.reopen", "requisition", po["requisition_id"], "بازگشت کالا")
    detail = "؛ ".join(f"ردیف {line.gr_line_id}: {line.quantity} ({line.reason})" for line in body.lines)
    audit(conn, actor, "gr.return", "goods_receipt", gr_id, detail)
    result = _gr_detail(conn, gr_id)
    result["po_status"] = po_status
    conn.commit()
    return result
