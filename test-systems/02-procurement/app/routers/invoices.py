from __future__ import annotations

import sqlite3
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from ..db import next_number, now_iso
from ..deps import Conn, PageDep, allow, audit, envelope, err, row_dict
from ..rules import INVOICE_TOLERANCE_PCT, Role

router = APIRouter(tags=["invoices"])

INVOICE_VIEW_ROLES = (Role.ACCOUNTS_PAYABLE, Role.FINANCE_MANAGER, Role.PROCUREMENT_MANAGER, Role.AUDITOR)
INVOICE_DECISION_ROLES = (Role.ACCOUNTS_PAYABLE, Role.FINANCE_MANAGER)

INVOICE_SELECT = (
    "SELECT i.*, v.name AS vendor_name, po.number AS po_number FROM invoices i "
    "JOIN vendors v ON v.id = i.vendor_id JOIN purchase_orders po ON po.id = i.po_id"
)


class RegisterInvoiceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor_invoice_no: str = Field(min_length=1, max_length=100)
    vendor_id: int = Field(ge=1)
    po_id: int = Field(ge=1)
    amount: int = Field(gt=0)
    invoice_date: date


class ReasonBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=2000)


def _load_invoice(conn: sqlite3.Connection, invoice_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    if row is None:
        raise err(404, "فاکتور یافت نشد", "NOT_FOUND")
    return row


def _invoice_out(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "number": row["number"],
        "vendor_invoice_no": row["vendor_invoice_no"],
        "vendor_id": row["vendor_id"],
        "vendor_name": row["vendor_name"],
        "po_id": row["po_id"],
        "po_number": row["po_number"],
        "amount": row["amount"],
        "invoice_date": row["invoice_date"],
        "status": row["status"],
        "source": row["source"],
        "match_expected": row["match_expected"],
        "match_difference_pct": row["match_difference_pct"],
        "paid_amount": row["paid_amount"],
        "registered_by": row["registered_by"],
        "approved_by": row["approved_by"],
        "reject_reason": row["reject_reason"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _invoice_detail(conn: sqlite3.Connection, invoice_id: int) -> dict[str, Any]:
    row = conn.execute(INVOICE_SELECT + " WHERE i.id = ?", (invoice_id,)).fetchone()
    data = _invoice_out(row)
    payments = conn.execute(
        "SELECT id, number, amount, status, requested_by, approved_by, executed_by, executed_at, created_at "
        "FROM payments WHERE invoice_id = ? ORDER BY id",
        (invoice_id,),
    ).fetchall()
    data["payments"] = [row_dict(p) for p in payments]
    data["payments_executed_total"] = sum(p["amount"] for p in payments if p["status"] == "executed")
    data["outstanding"] = row["amount"] - row["paid_amount"]
    return data


def _match_breakdown(conn: sqlite3.Connection, po_id: int) -> tuple[int, list[dict[str, Any]]]:
    rows = conn.execute(
        "SELECT id, description, quantity, received_qty, unit_price FROM po_lines WHERE po_id = ? ORDER BY id",
        (po_id,),
    ).fetchall()
    lines = [
        {
            "po_line_id": r["id"],
            "description": r["description"],
            "quantity": r["quantity"],
            "received_qty": r["received_qty"],
            "unit_price": r["unit_price"],
            "value": r["received_qty"] * r["unit_price"],
        }
        for r in rows
    ]
    return sum(line["value"] for line in lines), lines


def _difference_pct(amount: int, expected: int) -> float:
    if expected <= 0:
        return 100.0
    return abs(amount - expected) / expected * 100


@router.get(
    "/api/v1/invoices",
    operation_id="list_invoices",
    summary="فهرست فاکتورها",
    description="فاکتورهای ثبت‌شده را با امکان فیلتر وضعیت و تأمین‌کننده و به‌صورت صفحه‌بندی‌شده برمی‌گرداند.",
)
def list_invoices(
    actor: Annotated[sqlite3.Row, allow(*INVOICE_VIEW_ROLES)],
    conn: Conn,
    page: PageDep,
    status: str | None = None,
    vendor_id: int | None = None,
) -> dict[str, Any]:
    where: list[str] = []
    params: list[Any] = []
    if status is not None:
        where.append("i.status = ?")
        params.append(status)
    if vendor_id is not None:
        where.append("i.vendor_id = ?")
        params.append(vendor_id)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute("SELECT COUNT(*) FROM invoices i" + clause, params).fetchone()[0]
    rows = conn.execute(
        INVOICE_SELECT + clause + " ORDER BY i.id LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    ).fetchall()
    return envelope([_invoice_out(r) for r in rows], total, page)


@router.post(
    "/api/v1/invoices",
    operation_id="register_invoice",
    summary="ثبت فاکتور",
    description="فاکتور تأمین‌کننده را برای سفارش صادرشده ثبت می‌کند. جمع فاکتورهای ردنشده‌ی سفارش نباید از مبلغ سفارش بیشتر شود.",
    status_code=201,
)
def register_invoice(
    body: RegisterInvoiceBody,
    actor: Annotated[sqlite3.Row, allow(Role.ACCOUNTS_PAYABLE)],
    conn: Conn,
) -> dict[str, Any]:
    po = conn.execute("SELECT * FROM purchase_orders WHERE id = ?", (body.po_id,)).fetchone()
    if po is None:
        raise err(404, "سفارش خرید یافت نشد", "NOT_FOUND")
    if po["vendor_id"] != body.vendor_id:
        raise err(422, "تأمین‌کننده‌ی فاکتور با تأمین‌کننده‌ی سفارش یکسان نیست", "VALIDATION_ERROR")
    if po["status"] not in ("issued", "partially_received", "received"):
        raise err(409, "وضعیت سفارش اجازه‌ی ثبت فاکتور را نمی‌دهد", "INVALID_STATE")
    invoiced = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM invoices WHERE po_id = ? AND status != 'rejected'",
        (po["id"],),
    ).fetchone()[0]
    if body.amount > po["total_amount"] - invoiced:
        raise err(422, "مبلغ فاکتور از مانده‌ی قابل فاکتور سفارش بیشتر است", "OVER_INVOICE")
    duplicate = conn.execute(
        "SELECT 1 FROM invoices WHERE vendor_id = ? AND vendor_invoice_no = ?",
        (body.vendor_id, body.vendor_invoice_no),
    ).fetchone()
    if duplicate is not None:
        raise err(409, "این شماره فاکتور برای تأمین‌کننده قبلاً ثبت شده است", "DUPLICATE")
    ts = now_iso()
    number = next_number(conn, "INV")
    cur = conn.execute(
        "INSERT INTO invoices (number, vendor_invoice_no, vendor_id, po_id, amount, invoice_date, status, source, "
        "paid_amount, registered_by, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, 'registered', 'internal', 0, ?, ?, ?)",
        (
            number,
            body.vendor_invoice_no,
            body.vendor_id,
            po["id"],
            body.amount,
            body.invoice_date.isoformat(),
            actor["id"],
            ts,
            ts,
        ),
    )
    invoice_id = cur.lastrowid
    audit(conn, actor, "invoice.register", "invoice", invoice_id, f"فاکتور {number} برای سفارش {po['number']}")
    result = _invoice_detail(conn, invoice_id)
    conn.commit()
    return result


@router.get(
    "/api/v1/invoices/{invoice_id}",
    operation_id="get_invoice",
    summary="جزئیات فاکتور",
    description="جزئیات فاکتور را همراه با پرداخت‌ها و جمع مبالغ پرداخت‌شده برمی‌گرداند.",
)
def get_invoice(
    invoice_id: int,
    actor: Annotated[sqlite3.Row, allow(*INVOICE_VIEW_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    _load_invoice(conn, invoice_id)
    return _invoice_detail(conn, invoice_id)


@router.post(
    "/api/v1/invoices/{invoice_id}/match",
    operation_id="match_invoice",
    summary="تطبیق سه‌طرفه‌ی فاکتور",
    description="مبلغ فاکتور را با ارزش کالای دریافت‌شده‌ی سفارش مقایسه می‌کند. اختلاف در محدوده‌ی مجاز به وضعیت تطبیق‌شده و در غیر این صورت به عدم تطبیق می‌انجامد.",
)
def match_invoice(
    invoice_id: int,
    actor: Annotated[sqlite3.Row, allow(Role.ACCOUNTS_PAYABLE)],
    conn: Conn,
) -> dict[str, Any]:
    invoice = _load_invoice(conn, invoice_id)
    if invoice["status"] not in ("registered", "match_failed"):
        raise err(409, "فقط فاکتور ثبت‌شده یا تطبیق‌نشده قابل تطبیق است", "INVALID_STATE")
    expected, _ = _match_breakdown(conn, invoice["po_id"])
    difference = _difference_pct(invoice["amount"], expected)
    if expected > 0 and difference <= INVOICE_TOLERANCE_PCT:
        status = "matched"
    else:
        status = "match_failed"
    conn.execute(
        "UPDATE invoices SET status = ?, match_expected = ?, match_difference_pct = ?, updated_at = ? WHERE id = ?",
        (status, expected, difference, now_iso(), invoice_id),
    )
    audit(conn, actor, "invoice.match", "invoice", invoice_id, f"نتیجه {status}؛ اختلاف {difference}٪")
    conn.commit()
    return {
        "id": invoice_id,
        "status": status,
        "expected": expected,
        "amount": invoice["amount"],
        "difference_pct": difference,
        "tolerance_pct": INVOICE_TOLERANCE_PCT,
    }


@router.post(
    "/api/v1/invoices/{invoice_id}/approve",
    operation_id="approve_invoice",
    summary="تأیید فاکتور",
    description="فاکتور تطبیق‌شده را تأیید می‌کند. ثبت‌کننده‌ی فاکتور نمی‌تواند آن را تأیید کند.",
)
def approve_invoice(
    invoice_id: int,
    actor: Annotated[sqlite3.Row, allow(*INVOICE_DECISION_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    invoice = _load_invoice(conn, invoice_id)
    if invoice["status"] != "matched":
        raise err(409, "فقط فاکتور تطبیق‌شده قابل تأیید است", "INVALID_STATE")
    if invoice["registered_by"] == actor["id"]:
        raise err(403, "ثبت‌کننده‌ی فاکتور نمی‌تواند آن را تأیید کند", "SEGREGATION_OF_DUTIES")
    conn.execute(
        "UPDATE invoices SET status = 'approved', approved_by = ?, updated_at = ? WHERE id = ?",
        (actor["id"], now_iso(), invoice_id),
    )
    audit(conn, actor, "invoice.approve", "invoice", invoice_id, "تأیید فاکتور")
    conn.commit()
    return {"id": invoice_id, "status": "approved", "approved_by": actor["id"]}


@router.post(
    "/api/v1/invoices/{invoice_id}/reject",
    operation_id="reject_invoice",
    summary="رد فاکتور",
    description="فاکتور ثبت‌شده، تطبیق‌شده یا تطبیق‌نشده را با ذکر دلیل رد می‌کند. فاکتور ردشده قابل تأیید یا پرداخت نیست.",
)
def reject_invoice(
    invoice_id: int,
    body: ReasonBody,
    actor: Annotated[sqlite3.Row, allow(*INVOICE_DECISION_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    invoice = _load_invoice(conn, invoice_id)
    if invoice["status"] not in ("registered", "matched", "match_failed"):
        raise err(409, "وضعیت فاکتور اجازه‌ی رد را نمی‌دهد", "INVALID_STATE")
    conn.execute(
        "UPDATE invoices SET status = 'rejected', reject_reason = ?, updated_at = ? WHERE id = ?",
        (body.reason, now_iso(), invoice_id),
    )
    audit(conn, actor, "invoice.reject", "invoice", invoice_id, body.reason)
    conn.commit()
    return {"id": invoice_id, "status": "rejected", "reject_reason": body.reason}


@router.get(
    "/api/v1/invoices/{invoice_id}/match-report",
    operation_id="invoice_match_report",
    summary="گزارش تطبیق فاکتور",
    description="مقدار مورد انتظار، مبلغ فاکتور، اختلاف درصدی و ریز ارزش دریافت‌شده‌ی هر ردیف سفارش را برمی‌گرداند.",
)
def invoice_match_report(
    invoice_id: int,
    actor: Annotated[sqlite3.Row, allow(Role.ACCOUNTS_PAYABLE, Role.FINANCE_MANAGER, Role.AUDITOR)],
    conn: Conn,
) -> dict[str, Any]:
    invoice = _load_invoice(conn, invoice_id)
    expected, lines = _match_breakdown(conn, invoice["po_id"])
    return {
        "id": invoice_id,
        "number": invoice["number"],
        "po_id": invoice["po_id"],
        "expected": expected,
        "amount": invoice["amount"],
        "difference": _difference_pct(invoice["amount"], expected),
        "tolerance_pct": INVOICE_TOLERANCE_PCT,
        "status": invoice["status"],
        "lines": lines,
    }
