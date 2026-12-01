from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from ..db import next_number, now_iso
from ..deps import Conn, PageDep, allow, audit, envelope, err, mask_iban, notify, notify_role
from ..rules import Role

router = APIRouter(tags=["vendor-portal"])

VendorUser = Annotated[sqlite3.Row, allow(Role.VENDOR)]
PORTAL_PO_STATUSES = ("issued", "partially_received", "received", "closed")
ACKNOWLEDGEABLE_PO_STATUSES = ("issued", "partially_received")
INVOICEABLE_PO_STATUSES = ("issued", "partially_received", "received")
UPDATABLE_PROFILE_COLUMNS = ("contact_name", "contact_phone", "email", "address")
UPDATABLE_BID_COLUMNS = ("total_price", "validity_days", "delivery_days", "note")


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contact_name: str | None = Field(default=None, min_length=1, max_length=120)
    contact_phone: str | None = Field(default=None, min_length=5, max_length=30)
    email: str | None = Field(default=None, min_length=3, max_length=200, pattern=r"^[^@\s]+@[^@\s]+$")
    address: str | None = Field(default=None, min_length=1, max_length=500)


class BidCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_price: int = Field(gt=0)
    validity_days: int = Field(ge=1, le=180)
    delivery_days: int = Field(ge=1, le=365)
    note: str | None = Field(default=None, max_length=1000)


class BidUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_price: int | None = Field(default=None, gt=0)
    validity_days: int | None = Field(default=None, ge=1, le=180)
    delivery_days: int | None = Field(default=None, ge=1, le=365)
    note: str | None = Field(default=None, max_length=1000)


class PortalInvoiceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    po_id: int = Field(ge=1)
    vendor_invoice_no: str = Field(min_length=1, max_length=60)
    amount: int = Field(gt=0)
    invoice_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


def _vendor_id(user: sqlite3.Row) -> int:
    vendor_id = user["vendor_id"]
    if vendor_id is None:
        raise err(404, "تأمین‌کننده‌ی متصل به حساب یافت نشد", "NOT_FOUND")
    return vendor_id


def _own_vendor(conn: sqlite3.Connection, user: sqlite3.Row) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM vendors WHERE id = ?", (_vendor_id(user),)).fetchone()
    if row is None:
        raise err(404, "تأمین‌کننده یافت نشد", "NOT_FOUND")
    return row


def _ensure_eligible(vendor: sqlite3.Row) -> None:
    if vendor["status"] != "approved":
        raise err(422, "تأمین‌کننده تأییدشده نیست", "VENDOR_NOT_ELIGIBLE")


def _parse_ts(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _ensure_rfq_accepts_bids(rfq_status: str, deadline_at: str) -> None:
    if rfq_status != "open":
        raise err(409, "استعلام باز نیست", "INVALID_STATE")
    if _parse_ts(deadline_at) <= datetime.now(timezone.utc):
        raise err(409, "مهلت استعلام گذشته است", "DEADLINE_PASSED")


def _profile_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "national_tax_id": row["national_tax_id"],
        "registration_no": row["registration_no"],
        "iban": mask_iban(row["iban"]),
        "bank_name": row["bank_name"],
        "contact_name": row["contact_name"],
        "contact_phone": row["contact_phone"],
        "email": row["email"],
        "address": row["address"],
        "category": row["category"],
        "status": row["status"],
    }


def _bid_with_rfq(conn: sqlite3.Connection, bid_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT b.*, r.number AS rfq_number, r.status AS rfq_status, r.deadline_at "
        "FROM bids b JOIN rfqs r ON r.id = b.rfq_id WHERE b.id = ?",
        (bid_id,),
    ).fetchone()
    if row is None:
        raise err(404, "پیشنهاد یافت نشد", "NOT_FOUND")
    return row


def _bid_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "rfq_id": row["rfq_id"],
        "rfq_number": row["rfq_number"],
        "total_price": row["total_price"],
        "validity_days": row["validity_days"],
        "delivery_days": row["delivery_days"],
        "note": row["note"],
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _invoice_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "number": row["number"],
        "vendor_invoice_no": row["vendor_invoice_no"],
        "po_id": row["po_id"],
        "po_number": row["po_number"],
        "amount": row["amount"],
        "invoice_date": row["invoice_date"],
        "status": row["status"],
        "source": row["source"],
        "paid_amount": row["paid_amount"],
        "created_at": row["created_at"],
    }


def _own_po(conn: sqlite3.Connection, po_id: int, vendor_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM purchase_orders WHERE id = ? AND vendor_id = ?", (po_id, vendor_id)
    ).fetchone()
    if row is None or row["status"] not in PORTAL_PO_STATUSES:
        raise err(404, "سفارش یافت نشد", "NOT_FOUND")
    return row


@router.get(
    "/api/v1/portal/profile",
    operation_id="portal_get_profile",
    summary="پروفایل تأمین‌کننده",
    description="مشخصات تأمین‌کننده‌ی متصل به حساب پورتال. شبا به‌صورت ماسک‌شده نمایش داده می‌شود.",
)
def portal_get_profile(actor: VendorUser, conn: Conn) -> dict[str, Any]:
    return _profile_dict(_own_vendor(conn, actor))


@router.patch(
    "/api/v1/portal/profile",
    operation_id="portal_update_profile",
    summary="ویرایش پروفایل تأمین‌کننده",
    description="تأمین‌کننده اطلاعات تماس و نشانی خود را ویرایش می‌کند.",
)
def portal_update_profile(body: ProfileUpdate, actor: VendorUser, conn: Conn) -> dict[str, Any]:
    vendor = _own_vendor(conn, actor)
    data = body.model_dump(exclude_none=True)
    columns = [c for c in UPDATABLE_PROFILE_COLUMNS if c in data]
    if not columns:
        raise err(422, "هیچ فیلدی برای تغییر ارسال نشده است", "VALIDATION_ERROR")
    assignments = ", ".join(f"{c} = ?" for c in columns)
    conn.execute(
        "UPDATE vendors SET " + assignments + ", updated_at = ? WHERE id = ?",
        [*(data[c] for c in columns), now_iso(), vendor["id"]],
    )
    audit(conn, actor, "vendor.portal_profile_update", "vendor", vendor["id"], ",".join(columns))
    result = _profile_dict(_own_vendor(conn, actor))
    conn.commit()
    return result


@router.get(
    "/api/v1/portal/rfqs",
    operation_id="portal_list_rfqs",
    summary="استعلام‌های دعوت‌شده",
    description="فهرست استعلام‌هایی که تأمین‌کننده به آن‌ها دعوت شده است، همراه با وضعیت پیشنهاد خودش.",
)
def portal_list_rfqs(actor: VendorUser, conn: Conn, page: PageDep) -> dict[str, Any]:
    vendor_id = _vendor_id(actor)
    total = conn.execute(
        "SELECT COUNT(*) FROM rfq_invitations WHERE vendor_id = ?", (vendor_id,)
    ).fetchone()[0]
    rows = conn.execute(
        "SELECT r.id, r.number, r.status, r.deadline_at, i.invited_at, b.id AS my_bid_id, b.status AS my_bid_status "
        "FROM rfq_invitations i JOIN rfqs r ON r.id = i.rfq_id "
        "LEFT JOIN bids b ON b.rfq_id = r.id AND b.vendor_id = i.vendor_id "
        "WHERE i.vendor_id = ? ORDER BY r.id DESC LIMIT ? OFFSET ?",
        (vendor_id, page.limit, page.offset),
    ).fetchall()
    items = [
        {
            "id": r["id"],
            "number": r["number"],
            "status": r["status"],
            "deadline_at": r["deadline_at"],
            "invited_at": r["invited_at"],
            "my_bid_id": r["my_bid_id"],
            "my_bid_status": r["my_bid_status"],
        }
        for r in rows
    ]
    return envelope(items, total, page)


@router.get(
    "/api/v1/portal/rfqs/{rfq_id}",
    operation_id="portal_get_rfq",
    summary="جزئیات استعلام دعوت‌شده",
    description="جزئیات استعلام و ردیف‌های کالای درخواست برای تأمین‌کننده‌ی دعوت‌شده. پیشنهاد سایر تأمین‌کنندگان نمایش داده نمی‌شود.",
)
def portal_get_rfq(rfq_id: int, actor: VendorUser, conn: Conn) -> dict[str, Any]:
    vendor_id = _vendor_id(actor)
    rfq = conn.execute(
        "SELECT r.*, q.title AS requisition_title FROM rfqs r "
        "JOIN rfq_invitations i ON i.rfq_id = r.id AND i.vendor_id = ? "
        "JOIN requisitions q ON q.id = r.requisition_id WHERE r.id = ?",
        (vendor_id, rfq_id),
    ).fetchone()
    if rfq is None:
        raise err(404, "استعلام یافت نشد", "NOT_FOUND")
    lines = conn.execute(
        "SELECT description, quantity, unit FROM requisition_lines WHERE requisition_id = ? ORDER BY id",
        (rfq["requisition_id"],),
    ).fetchall()
    my_bid = conn.execute(
        "SELECT b.*, r.number AS rfq_number FROM bids b JOIN rfqs r ON r.id = b.rfq_id "
        "WHERE b.rfq_id = ? AND b.vendor_id = ?",
        (rfq_id, vendor_id),
    ).fetchone()
    return {
        "id": rfq["id"],
        "number": rfq["number"],
        "title": rfq["requisition_title"],
        "status": rfq["status"],
        "deadline_at": rfq["deadline_at"],
        "created_at": rfq["created_at"],
        "lines": [{"description": l["description"], "quantity": l["quantity"], "unit": l["unit"]} for l in lines],
        "my_bid": _bid_dict(my_bid) if my_bid else None,
    }


@router.post(
    "/api/v1/portal/rfqs/{rfq_id}/bids",
    status_code=201,
    operation_id="portal_submit_bid",
    summary="ثبت پیشنهاد قیمت",
    description="تأمین‌کننده‌ی تأییدشده و دعوت‌شده تا پیش از مهلت و فقط یک‌بار برای استعلام باز پیشنهاد ثبت می‌کند.",
)
def portal_submit_bid(rfq_id: int, body: BidCreate, actor: VendorUser, conn: Conn) -> dict[str, Any]:
    vendor = _own_vendor(conn, actor)
    _ensure_eligible(vendor)
    rfq = conn.execute(
        "SELECT r.* FROM rfqs r JOIN rfq_invitations i ON i.rfq_id = r.id AND i.vendor_id = ? WHERE r.id = ?",
        (vendor["id"], rfq_id),
    ).fetchone()
    if rfq is None:
        raise err(404, "استعلام یافت نشد", "NOT_FOUND")
    _ensure_rfq_accepts_bids(rfq["status"], rfq["deadline_at"])
    exists = conn.execute(
        "SELECT 1 FROM bids WHERE rfq_id = ? AND vendor_id = ?", (rfq_id, vendor["id"])
    ).fetchone()
    if exists:
        raise err(409, "برای این استعلام قبلاً پیشنهاد ثبت شده است", "DUPLICATE")
    ts = now_iso()
    cur = conn.execute(
        "INSERT INTO bids (rfq_id, vendor_id, total_price, validity_days, delivery_days, note, status, created_at, "
        "updated_at) VALUES (?, ?, ?, ?, ?, ?, 'submitted', ?, ?)",
        (rfq_id, vendor["id"], body.total_price, body.validity_days, body.delivery_days, body.note, ts, ts),
    )
    bid_id = cur.lastrowid
    audit(conn, actor, "bid.submit", "bid", bid_id, rfq["number"])
    notify(conn, rfq["created_by"], "پیشنهاد جدید", f"پیشنهاد جدیدی برای استعلام {rfq['number']} ثبت شد.")
    result = _bid_dict(_bid_with_rfq(conn, bid_id))
    conn.commit()
    return result


@router.get(
    "/api/v1/portal/bids",
    operation_id="portal_list_bids",
    summary="پیشنهادهای من",
    description="فهرست پیشنهادهای ثبت‌شده توسط تأمین‌کننده‌ی جاری.",
)
def portal_list_bids(actor: VendorUser, conn: Conn, page: PageDep) -> dict[str, Any]:
    vendor_id = _vendor_id(actor)
    total = conn.execute("SELECT COUNT(*) FROM bids WHERE vendor_id = ?", (vendor_id,)).fetchone()[0]
    rows = conn.execute(
        "SELECT b.*, r.number AS rfq_number FROM bids b JOIN rfqs r ON r.id = b.rfq_id "
        "WHERE b.vendor_id = ? ORDER BY b.id DESC LIMIT ? OFFSET ?",
        (vendor_id, page.limit, page.offset),
    ).fetchall()
    return envelope([_bid_dict(r) for r in rows], total, page)


@router.get(
    "/api/v1/portal/bids/{bid_id}",
    operation_id="portal_get_bid",
    summary="جزئیات پیشنهاد",
    description="جزئیات یکی از پیشنهادهای تأمین‌کننده‌ی جاری. پیشنهاد دیگران یافت نمی‌شود.",
)
def portal_get_bid(bid_id: int, actor: VendorUser, conn: Conn) -> dict[str, Any]:
    vendor_id = _vendor_id(actor)
    bid = _bid_with_rfq(conn, bid_id)
    if bid["vendor_id"] != vendor_id:
        raise err(404, "پیشنهاد یافت نشد", "NOT_FOUND")
    return _bid_dict(bid)


@router.patch(
    "/api/v1/portal/bids/{bid_id}",
    operation_id="portal_update_bid",
    summary="ویرایش پیشنهاد",
    description="تأمین‌کننده پیشنهاد ثبت‌شده‌ی خود را تا پیش از مهلت و در استعلام باز ویرایش می‌کند.",
)
def portal_update_bid(bid_id: int, body: BidUpdate, actor: VendorUser, conn: Conn) -> dict[str, Any]:
    vendor_id = _vendor_id(actor)
    bid = _bid_with_rfq(conn, bid_id)
    if bid["vendor_id"] != vendor_id:
        raise err(404, "پیشنهاد یافت نشد", "NOT_FOUND")
    if bid["status"] != "submitted":
        raise err(409, "فقط پیشنهاد ثبت‌شده قابل ویرایش است", "INVALID_STATE")
    _ensure_rfq_accepts_bids(bid["rfq_status"], bid["deadline_at"])
    data = body.model_dump(exclude_unset=True)
    for column in ("total_price", "validity_days", "delivery_days"):
        if column in data and data[column] is None:
            raise err(422, "مقدار فیلد نامعتبر است", "VALIDATION_ERROR")
    columns = [c for c in UPDATABLE_BID_COLUMNS if c in data]
    if not columns:
        raise err(422, "هیچ فیلدی برای تغییر ارسال نشده است", "VALIDATION_ERROR")
    assignments = ", ".join(f"{c} = ?" for c in columns)
    conn.execute(
        "UPDATE bids SET " + assignments + ", updated_at = ? WHERE id = ?",
        [*(data[c] for c in columns), now_iso(), bid_id],
    )
    audit(conn, actor, "bid.update", "bid", bid_id, ",".join(columns))
    result = _bid_dict(_bid_with_rfq(conn, bid_id))
    conn.commit()
    return result


@router.delete(
    "/api/v1/portal/bids/{bid_id}",
    operation_id="portal_withdraw_bid",
    summary="پس‌گرفتن پیشنهاد",
    description="تأمین‌کننده پیشنهاد خود را تا پیش از مهلت و در استعلام باز پس می‌گیرد و وضعیت آن withdrawn می‌شود.",
)
def portal_withdraw_bid(bid_id: int, actor: VendorUser, conn: Conn) -> dict[str, Any]:
    _vendor_id(actor)
    bid = _bid_with_rfq(conn, bid_id)
    if bid["status"] != "submitted":
        raise err(409, "فقط پیشنهاد ثبت‌شده قابل پس‌گرفتن است", "INVALID_STATE")
    _ensure_rfq_accepts_bids(bid["rfq_status"], bid["deadline_at"])
    conn.execute("UPDATE bids SET status = 'withdrawn', updated_at = ? WHERE id = ?", (now_iso(), bid_id))
    audit(conn, actor, "bid.withdraw", "bid", bid_id, bid["rfq_number"])
    conn.commit()
    return {"status": "withdrawn"}


@router.get(
    "/api/v1/portal/purchase-orders",
    operation_id="portal_list_purchase_orders",
    summary="سفارش‌های من",
    description="سفارش‌های خرید صادرشده برای تأمین‌کننده‌ی جاری با وضعیت صادرشده، دریافت جزئی، دریافت‌شده یا بسته.",
)
def portal_list_purchase_orders(actor: VendorUser, conn: Conn, page: PageDep) -> dict[str, Any]:
    vendor_id = _vendor_id(actor)
    marks = ", ".join("?" for _ in PORTAL_PO_STATUSES)
    total = conn.execute(
        "SELECT COUNT(*) FROM purchase_orders WHERE vendor_id = ? AND status IN (" + marks + ")",
        (vendor_id, *PORTAL_PO_STATUSES),
    ).fetchone()[0]
    rows = conn.execute(
        "SELECT p.*, a.acknowledged_at FROM purchase_orders p "
        "LEFT JOIN po_acknowledgements a ON a.po_id = p.id "
        "WHERE p.vendor_id = ? AND p.status IN (" + marks + ") ORDER BY p.id DESC LIMIT ? OFFSET ?",
        (vendor_id, *PORTAL_PO_STATUSES, page.limit, page.offset),
    ).fetchall()
    items = [
        {
            "id": r["id"],
            "number": r["number"],
            "status": r["status"],
            "total_amount": r["total_amount"],
            "delivery_terms": r["delivery_terms"],
            "issued_at": r["issued_at"],
            "acknowledged": r["acknowledged_at"] is not None,
            "acknowledged_at": r["acknowledged_at"],
        }
        for r in rows
    ]
    return envelope(items, total, page)


@router.post(
    "/api/v1/portal/purchase-orders/{po_id}/acknowledge",
    operation_id="portal_acknowledge_po",
    summary="تأیید دریافت سفارش",
    description="تأمین‌کننده دریافت سفارش صادرشده‌ی خود را تأیید می‌کند. تکرار این عملیات اثری ندارد.",
)
def portal_acknowledge_po(po_id: int, actor: VendorUser, conn: Conn) -> dict[str, str]:
    vendor_id = _vendor_id(actor)
    po = _own_po(conn, po_id, vendor_id)
    if po["status"] not in ACKNOWLEDGEABLE_PO_STATUSES:
        raise err(409, "این سفارش در وضعیت قابل تأیید دریافت نیست", "INVALID_STATE")
    cur = conn.execute(
        "INSERT OR IGNORE INTO po_acknowledgements (po_id, vendor_user_id, acknowledged_at) VALUES (?, ?, ?)",
        (po_id, actor["id"], now_iso()),
    )
    if cur.rowcount:
        audit(conn, actor, "po.acknowledge", "purchase_order", po_id, po["number"])
    conn.commit()
    return {"status": "acknowledged"}


@router.get(
    "/api/v1/portal/invoices",
    operation_id="portal_list_invoices",
    summary="فاکتورهای من",
    description="فهرست فاکتورهای تأمین‌کننده‌ی جاری با وضعیت و مبلغ پرداخت‌شده.",
)
def portal_list_invoices(actor: VendorUser, conn: Conn, page: PageDep) -> dict[str, Any]:
    vendor_id = _vendor_id(actor)
    total = conn.execute("SELECT COUNT(*) FROM invoices WHERE vendor_id = ?", (vendor_id,)).fetchone()[0]
    rows = conn.execute(
        "SELECT i.*, p.number AS po_number FROM invoices i JOIN purchase_orders p ON p.id = i.po_id "
        "WHERE i.vendor_id = ? ORDER BY i.id DESC LIMIT ? OFFSET ?",
        (vendor_id, page.limit, page.offset),
    ).fetchall()
    return envelope([_invoice_dict(r) for r in rows], total, page)


@router.post(
    "/api/v1/portal/invoices",
    status_code=201,
    operation_id="portal_submit_invoice",
    summary="ثبت فاکتور از پورتال",
    description="تأمین‌کننده‌ی تأییدشده برای سفارش صادرشده‌ی خود فاکتور ثبت می‌کند. فاکتور با منبع پورتال و وضعیت ثبت‌شده ایجاد می‌شود.",
)
def portal_submit_invoice(body: PortalInvoiceCreate, actor: VendorUser, conn: Conn) -> dict[str, Any]:
    vendor = _own_vendor(conn, actor)
    _ensure_eligible(vendor)
    try:
        invoice_date = date.fromisoformat(body.invoice_date)
    except ValueError:
        raise err(422, "تاریخ فاکتور نامعتبر است", "VALIDATION_ERROR") from None
    po = _own_po(conn, body.po_id, vendor["id"])
    if po["status"] not in INVOICEABLE_PO_STATUSES:
        raise err(409, "برای این سفارش در وضعیت فعلی فاکتور ثبت نمی‌شود", "INVALID_STATE")
    duplicate = conn.execute(
        "SELECT 1 FROM invoices WHERE vendor_id = ? AND vendor_invoice_no = ?",
        (vendor["id"], body.vendor_invoice_no),
    ).fetchone()
    if duplicate:
        raise err(409, "شماره‌ی فاکتور تکراری است", "DUPLICATE")
    invoiced = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM invoices WHERE po_id = ? AND status != 'rejected'", (po["id"],)
    ).fetchone()[0]
    if invoiced + body.amount > po["total_amount"]:
        raise err(422, "جمع فاکتورها از مبلغ سفارش بیشتر می‌شود", "OVER_INVOICE")
    number = next_number(conn, "INV")
    ts = now_iso()
    cur = conn.execute(
        "INSERT INTO invoices (number, vendor_invoice_no, vendor_id, po_id, amount, invoice_date, status, source, "
        "paid_amount, registered_by, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, 'registered', 'portal', 0, ?, ?, ?)",
        (number, body.vendor_invoice_no, vendor["id"], po["id"], body.amount, invoice_date.isoformat(), actor["id"], ts, ts),
    )
    invoice_id = cur.lastrowid
    audit(conn, actor, "invoice.register", "invoice", invoice_id, f"{number} portal")
    notify_role(conn, Role.ACCOUNTS_PAYABLE, "فاکتور جدید از پورتال", f"فاکتور {number} برای سفارش {po['number']} ثبت شد.")
    row = conn.execute(
        "SELECT i.*, p.number AS po_number FROM invoices i JOIN purchase_orders p ON p.id = i.po_id WHERE i.id = ?",
        (invoice_id,),
    ).fetchone()
    result = _invoice_dict(row)
    conn.commit()
    return result
