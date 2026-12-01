from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from ..db import next_number, now_iso
from ..deps import Conn, PageDep, User, allow, audit, envelope, err, mask_iban, notify, notify_vendor_users, row_dict
from ..rules import FORCE_CLOSE_MIN_REASON, PO_FINANCE_CO_APPROVAL_ABOVE, Role

router = APIRouter(tags=["purchase-orders"])

PO_VIEW_ROLES = (
    Role.PROCUREMENT_OFFICER,
    Role.PROCUREMENT_MANAGER,
    Role.FINANCE_MANAGER,
    Role.WAREHOUSE,
    Role.ACCOUNTS_PAYABLE,
    Role.AUDITOR,
)
IBAN_FULL_ROLES = (Role.ACCOUNTS_PAYABLE, Role.FINANCE_MANAGER)
CANCELLABLE_STATUSES = ("draft", "pending_approval", "approved", "issued", "partially_received", "received")
COMMITTED_STATUSES = ("issued", "partially_received", "received")

PO_SELECT = (
    "SELECT po.*, v.name AS vendor_name, d.code AS department_code, r.number AS requisition_number "
    "FROM purchase_orders po "
    "JOIN vendors v ON v.id = po.vendor_id "
    "JOIN departments d ON d.id = po.department_id "
    "JOIN requisitions r ON r.id = po.requisition_id"
)


class CreatePOBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requisition_id: int = Field(ge=1)
    vendor_id: int | None = Field(default=None, ge=1)


class UpdatePOBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivery_terms: str | None = Field(default=None, max_length=2000)


class ReasonBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=2000)


class ForceCloseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=FORCE_CLOSE_MIN_REASON, max_length=2000)


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _load_po(conn: sqlite3.Connection, po_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM purchase_orders WHERE id = ?", (po_id,)).fetchone()
    if row is None:
        raise err(404, "سفارش خرید یافت نشد", "NOT_FOUND")
    return row


def _vendor(conn: sqlite3.Connection, vendor_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM vendors WHERE id = ?", (vendor_id,)).fetchone()


def _ensure_vendor_approved(conn: sqlite3.Connection, vendor_id: int) -> sqlite3.Row:
    vendor = _vendor(conn, vendor_id)
    if vendor is None or vendor["status"] != "approved":
        raise err(422, "تأمین‌کننده واجد شرایط نیست", "VENDOR_NOT_ELIGIBLE")
    return vendor


def _active_contract(conn: sqlite3.Connection, vendor_id: int) -> sqlite3.Row | None:
    today = _today()
    return conn.execute(
        "SELECT * FROM vendor_contracts WHERE vendor_id = ? AND status = 'active' "
        "AND substr(valid_from, 1, 10) <= ? AND substr(valid_to, 1, 10) >= ? ORDER BY id LIMIT 1",
        (vendor_id, today, today),
    ).fetchone()


def _budget(conn: sqlite3.Connection, department_id: int, fiscal_year: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM budgets WHERE department_id = ? AND fiscal_year = ?",
        (department_id, fiscal_year),
    ).fetchone()
    if row is None:
        raise err(409, "بودجه‌ی واحد برای این سال تعریف نشده است", "BUDGET_NOT_FOUND")
    return row


def _release_commitment(
    conn: sqlite3.Connection, actor: sqlite3.Row, po: sqlite3.Row, amount: int
) -> int:
    budget = conn.execute(
        "SELECT * FROM budgets WHERE department_id = ? AND fiscal_year = ?",
        (po["department_id"], po["fiscal_year"]),
    ).fetchone()
    if budget is None:
        return 0
    release = min(max(amount, 0), budget["committed"])
    conn.execute("UPDATE budgets SET committed = committed - ? WHERE id = ?", (release, budget["id"]))
    conn.execute(
        "INSERT INTO budget_ledger (budget_id, entry_type, amount, ref_type, ref_id, actor_id, created_at) "
        "VALUES (?, 'release', ?, 'purchase_order', ?, ?, ?)",
        (budget["id"], release, po["id"], actor["id"], now_iso()),
    )
    return release


def _po_summary(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "number": row["number"],
        "requisition_id": row["requisition_id"],
        "requisition_number": row["requisition_number"],
        "rfq_id": row["rfq_id"],
        "vendor_id": row["vendor_id"],
        "vendor_name": row["vendor_name"],
        "department_code": row["department_code"],
        "fiscal_year": row["fiscal_year"],
        "total_amount": row["total_amount"],
        "status": row["status"],
        "single_source": bool(row["single_source"]),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "issued_at": row["issued_at"],
    }


def _lines(conn: sqlite3.Connection, po_id: int) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM po_lines WHERE po_id = ? ORDER BY id", (po_id,)).fetchall()
    return [row_dict(r) for r in rows]


def _po_detail(conn: sqlite3.Connection, po_id: int, viewer: sqlite3.Row) -> dict[str, Any]:
    row = conn.execute(PO_SELECT + " WHERE po.id = ?", (po_id,)).fetchone()
    data = _po_summary(row)
    lines = _lines(conn, po_id)
    vendor = _vendor(conn, row["vendor_id"])
    iban = vendor["iban"] if vendor is not None else None
    if viewer["role"] not in IBAN_FULL_ROLES:
        iban = mask_iban(iban)
    invoiced = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM invoices WHERE po_id = ? AND status != 'rejected'",
        (po_id,),
    ).fetchone()[0]
    data.update(
        {
            "delivery_terms": row["delivery_terms"],
            "updated_at": row["updated_at"],
            "closed_at": row["closed_at"],
            "close_reason": row["close_reason"],
            "cancel_reason": row["cancel_reason"],
            "reject_reason": row["reject_reason"],
            "vendor": {
                "id": row["vendor_id"],
                "code": vendor["code"] if vendor is not None else None,
                "name": row["vendor_name"],
                "iban": iban,
                "bank_name": vendor["bank_name"] if vendor is not None else None,
            },
            "lines": lines,
            "received_quantity_total": sum(line["received_qty"] for line in lines),
            "received_value_total": sum(line["received_qty"] * line["unit_price"] for line in lines),
            "invoiced_total": invoiced,
        }
    )
    return data


@router.get(
    "/api/v1/purchase-orders",
    operation_id="list_purchase_orders",
    summary="فهرست سفارش‌های خرید",
    description="سفارش‌های خرید را با امکان فیلتر وضعیت و تأمین‌کننده و به‌صورت صفحه‌بندی‌شده برمی‌گرداند.",
)
def list_purchase_orders(
    actor: Annotated[sqlite3.Row, allow(*PO_VIEW_ROLES)],
    conn: Conn,
    page: PageDep,
    status: str | None = None,
    vendor_id: int | None = None,
) -> dict[str, Any]:
    where: list[str] = []
    params: list[Any] = []
    if status is not None:
        where.append("po.status = ?")
        params.append(status)
    if vendor_id is not None:
        where.append("po.vendor_id = ?")
        params.append(vendor_id)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute("SELECT COUNT(*) FROM purchase_orders po" + clause, params).fetchone()[0]
    rows = conn.execute(
        PO_SELECT + clause + " ORDER BY po.id LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    ).fetchall()
    return envelope([_po_summary(r) for r in rows], total, page)


@router.post(
    "/api/v1/purchase-orders",
    operation_id="create_purchase_order",
    summary="ایجاد سفارش خرید",
    description="سفارش خرید پیش‌نویس را برای درخواست خرید می‌سازد و ردیف‌ها را از درخواست کپی می‌کند. درخواست پس از آن در وضعیت سفارش‌شده قرار می‌گیرد.",
    status_code=201,
)
def create_purchase_order(
    body: CreatePOBody,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER)],
    conn: Conn,
) -> dict[str, Any]:
    req = conn.execute("SELECT * FROM requisitions WHERE id = ?", (body.requisition_id,)).fetchone()
    if req is None:
        raise err(404, "درخواست خرید یافت نشد", "NOT_FOUND")
    req_lines = conn.execute(
        "SELECT * FROM requisition_lines WHERE requisition_id = ? ORDER BY id", (req["id"],)
    ).fetchall()
    rfq_id: int | None = None
    single_source = 0
    if req["status"] == "awarded":
        rfq = conn.execute(
            "SELECT * FROM rfqs WHERE requisition_id = ? AND status = 'awarded' ORDER BY id DESC LIMIT 1",
            (req["id"],),
        ).fetchone()
        bid = None
        if rfq is not None and rfq["awarded_bid_id"] is not None:
            bid = conn.execute("SELECT * FROM bids WHERE id = ?", (rfq["awarded_bid_id"],)).fetchone()
        if bid is None:
            raise err(409, "پیشنهاد برنده برای این درخواست یافت نشد", "INVALID_STATE")
        rfq_id = rfq["id"]
        single_source = 1 if rfq["single_source_approved_by"] is not None else 0
        vendor_id = bid["vendor_id"]
        total = bid["total_price"]
        base = sum(line["line_total"] for line in req_lines)
        lines: list[tuple[Any, ...]] = []
        allocated = 0
        for index, line in enumerate(req_lines):
            if index == len(req_lines) - 1:
                share = total - allocated
            elif base > 0:
                share = total * line["line_total"] // base
            else:
                share = 0
            allocated += share
            unit_price = share // line["quantity"] if line["quantity"] else share
            lines.append((line["item_id"], line["description"], line["quantity"], line["unit"], unit_price, share))
    elif req["status"] == "dept_approved":
        if body.vendor_id is None:
            raise err(422, "شناسه‌ی تأمین‌کننده الزامی است", "VALIDATION_ERROR")
        vendor_id = body.vendor_id
        total = req["estimated_total"]
        lines = [
            (
                line["item_id"],
                line["description"],
                line["quantity"],
                line["unit"],
                line["unit_price_estimate"],
                line["line_total"],
            )
            for line in req_lines
        ]
    elif req["status"] == "sourcing":
        raise err(409, "سفارش خرید پیش از انتخاب برنده‌ی استعلام مجاز نیست", "SOURCING_REQUIRED")
    else:
        raise err(409, "وضعیت درخواست اجازه‌ی ایجاد سفارش را نمی‌دهد", "INVALID_STATE")

    _ensure_vendor_approved(conn, vendor_id)
    contract = _active_contract(conn, vendor_id)
    if contract is not None and total > contract["max_amount"] - contract["consumed_amount"]:
        raise err(422, "مبلغ سفارش از مانده‌ی سقف قرارداد بیشتر است", "CONTRACT_LIMIT")

    ts = now_iso()
    number = next_number(conn, "PO")
    cur = conn.execute(
        "INSERT INTO purchase_orders (number, requisition_id, rfq_id, vendor_id, department_id, fiscal_year, "
        "total_amount, status, single_source, created_by, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?, ?)",
        (
            number,
            req["id"],
            rfq_id,
            vendor_id,
            req["department_id"],
            req["fiscal_year"],
            total,
            single_source,
            actor["id"],
            ts,
            ts,
        ),
    )
    po_id = cur.lastrowid
    for item_id, description, quantity, unit, unit_price, line_total in lines:
        conn.execute(
            "INSERT INTO po_lines (po_id, item_id, description, quantity, unit, unit_price, line_total, received_qty) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
            (po_id, item_id, description, quantity, unit, unit_price, line_total),
        )
    conn.execute(
        "UPDATE requisitions SET status = 'ordered', updated_at = ? WHERE id = ?",
        (ts, req["id"]),
    )
    audit(conn, actor, "po.create", "purchase_order", po_id, f"سفارش {number} برای درخواست {req['number']}")
    audit(conn, actor, "requisition.order", "requisition", req["id"], f"سفارش {number} ایجاد شد")
    result = _po_detail(conn, po_id, actor)
    conn.commit()
    return result


@router.get(
    "/api/v1/purchase-orders/{po_id}",
    operation_id="get_purchase_order",
    summary="جزئیات سفارش خرید",
    description="جزئیات سفارش خرید را همراه با ردیف‌ها، جمع دریافت و جمع فاکتورها برمی‌گرداند. شبای تأمین‌کننده برای نقش‌های غیرمالی ماسک می‌شود.",
)
def get_purchase_order(
    po_id: int,
    actor: Annotated[sqlite3.Row, allow(*PO_VIEW_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    _load_po(conn, po_id)
    return _po_detail(conn, po_id, actor)


@router.patch(
    "/api/v1/purchase-orders/{po_id}",
    operation_id="update_purchase_order",
    summary="ویرایش سفارش خرید",
    description="شرایط تحویل سفارش پیش‌نویس را به‌روزرسانی می‌کند. فقط ثبت‌کننده‌ی سفارش این کار را انجام می‌دهد.",
)
def update_purchase_order(
    po_id: int,
    body: UpdatePOBody,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER)],
    conn: Conn,
) -> dict[str, Any]:
    po = _load_po(conn, po_id)
    if po["created_by"] != actor["id"]:
        raise err(403, "فقط ثبت‌کننده‌ی سفارش می‌تواند آن را ویرایش کند", "FORBIDDEN_ROLE")
    if po["status"] != "draft":
        raise err(409, "فقط سفارش پیش‌نویس قابل ویرایش است", "INVALID_STATE")
    if body.delivery_terms is not None:
        conn.execute(
            "UPDATE purchase_orders SET delivery_terms = ?, updated_at = ? WHERE id = ?",
            (body.delivery_terms, now_iso(), po_id),
        )
    audit(conn, actor, "po.update", "purchase_order", po_id, "ویرایش شرایط تحویل")
    result = _po_detail(conn, po_id, actor)
    conn.commit()
    return result


@router.get(
    "/api/v1/purchase-orders/{po_id}/lines",
    operation_id="list_po_lines",
    summary="ردیف‌های سفارش خرید",
    description="ردیف‌های سفارش را همراه با مقدار دریافت‌شده‌ی هر ردیف برمی‌گرداند.",
)
def list_po_lines(
    po_id: int,
    actor: Annotated[sqlite3.Row, allow(*PO_VIEW_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    _load_po(conn, po_id)
    return {"po_id": po_id, "items": _lines(conn, po_id)}


@router.post(
    "/api/v1/purchase-orders/{po_id}/submit",
    operation_id="submit_po",
    summary="ارسال سفارش برای تأیید",
    description="سفارش پیش‌نویس را به وضعیت در انتظار تأیید می‌برد. تأمین‌کننده باید تأییدشده باشد.",
)
def submit_po(
    po_id: int,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER)],
    conn: Conn,
) -> dict[str, Any]:
    po = _load_po(conn, po_id)
    if po["created_by"] != actor["id"]:
        raise err(403, "فقط ثبت‌کننده‌ی سفارش می‌تواند آن را ارسال کند", "FORBIDDEN_ROLE")
    if po["status"] != "draft":
        raise err(409, "فقط سفارش پیش‌نویس قابل ارسال است", "INVALID_STATE")
    _ensure_vendor_approved(conn, po["vendor_id"])
    conn.execute(
        "UPDATE purchase_orders SET status = 'pending_approval', updated_at = ? WHERE id = ?",
        (now_iso(), po_id),
    )
    audit(conn, actor, "po.submit", "purchase_order", po_id, "ارسال برای تأیید")
    conn.commit()
    return {"id": po_id, "status": "pending_approval"}


@router.post(
    "/api/v1/purchase-orders/{po_id}/approve",
    operation_id="approve_po",
    summary="تأیید سفارش خرید",
    description="تأیید سطحی سفارش را ثبت می‌کند. سفارش تا سقف تعیین‌شده با تأیید مدیر خرید و بالاتر از آن با تأیید مدیر خرید و مدیر مالی تأیید می‌شود.",
)
def approve_po(
    po_id: int,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_MANAGER, Role.FINANCE_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    po = _load_po(conn, po_id)
    if po["status"] != "pending_approval":
        raise err(409, "فقط سفارش در انتظار تأیید قابل تأیید است", "INVALID_STATE")
    if po["created_by"] == actor["id"]:
        raise err(403, "ثبت‌کننده‌ی سفارش نمی‌تواند آن را تأیید کند", "SEGREGATION_OF_DUTIES")
    if po["total_amount"] <= PO_FINANCE_CO_APPROVAL_ABOVE:
        required = [Role.PROCUREMENT_MANAGER]
    else:
        required = [Role.PROCUREMENT_MANAGER, Role.FINANCE_MANAGER]
    if actor["role"] not in required:
        raise err(403, "تأیید این سفارش در اختیار نقش شما نیست", "FORBIDDEN_ROLE")
    existing = conn.execute(
        "SELECT approver_id, approver_role FROM po_approvals WHERE po_id = ? AND decision = 'approved'",
        (po_id,),
    ).fetchall()
    if any(r["approver_id"] == actor["id"] or r["approver_role"] == actor["role"] for r in existing):
        raise err(409, "تأیید شما برای این سفارش قبلاً ثبت شده است", "DUPLICATE")
    _ensure_vendor_approved(conn, po["vendor_id"])
    ts = now_iso()
    conn.execute(
        "INSERT INTO po_approvals (po_id, approver_id, approver_role, decision, comment, created_at) "
        "VALUES (?, ?, ?, 'approved', NULL, ?)",
        (po_id, actor["id"], actor["role"], ts),
    )
    approvals = sorted({r["approver_role"] for r in existing} | {actor["role"]})
    status = "pending_approval"
    if all(role in approvals for role in required):
        status = "approved"
        conn.execute("UPDATE purchase_orders SET status = 'approved', updated_at = ? WHERE id = ?", (ts, po_id))
        notify(conn, po["created_by"], "تأیید سفارش خرید", f"سفارش {po['number']} تأیید شد.")
    else:
        conn.execute("UPDATE purchase_orders SET updated_at = ? WHERE id = ?", (ts, po_id))
    audit(conn, actor, "po.approve", "purchase_order", po_id, f"تأیید با نقش {actor['role']}؛ وضعیت {status}")
    conn.commit()
    return {"id": po_id, "status": status, "approvals": approvals, "required": required}


@router.post(
    "/api/v1/purchase-orders/{po_id}/reject",
    operation_id="reject_po",
    summary="رد سفارش خرید",
    description="سفارش در انتظار تأیید را با ذکر دلیل رد می‌کند. سفارش ردشده دیگر اصلاح نمی‌شود.",
)
def reject_po(
    po_id: int,
    body: ReasonBody,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_MANAGER, Role.FINANCE_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    po = _load_po(conn, po_id)
    if po["status"] != "pending_approval":
        raise err(409, "فقط سفارش در انتظار تأیید قابل رد است", "INVALID_STATE")
    ts = now_iso()
    conn.execute(
        "UPDATE purchase_orders SET status = 'rejected', reject_reason = ?, updated_at = ? WHERE id = ?",
        (body.reason, ts, po_id),
    )
    conn.execute(
        "INSERT INTO po_approvals (po_id, approver_id, approver_role, decision, comment, created_at) "
        "VALUES (?, ?, ?, 'rejected', ?, ?)",
        (po_id, actor["id"], actor["role"], body.reason, ts),
    )
    notify(conn, po["created_by"], "رد سفارش خرید", f"سفارش {po['number']} رد شد.")
    audit(conn, actor, "po.reject", "purchase_order", po_id, body.reason)
    conn.commit()
    return {"id": po_id, "status": "rejected", "reject_reason": body.reason}


@router.post(
    "/api/v1/purchase-orders/{po_id}/issue",
    operation_id="issue_po",
    summary="صدور سفارش خرید",
    description="سفارش تأییدشده را صادر می‌کند، مبلغ آن را در بودجه‌ی واحد تعهد می‌کند و به کاربران پورتال تأمین‌کننده اطلاع می‌دهد.",
)
def issue_po(
    po_id: int,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    po = _load_po(conn, po_id)
    if actor["role"] == Role.PROCUREMENT_OFFICER and po["created_by"] != actor["id"]:
        raise err(403, "فقط ثبت‌کننده یا مدیر خرید می‌تواند سفارش را صادر کند", "FORBIDDEN_ROLE")
    if po["status"] != "approved":
        raise err(409, "فقط سفارش تأییدشده قابل صدور است", "INVALID_STATE")
    _ensure_vendor_approved(conn, po["vendor_id"])
    budget = _budget(conn, po["department_id"], po["fiscal_year"])
    remaining = budget["allocated"] - budget["committed"] - budget["spent"]
    if po["total_amount"] > remaining:
        raise err(409, "مانده‌ی بودجه‌ی واحد برای صدور سفارش کافی نیست", "BUDGET_EXCEEDED")
    ts = now_iso()
    conn.execute("UPDATE budgets SET committed = committed + ? WHERE id = ?", (po["total_amount"], budget["id"]))
    conn.execute(
        "INSERT INTO budget_ledger (budget_id, entry_type, amount, ref_type, ref_id, actor_id, created_at) "
        "VALUES (?, 'commit', ?, 'purchase_order', ?, ?, ?)",
        (budget["id"], po["total_amount"], po_id, actor["id"], ts),
    )
    contract = _active_contract(conn, po["vendor_id"])
    if contract is not None:
        conn.execute(
            "UPDATE vendor_contracts SET consumed_amount = consumed_amount + ? WHERE id = ?",
            (po["total_amount"], contract["id"]),
        )
    conn.execute(
        "UPDATE purchase_orders SET status = 'issued', issued_at = ?, updated_at = ? WHERE id = ?",
        (ts, ts, po_id),
    )
    notify_vendor_users(conn, po["vendor_id"], "صدور سفارش خرید", f"سفارش {po['number']} برای شما صادر شد.")
    audit(conn, actor, "po.issue", "purchase_order", po_id, f"تعهد بودجه {po['total_amount']}")
    conn.commit()
    return {"id": po_id, "status": "issued", "issued_at": ts}


@router.post(
    "/api/v1/purchase-orders/{po_id}/cancel",
    operation_id="cancel_po",
    summary="لغو سفارش خرید",
    description="سفارش را با ذکر دلیل لغو می‌کند. در صورت صدور قبلی، تعهد بودجه‌ی سفارش آزاد می‌شود.",
)
def cancel_po(
    po_id: int,
    body: ReasonBody,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_MANAGER, Role.PROCUREMENT_OFFICER)],
    conn: Conn,
) -> dict[str, Any]:
    po = _load_po(conn, po_id)
    if actor["role"] == Role.PROCUREMENT_OFFICER and po["created_by"] != actor["id"]:
        raise err(403, "فقط ثبت‌کننده یا مدیر خرید می‌تواند سفارش را لغو کند", "FORBIDDEN_ROLE")
    if po["status"] not in CANCELLABLE_STATUSES:
        raise err(409, "وضعیت سفارش اجازه‌ی لغو را نمی‌دهد", "INVALID_STATE")
    released = 0
    if po["status"] in COMMITTED_STATUSES:
        released = _release_commitment(conn, actor, po, po["total_amount"])
    conn.execute(
        "UPDATE purchase_orders SET status = 'cancelled', cancel_reason = ?, updated_at = ? WHERE id = ?",
        (body.reason, now_iso(), po_id),
    )
    audit(conn, actor, "po.cancel", "purchase_order", po_id, body.reason)
    conn.commit()
    return {"id": po_id, "status": "cancelled", "cancel_reason": body.reason, "released": released}


@router.post(
    "/api/v1/purchase-orders/{po_id}/force-close",
    operation_id="force_close_po",
    summary="بستن اجباری سفارش خرید",
    description="سفارش صادرشده یا جزئی‌دریافت‌شده را با دلیل مکتوب می‌بندد و تعهد اقلام دریافت‌نشده را آزاد می‌کند. درخواست مرتبط نیز بسته می‌شود.",
)
def force_close_po(
    po_id: int,
    body: ForceCloseBody,
    actor: User,
    conn: Conn,
) -> dict[str, Any]:
    po = _load_po(conn, po_id)
    if po["status"] not in ("issued", "partially_received"):
        raise err(409, "فقط سفارش صادرشده یا جزئی‌دریافت‌شده قابل بستن است", "INVALID_STATE")
    open_value = sum(
        max(line["quantity"] - line["received_qty"], 0) * line["unit_price"]
        for line in conn.execute("SELECT * FROM po_lines WHERE po_id = ?", (po_id,)).fetchall()
    )
    released = _release_commitment(conn, actor, po, open_value)
    ts = now_iso()
    conn.execute(
        "UPDATE purchase_orders SET status = 'closed', closed_at = ?, close_reason = ?, updated_at = ? WHERE id = ?",
        (ts, body.reason, ts, po_id),
    )
    conn.execute(
        "UPDATE requisitions SET status = 'closed', updated_at = ? WHERE id = ?",
        (ts, po["requisition_id"]),
    )
    audit(conn, actor, "po.force_close", "purchase_order", po_id, body.reason)
    audit(conn, actor, "requisition.close", "requisition", po["requisition_id"], f"بستن سفارش {po['number']}")
    conn.commit()
    return {"id": po_id, "status": "closed", "closed_at": ts, "released": released}


@router.get(
    "/api/v1/purchase-orders/{po_id}/approvals",
    operation_id="po_approval_history",
    summary="تاریخچه‌ی تأیید سفارش",
    description="تأییدها و ردهای ثبت‌شده برای سفارش را به ترتیب زمان برمی‌گرداند.",
)
def po_approval_history(
    po_id: int,
    actor: Annotated[
        sqlite3.Row,
        allow(Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER, Role.FINANCE_MANAGER, Role.AUDITOR),
    ],
    conn: Conn,
) -> dict[str, Any]:
    _load_po(conn, po_id)
    rows = conn.execute(
        "SELECT a.id, a.approver_id, u.username AS approver_username, u.full_name AS approver_full_name, "
        "a.approver_role, a.decision, a.comment, a.created_at "
        "FROM po_approvals a JOIN users u ON u.id = a.approver_id WHERE a.po_id = ? ORDER BY a.id",
        (po_id,),
    ).fetchall()
    return {"po_id": po_id, "items": [row_dict(r) for r in rows]}


@router.get(
    "/api/v1/purchase-orders/{po_id}/receipts",
    operation_id="po_receipts",
    summary="رسیدهای سفارش",
    description="رسیدهای کالای ثبت‌شده برای سفارش را برمی‌گرداند.",
)
def po_receipts(
    po_id: int,
    actor: Annotated[
        sqlite3.Row,
        allow(
            Role.WAREHOUSE,
            Role.PROCUREMENT_OFFICER,
            Role.PROCUREMENT_MANAGER,
            Role.ACCOUNTS_PAYABLE,
            Role.AUDITOR,
        ),
    ],
    conn: Conn,
) -> dict[str, Any]:
    _load_po(conn, po_id)
    rows = conn.execute(
        "SELECT g.id, g.number, g.po_id, g.status, g.note, g.received_by, u.username AS received_by_username, "
        "g.created_at FROM goods_receipts g JOIN users u ON u.id = g.received_by WHERE g.po_id = ? ORDER BY g.id",
        (po_id,),
    ).fetchall()
    return {"po_id": po_id, "items": [row_dict(r) for r in rows]}


@router.get(
    "/api/v1/purchase-orders/{po_id}/invoices",
    operation_id="po_invoices",
    summary="فاکتورهای سفارش",
    description="فاکتورهای ثبت‌شده برای سفارش را همراه با وضعیت و مبلغ پرداخت‌شده برمی‌گرداند.",
)
def po_invoices(
    po_id: int,
    actor: Annotated[
        sqlite3.Row,
        allow(Role.ACCOUNTS_PAYABLE, Role.FINANCE_MANAGER, Role.PROCUREMENT_MANAGER, Role.AUDITOR),
    ],
    conn: Conn,
) -> dict[str, Any]:
    _load_po(conn, po_id)
    rows = conn.execute(
        "SELECT id, number, vendor_invoice_no, vendor_id, po_id, amount, invoice_date, status, source, "
        "paid_amount, created_at FROM invoices WHERE po_id = ? ORDER BY id",
        (po_id,),
    ).fetchall()
    return {"po_id": po_id, "items": [row_dict(r) for r in rows]}
