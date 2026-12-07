from __future__ import annotations

import secrets
import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from ..db import next_number, now_iso
from ..deps import Conn, PageDep, allow, audit, envelope, err, notify, notify_role, notify_vendor_users
from ..rules import PAYMENT_FINANCE_APPROVAL_ABOVE, Role

router = APIRouter(tags=["payments"])

PAYMENT_VIEW_ROLES = (Role.ACCOUNTS_PAYABLE, Role.FINANCE_MANAGER, Role.AUDITOR)
PAYABLE_INVOICE_STATUSES = ("registered", "matched", "approved", "partially_paid")
EXECUTABLE_STATUSES = ("approved", "executed")

PAYMENT_SELECT = (
    "SELECT p.*, i.number AS invoice_number, i.po_id, i.vendor_id, v.name AS vendor_name, "
    "ru.username AS requested_by_username FROM payments p "
    "JOIN invoices i ON i.id = p.invoice_id JOIN vendors v ON v.id = i.vendor_id "
    "JOIN users ru ON ru.id = p.requested_by"
)


class CreatePaymentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: int = Field(gt=0)


class ReasonBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=2000)


def _load_payment(conn: sqlite3.Connection, payment_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM payments WHERE id = ?", (payment_id,)).fetchone()
    if row is None:
        raise err(404, "پرداخت یافت نشد", "NOT_FOUND")
    return row


def _payment_out(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "number": row["number"],
        "invoice_id": row["invoice_id"],
        "invoice_number": row["invoice_number"],
        "po_id": row["po_id"],
        "vendor_id": row["vendor_id"],
        "vendor_name": row["vendor_name"],
        "amount": row["amount"],
        "status": row["status"],
        "requested_by": row["requested_by"],
        "requested_by_username": row["requested_by_username"],
        "approved_by": row["approved_by"],
        "executed_by": row["executed_by"],
        "executed_at": row["executed_at"],
        "bank_reference": row["bank_reference"],
        "reject_reason": row["reject_reason"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _payment_detail(conn: sqlite3.Connection, payment_id: int) -> dict[str, Any]:
    row = conn.execute(PAYMENT_SELECT + " WHERE p.id = ?", (payment_id,)).fetchone()
    return _payment_out(row)


@router.post(
    "/api/v1/invoices/{invoice_id}/payments",
    operation_id="create_payment",
    summary="ایجاد درخواست پرداخت",
    description="برای فاکتور قابل پرداخت، درخواست پرداخت ایجاد می‌کند. پرداخت تا سقف تعیین‌شده مستقیماً تأییدشده است و بالاتر از آن به تأیید مدیر مالی نیاز دارد.",
    status_code=201,
)
def create_payment(
    invoice_id: int,
    body: CreatePaymentBody,
    actor: Annotated[sqlite3.Row, allow(Role.ACCOUNTS_PAYABLE)],
    conn: Conn,
) -> dict[str, Any]:
    invoice = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    if invoice is None:
        raise err(404, "فاکتور یافت نشد", "NOT_FOUND")
    if invoice["status"] not in PAYABLE_INVOICE_STATUSES:
        raise err(409, "وضعیت فاکتور اجازه‌ی پرداخت را نمی‌دهد", "INVALID_STATE")
    pending = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM payments "
        "WHERE invoice_id = ? AND status IN ('requested', 'approved')",
        (invoice_id,),
    ).fetchone()[0]
    outstanding = invoice["amount"] - invoice["paid_amount"] - pending
    if body.amount > outstanding:
        raise err(422, "مبلغ پرداخت از مانده‌ی فاکتور بیشتر است", "OVER_PAYMENT")
    status = "approved" if body.amount <= PAYMENT_FINANCE_APPROVAL_ABOVE else "requested"
    ts = now_iso()
    number = next_number(conn, "PAY")
    cur = conn.execute(
        "INSERT INTO payments (number, invoice_id, amount, status, requested_by, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (number, invoice_id, body.amount, status, actor["id"], ts, ts),
    )
    payment_id = cur.lastrowid
    if status == "requested":
        notify_role(conn, Role.FINANCE_MANAGER, "درخواست تأیید پرداخت", f"پرداخت {number} در انتظار تأیید است.")
    audit(conn, actor, "payment.create", "payment", payment_id, f"پرداخت {number} برای فاکتور {invoice['number']}؛ وضعیت {status}")
    result = _payment_detail(conn, payment_id)
    conn.commit()
    return result


@router.get(
    "/api/v1/payments",
    operation_id="list_payments",
    summary="فهرست پرداخت‌ها",
    description="پرداخت‌ها را با امکان فیلتر وضعیت و فاکتور و به‌صورت صفحه‌بندی‌شده برمی‌گرداند.",
)
def list_payments(
    actor: Annotated[sqlite3.Row, allow(*PAYMENT_VIEW_ROLES)],
    conn: Conn,
    page: PageDep,
    status: str | None = None,
    invoice_id: int | None = None,
) -> dict[str, Any]:
    where: list[str] = []
    params: list[Any] = []
    if status is not None:
        where.append("p.status = ?")
        params.append(status)
    if invoice_id is not None:
        where.append("p.invoice_id = ?")
        params.append(invoice_id)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute("SELECT COUNT(*) FROM payments p" + clause, params).fetchone()[0]
    rows = conn.execute(
        PAYMENT_SELECT + clause + " ORDER BY p.id LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    ).fetchall()
    return envelope([_payment_out(r) for r in rows], total, page)


@router.get(
    "/api/v1/payments/{payment_id}",
    operation_id="get_payment",
    summary="جزئیات پرداخت",
    description="جزئیات پرداخت را همراه با فاکتور، تأمین‌کننده و مرجع بانکی برمی‌گرداند.",
)
def get_payment(
    payment_id: int,
    actor: Annotated[sqlite3.Row, allow(*PAYMENT_VIEW_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    _load_payment(conn, payment_id)
    return _payment_detail(conn, payment_id)


@router.post(
    "/api/v1/payments/{payment_id}/approve",
    operation_id="approve_payment",
    summary="تأیید پرداخت",
    description="پرداخت درخواست‌شده‌ی بالای سقف را توسط مدیر مالی تأیید می‌کند. درخواست‌کننده‌ی پرداخت نمی‌تواند آن را تأیید کند.",
)
def approve_payment(
    payment_id: int,
    actor: Annotated[sqlite3.Row, allow(Role.FINANCE_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    payment = _load_payment(conn, payment_id)
    if payment["status"] != "requested":
        raise err(409, "فقط پرداخت درخواست‌شده قابل تأیید است", "INVALID_STATE")
    if payment["requested_by"] == actor["id"]:
        raise err(403, "درخواست‌کننده‌ی پرداخت نمی‌تواند آن را تأیید کند", "SEGREGATION_OF_DUTIES")
    conn.execute(
        "UPDATE payments SET status = 'approved', approved_by = ?, updated_at = ? WHERE id = ?",
        (actor["id"], now_iso(), payment_id),
    )
    notify(conn, payment["requested_by"], "تأیید پرداخت", f"پرداخت {payment['number']} تأیید شد.")
    audit(conn, actor, "payment.approve", "payment", payment_id, "تأیید پرداخت")
    conn.commit()
    return {"id": payment_id, "status": "approved", "approved_by": actor["id"]}


@router.post(
    "/api/v1/payments/{payment_id}/execute",
    operation_id="execute_payment",
    summary="اجرای پرداخت",
    description="پرداخت تأییدشده را اجرا می‌کند، مبلغ پرداخت‌شده‌ی فاکتور و هزینه‌ی بودجه را به‌روزرسانی می‌کند و به پورتال تأمین‌کننده اطلاع می‌دهد.",
)
def execute_payment(
    payment_id: int,
    actor: Annotated[sqlite3.Row, allow(Role.ACCOUNTS_PAYABLE)],
    conn: Conn,
) -> dict[str, Any]:
    payment = _load_payment(conn, payment_id)
    if payment["status"] not in EXECUTABLE_STATUSES:
        raise err(409, "فقط پرداخت تأییدشده قابل اجراست", "INVALID_STATE")
    invoice = conn.execute("SELECT * FROM invoices WHERE id = ?", (payment["invoice_id"],)).fetchone()
    po = conn.execute("SELECT * FROM purchase_orders WHERE id = ?", (invoice["po_id"],)).fetchone()
    budget = conn.execute(
        "SELECT * FROM budgets WHERE department_id = ? AND fiscal_year = ?",
        (po["department_id"], po["fiscal_year"]),
    ).fetchone()
    if budget is None:
        raise err(409, "بودجه‌ی واحد برای این سال تعریف نشده است", "BUDGET_NOT_FOUND")

    ts = now_iso()
    bank_reference = "BNK-" + secrets.token_hex(4).upper()
    conn.execute(
        "UPDATE payments SET status = 'executed', executed_by = ?, executed_at = ?, bank_reference = ?, "
        "updated_at = ? WHERE id = ?",
        (actor["id"], ts, bank_reference, ts, payment_id),
    )
    paid_amount = invoice["paid_amount"] + payment["amount"]
    invoice_status = "paid" if paid_amount >= invoice["amount"] else "partially_paid"
    conn.execute(
        "UPDATE invoices SET paid_amount = ?, status = ?, updated_at = ? WHERE id = ?",
        (paid_amount, invoice_status, ts, invoice["id"]),
    )
    release = min(payment["amount"], budget["committed"])
    conn.execute(
        "UPDATE budgets SET spent = spent + ?, committed = committed - ? WHERE id = ?",
        (payment["amount"], release, budget["id"]),
    )
    conn.execute(
        "INSERT INTO budget_ledger (budget_id, entry_type, amount, ref_type, ref_id, actor_id, created_at) "
        "VALUES (?, 'spend', ?, 'payment', ?, ?, ?)",
        (budget["id"], payment["amount"], payment_id, actor["id"], ts),
    )
    conn.execute(
        "INSERT INTO budget_ledger (budget_id, entry_type, amount, ref_type, ref_id, actor_id, created_at) "
        "VALUES (?, 'release', ?, 'payment', ?, ?, ?)",
        (budget["id"], release, payment_id, actor["id"], ts),
    )
    po_status = po["status"]
    if po["status"] == "received":
        unpaid = conn.execute(
            "SELECT COUNT(*) FROM invoices WHERE po_id = ? AND status NOT IN ('paid', 'rejected')",
            (po["id"],),
        ).fetchone()[0]
        if unpaid == 0:
            po_status = "closed"
            conn.execute(
                "UPDATE purchase_orders SET status = 'closed', closed_at = ?, updated_at = ? WHERE id = ?",
                (ts, ts, po["id"]),
            )
            conn.execute(
                "UPDATE requisitions SET status = 'closed', updated_at = ? WHERE id = ?",
                (ts, po["requisition_id"]),
            )
            audit(conn, actor, "po.close", "purchase_order", po["id"], "تسویه‌ی کامل")
            audit(conn, actor, "requisition.close", "requisition", po["requisition_id"], "تسویه‌ی کامل سفارش")
    notify_vendor_users(
        conn,
        invoice["vendor_id"],
        "اجرای پرداخت",
        f"پرداخت {payment['number']} برای فاکتور {invoice['vendor_invoice_no']} انجام شد.",
    )
    audit(conn, actor, "payment.execute", "payment", payment_id, f"مرجع بانکی {bank_reference}")
    audit(conn, actor, "invoice.pay", "invoice", invoice["id"], f"وضعیت {invoice_status}")
    conn.commit()
    return {
        "id": payment_id,
        "status": "executed",
        "bank_reference": bank_reference,
        "executed_by": actor["id"],
        "executed_at": ts,
        "invoice_id": invoice["id"],
        "invoice_status": invoice_status,
        "invoice_paid_amount": paid_amount,
        "po_status": po_status,
    }


@router.post(
    "/api/v1/payments/{payment_id}/reject",
    operation_id="reject_payment",
    summary="رد پرداخت",
    description="پرداخت درخواست‌شده را با ذکر دلیل رد می‌کند.",
)
def reject_payment(
    payment_id: int,
    body: ReasonBody,
    actor: Annotated[sqlite3.Row, allow(Role.FINANCE_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    payment = _load_payment(conn, payment_id)
    if payment["status"] != "requested":
        raise err(409, "فقط پرداخت درخواست‌شده قابل رد است", "INVALID_STATE")
    conn.execute(
        "UPDATE payments SET status = 'rejected', reject_reason = ?, updated_at = ? WHERE id = ?",
        (body.reason, now_iso(), payment_id),
    )
    notify(conn, payment["requested_by"], "رد پرداخت", f"پرداخت {payment['number']} رد شد.")
    audit(conn, actor, "payment.reject", "payment", payment_id, body.reason)
    conn.commit()
    return {"id": payment_id, "status": "rejected", "reject_reason": body.reason}
