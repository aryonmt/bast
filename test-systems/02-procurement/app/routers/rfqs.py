from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from ..db import next_number, now_iso
from ..deps import Conn, PageDep, allow, audit, envelope, err, notify, notify_vendor_users
from ..rules import MIN_BIDS, SINGLE_SOURCE_MIN_REASON, Role

router = APIRouter(tags=["rfqs"])

VIEW_ROLES = (Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER, Role.AUDITOR)
URGENT_MIN_DEADLINE = timedelta(hours=24)
MIN_DEADLINE = timedelta(hours=1)


class RfqCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requisition_id: int = Field(ge=1)
    deadline_at: str = Field(min_length=10, max_length=40)
    vendor_ids: list[int] = Field(min_length=1, max_length=10)


class InviteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor_ids: list[int] = Field(min_length=1, max_length=10)


class AwardBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bid_id: int = Field(ge=1)


class SingleSourceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=SINGLE_SOURCE_MIN_REASON, max_length=2000)


class RfqCancelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=1000)


def _parse_dt(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise err(422, "قالب مهلت استعلام نامعتبر است", "VALIDATION_ERROR") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _load_rfq(conn: sqlite3.Connection, rfq_id: int) -> sqlite3.Row:
    rfq = conn.execute("SELECT * FROM rfqs WHERE id = ?", (rfq_id,)).fetchone()
    if rfq is None:
        raise err(404, "استعلام یافت نشد", "NOT_FOUND")
    return rfq


def _check_vendors(conn: sqlite3.Connection, vendor_ids: list[int]) -> list[sqlite3.Row]:
    if len(set(vendor_ids)) != len(vendor_ids):
        raise err(422, "شناسه‌ی تأمین‌کننده تکراری است", "VALIDATION_ERROR")
    rows: list[sqlite3.Row] = []
    bad: list[str] = []
    for vendor_id in vendor_ids:
        row = conn.execute("SELECT id, code, name, status FROM vendors WHERE id = ?", (vendor_id,)).fetchone()
        if row is None:
            bad.append(str(vendor_id))
        elif row["status"] != "approved":
            bad.append(row["code"])
        else:
            rows.append(row)
    if bad:
        raise err(
            422,
            "تأمین‌کنندگان زیر واجد شرایط دعوت نیستند: " + "، ".join(bad),
            "VENDOR_NOT_ELIGIBLE",
        )
    return rows


def _bid_count(conn: sqlite3.Connection, rfq_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM bids WHERE rfq_id = ? AND status != 'withdrawn'", (rfq_id,)
    ).fetchone()[0]


def _rfq_detail(conn: sqlite3.Connection, rfq_id: int) -> dict[str, Any]:
    rfq = conn.execute(
        "SELECT f.*, r.number AS requisition_number, u.username AS created_by_username, "
        "s.username AS single_source_approved_by_username FROM rfqs f "
        "JOIN requisitions r ON r.id = f.requisition_id JOIN users u ON u.id = f.created_by "
        "LEFT JOIN users s ON s.id = f.single_source_approved_by WHERE f.id = ?",
        (rfq_id,),
    ).fetchone()
    invitations = conn.execute(
        "SELECT i.vendor_id, i.invited_at, v.code, v.name, "
        "(SELECT b.status FROM bids b WHERE b.rfq_id = i.rfq_id AND b.vendor_id = i.vendor_id) AS bid_status "
        "FROM rfq_invitations i JOIN vendors v ON v.id = i.vendor_id WHERE i.rfq_id = ? ORDER BY i.vendor_id",
        (rfq_id,),
    ).fetchall()
    return {
        "id": rfq["id"],
        "number": rfq["number"],
        "requisition_id": rfq["requisition_id"],
        "requisition_number": rfq["requisition_number"],
        "status": rfq["status"],
        "deadline_at": rfq["deadline_at"],
        "created_by_username": rfq["created_by_username"],
        "single_source_approved_by_username": rfq["single_source_approved_by_username"],
        "single_source_reason": rfq["single_source_reason"],
        "awarded_bid_id": rfq["awarded_bid_id"],
        "created_at": rfq["created_at"],
        "closed_at": rfq["closed_at"],
        "bid_count": _bid_count(conn, rfq_id),
        "invitations": [
            {
                "vendor_id": i["vendor_id"],
                "vendor_code": i["code"],
                "vendor_name": i["name"],
                "invited_at": i["invited_at"],
                "bid_status": i["bid_status"],
            }
            for i in invitations
        ],
    }


@router.get(
    "/api/v1/rfqs",
    operation_id="list_rfqs",
    summary="فهرست استعلام‌ها",
    description="استعلام‌های قیمت را با صفحه‌بندی و فیلتر اختیاری وضعیت برمی‌گرداند. فقط برای نقش‌های خرید و حسابرس.",
)
def list_rfqs(
    actor: Annotated[sqlite3.Row, allow(*VIEW_ROLES)],
    conn: Conn,
    page: PageDep,
    status: Annotated[str | None, Query(max_length=30)] = None,
) -> dict[str, Any]:
    where = ""
    params: list[Any] = []
    if status:
        where = " WHERE f.status = ?"
        params.append(status)
    total = conn.execute("SELECT COUNT(*) FROM rfqs f" + where, params).fetchone()[0]
    rows = conn.execute(
        "SELECT f.id, f.number, f.requisition_id, f.status, f.deadline_at, f.created_at, f.awarded_bid_id, "
        "r.number AS requisition_number, "
        "(SELECT COUNT(*) FROM bids b WHERE b.rfq_id = f.id AND b.status != 'withdrawn') AS bid_count, "
        "(SELECT COUNT(*) FROM rfq_invitations i WHERE i.rfq_id = f.id) AS invitation_count "
        "FROM rfqs f JOIN requisitions r ON r.id = f.requisition_id"
        + where
        + " ORDER BY f.id DESC LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    ).fetchall()
    items = [
        {
            "id": r["id"],
            "number": r["number"],
            "requisition_id": r["requisition_id"],
            "requisition_number": r["requisition_number"],
            "status": r["status"],
            "deadline_at": r["deadline_at"],
            "bid_count": r["bid_count"],
            "invitation_count": r["invitation_count"],
            "awarded_bid_id": r["awarded_bid_id"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]
    return envelope(items, total, page)


@router.post(
    "/api/v1/rfqs",
    operation_id="create_rfq",
    summary="ایجاد استعلام قیمت",
    description="برای درخواست تأییدشده‌ی واحد، استعلام قیمت با مهلت و فهرست تأمین‌کنندگان دعوت‌شده ایجاد می‌کند. درخواست به وضعیت در حال استعلام می‌رود و تأمین‌کنندگان مطلع می‌شوند.",
    status_code=201,
)
def create_rfq(
    body: RfqCreateBody,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER)],
    conn: Conn,
) -> dict[str, Any]:
    deadline = _parse_dt(body.deadline_at)
    now = datetime.now(timezone.utc)
    if deadline <= now + MIN_DEADLINE:
        raise err(422, "مهلت استعلام باید بیش از یک ساعت بعد باشد", "VALIDATION_ERROR")
    vendors = _check_vendors(conn, body.vendor_ids)
    req = conn.execute("SELECT * FROM requisitions WHERE id = ?", (body.requisition_id,)).fetchone()
    if req is None:
        raise err(404, "درخواست خرید یافت نشد", "NOT_FOUND")
    if req["status"] != "dept_approved":
        raise err(409, "استعلام فقط برای درخواست تأییدشده‌ی واحد ایجاد می‌شود", "INVALID_STATE")
    if req["priority"] == "urgent" and deadline < now + URGENT_MIN_DEADLINE:
        raise err(422, "مهلت استعلام درخواست فوری باید حداقل ۲۴ ساعت باشد", "VALIDATION_ERROR")
    ts = now_iso()
    number = next_number(conn, "RFQ")
    cur = conn.execute(
        "INSERT INTO rfqs (number, requisition_id, status, deadline_at, created_by, created_at) "
        "VALUES (?, ?, 'open', ?, ?, ?)",
        (number, req["id"], deadline.isoformat(timespec="seconds"), actor["id"], ts),
    )
    rfq_id = cur.lastrowid
    for vendor in vendors:
        conn.execute(
            "INSERT INTO rfq_invitations (rfq_id, vendor_id, invited_at) VALUES (?, ?, ?)",
            (rfq_id, vendor["id"], ts),
        )
    conn.execute(
        "UPDATE requisitions SET status = 'sourcing', updated_at = ? WHERE id = ?", (ts, req["id"])
    )
    audit(conn, actor, "rfq.create", "rfq", rfq_id, number)
    audit(conn, actor, "requisition.sourcing", "requisition", req["id"], number)
    for vendor in vendors:
        notify_vendor_users(
            conn,
            vendor["id"],
            "دعوت به استعلام قیمت",
            f"شما به استعلام {number} دعوت شده‌اید. مهلت: {deadline.isoformat(timespec='seconds')}",
        )
    data = _rfq_detail(conn, rfq_id)
    conn.commit()
    return data


@router.get(
    "/api/v1/rfqs/{rfq_id}",
    operation_id="get_rfq",
    summary="جزئیات استعلام",
    description="جزئیات استعلام، تأمین‌کنندگان دعوت‌شده و تعداد پیشنهادها را برمی‌گرداند. فقط برای نقش‌های خرید و حسابرس.",
)
def get_rfq(
    rfq_id: int,
    actor: Annotated[sqlite3.Row, allow(*VIEW_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    _load_rfq(conn, rfq_id)
    return _rfq_detail(conn, rfq_id)


@router.post(
    "/api/v1/rfqs/{rfq_id}/invitations",
    operation_id="invite_vendors",
    summary="دعوت تأمین‌کنندگان به استعلام",
    description="تأمین‌کنندگان تأییدشده را به استعلام باز دعوت می‌کند. دعوت‌های تکراری نادیده گرفته می‌شوند.",
)
def invite_vendors(
    rfq_id: int,
    body: InviteBody,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER)],
    conn: Conn,
) -> dict[str, Any]:
    rfq = _load_rfq(conn, rfq_id)
    if rfq["status"] != "open":
        raise err(409, "دعوت فقط برای استعلام باز ممکن است", "INVALID_STATE")
    vendors = _check_vendors(conn, body.vendor_ids)
    ts = now_iso()
    invited: list[int] = []
    for vendor in vendors:
        exists = conn.execute(
            "SELECT 1 FROM rfq_invitations WHERE rfq_id = ? AND vendor_id = ?", (rfq_id, vendor["id"])
        ).fetchone()
        if exists:
            continue
        conn.execute(
            "INSERT INTO rfq_invitations (rfq_id, vendor_id, invited_at) VALUES (?, ?, ?)",
            (rfq_id, vendor["id"], ts),
        )
        invited.append(vendor["id"])
        notify_vendor_users(
            conn,
            vendor["id"],
            "دعوت به استعلام قیمت",
            f"شما به استعلام {rfq['number']} دعوت شده‌اید. مهلت: {rfq['deadline_at']}",
        )
    audit(conn, actor, "rfq.invite", "rfq", rfq_id, ",".join(str(v) for v in invited))
    conn.commit()
    return {"invited": len(invited), "vendor_ids": invited}


@router.post(
    "/api/v1/rfqs/{rfq_id}/close",
    operation_id="close_rfq",
    summary="بستن استعلام",
    description="استعلام باز را می‌بندد تا انتخاب برنده ممکن شود. استعلام غیرباز قابل بستن نیست.",
)
def close_rfq(
    rfq_id: int,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER)],
    conn: Conn,
) -> dict[str, Any]:
    rfq = _load_rfq(conn, rfq_id)
    if rfq["status"] != "open":
        raise err(409, "فقط استعلام باز قابل بستن است", "INVALID_STATE")
    conn.execute("UPDATE rfqs SET status = 'closed', closed_at = ? WHERE id = ?", (now_iso(), rfq_id))
    audit(conn, actor, "rfq.close", "rfq", rfq_id, rfq["number"])
    data = _rfq_detail(conn, rfq_id)
    conn.commit()
    return data


@router.get(
    "/api/v1/rfqs/{rfq_id}/bids",
    operation_id="list_rfq_bids",
    summary="پیشنهادهای استعلام",
    description="پیشنهادهای ثبت‌شده برای استعلام را با نام تأمین‌کننده و قیمت برمی‌گرداند. فقط برای نقش‌های خرید و حسابرس.",
)
def list_rfq_bids(
    rfq_id: int,
    actor: Annotated[sqlite3.Row, allow(*VIEW_ROLES)],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    _load_rfq(conn, rfq_id)
    total = conn.execute("SELECT COUNT(*) FROM bids WHERE rfq_id = ?", (rfq_id,)).fetchone()[0]
    rows = conn.execute(
        "SELECT b.*, v.code AS vendor_code, v.name AS vendor_name FROM bids b "
        "JOIN vendors v ON v.id = b.vendor_id WHERE b.rfq_id = ? ORDER BY b.id LIMIT ? OFFSET ?",
        (rfq_id, page.limit, page.offset),
    ).fetchall()
    items = [
        {
            "id": r["id"],
            "vendor_id": r["vendor_id"],
            "vendor_code": r["vendor_code"],
            "vendor_name": r["vendor_name"],
            "total_price": r["total_price"],
            "validity_days": r["validity_days"],
            "delivery_days": r["delivery_days"],
            "note": r["note"],
            "status": r["status"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
        for r in rows
    ]
    return envelope(items, total, page)


@router.post(
    "/api/v1/rfqs/{rfq_id}/award",
    operation_id="award_rfq",
    summary="انتخاب برنده‌ی استعلام",
    description="پیشنهاد برنده را در استعلام بسته انتخاب می‌کند و سایر پیشنهادها رد می‌شوند. حداقل سه پیشنهاد یا تأیید تک‌منبعی لازم است.",
)
def award_rfq(
    rfq_id: int,
    body: AwardBody,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER)],
    conn: Conn,
) -> dict[str, Any]:
    rfq = _load_rfq(conn, rfq_id)
    if rfq["status"] != "closed":
        raise err(409, "انتخاب برنده فقط پس از بسته‌شدن استعلام ممکن است", "INVALID_STATE")
    bid = conn.execute(
        "SELECT * FROM bids WHERE id = ? AND rfq_id = ? AND status = 'submitted'", (body.bid_id, rfq_id)
    ).fetchone()
    if bid is None:
        raise err(404, "پیشنهاد یافت نشد", "NOT_FOUND")
    submitted = conn.execute(
        "SELECT COUNT(*) FROM bids WHERE rfq_id = ? AND status = 'submitted'", (rfq_id,)
    ).fetchone()[0]
    if submitted < MIN_BIDS and rfq["single_source_approved_by"] is None:
        raise err(409, "تعداد پیشنهادها برای انتخاب برنده کافی نیست", "INSUFFICIENT_BIDS")
    ts = now_iso()
    conn.execute("UPDATE bids SET status = 'selected', updated_at = ? WHERE id = ?", (ts, bid["id"]))
    conn.execute(
        "UPDATE bids SET status = 'rejected', updated_at = ? WHERE rfq_id = ? AND status = 'submitted' AND id != ?",
        (ts, rfq_id, bid["id"]),
    )
    conn.execute("UPDATE rfqs SET status = 'awarded', awarded_bid_id = ? WHERE id = ?", (bid["id"], rfq_id))
    conn.execute(
        "UPDATE requisitions SET status = 'awarded', updated_at = ? WHERE id = ?", (ts, rfq["requisition_id"])
    )
    audit(conn, actor, "rfq.award", "rfq", rfq_id, f"پیشنهاد {bid['id']}")
    audit(conn, actor, "requisition.award", "requisition", rfq["requisition_id"], rfq["number"])
    notify_vendor_users(
        conn,
        bid["vendor_id"],
        "برنده‌ی استعلام",
        f"پیشنهاد شما در استعلام {rfq['number']} برنده شد.",
    )
    req = conn.execute("SELECT requester_id, number FROM requisitions WHERE id = ?", (rfq["requisition_id"],)).fetchone()
    if req is not None:
        notify(conn, req["requester_id"], "استعلام درخواست به نتیجه رسید", f"برای درخواست {req['number']} برنده انتخاب شد.")
    data = _rfq_detail(conn, rfq_id)
    conn.commit()
    return data


@router.post(
    "/api/v1/rfqs/{rfq_id}/single-source-approval",
    operation_id="approve_single_source",
    summary="تأیید تک‌منبعی",
    description="خرید تک‌منبعی را با دلیل مکتوب برای استعلام باز یا بسته تأیید می‌کند. پس از آن انتخاب برنده با کمتر از سه پیشنهاد ممکن است.",
)
def approve_single_source(
    rfq_id: int,
    body: SingleSourceBody,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    rfq = _load_rfq(conn, rfq_id)
    if rfq["status"] not in ("open", "closed"):
        raise err(409, "تأیید تک‌منبعی فقط برای استعلام باز یا بسته ممکن است", "INVALID_STATE")
    conn.execute(
        "UPDATE rfqs SET single_source_approved_by = ?, single_source_reason = ? WHERE id = ?",
        (actor["id"], body.reason, rfq_id),
    )
    audit(conn, actor, "rfq.single_source", "rfq", rfq_id, body.reason)
    data = _rfq_detail(conn, rfq_id)
    conn.commit()
    return data


@router.post(
    "/api/v1/rfqs/{rfq_id}/cancel",
    operation_id="cancel_rfq",
    summary="لغو استعلام",
    description="استعلام باز یا بسته‌ای را که هنوز برنده ندارد لغو می‌کند. درخواست مرتبط به وضعیت تأییدشده‌ی واحد برمی‌گردد.",
)
def cancel_rfq(
    rfq_id: int,
    body: RfqCancelBody,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    rfq = _load_rfq(conn, rfq_id)
    if rfq["status"] not in ("open", "closed") or rfq["awarded_bid_id"] is not None:
        raise err(409, "فقط استعلام باز یا بسته‌ی بدون برنده قابل لغو است", "INVALID_STATE")
    ts = now_iso()
    conn.execute(
        "UPDATE rfqs SET status = 'cancelled', closed_at = COALESCE(closed_at, ?) WHERE id = ?", (ts, rfq_id)
    )
    conn.execute(
        "UPDATE requisitions SET status = 'dept_approved', updated_at = ? WHERE id = ?",
        (ts, rfq["requisition_id"]),
    )
    audit(conn, actor, "rfq.cancel", "rfq", rfq_id, body.reason)
    audit(conn, actor, "requisition.return_to_approved", "requisition", rfq["requisition_id"], rfq["number"])
    data = _rfq_detail(conn, rfq_id)
    conn.commit()
    return data


@router.get(
    "/api/v1/rfqs/{rfq_id}/evaluation-sheet",
    operation_id="rfq_evaluation_sheet",
    summary="برگه‌ی ارزیابی پیشنهادها",
    description="پیشنهادهای فعال را بر اساس قیمت مرتب می‌کند و امتیاز قیمت نسبت به کمترین قیمت را محاسبه می‌کند. مدت تحویل و اعتبار هم نمایش داده می‌شود.",
)
def rfq_evaluation_sheet(
    rfq_id: int,
    actor: Annotated[sqlite3.Row, allow(*VIEW_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    rfq = _load_rfq(conn, rfq_id)
    rows = conn.execute(
        "SELECT b.*, v.code AS vendor_code, v.name AS vendor_name FROM bids b "
        "JOIN vendors v ON v.id = b.vendor_id WHERE b.rfq_id = ? AND b.status != 'withdrawn' "
        "ORDER BY b.total_price, b.id",
        (rfq_id,),
    ).fetchall()
    min_price = rows[0]["total_price"] if rows else 0
    items = []
    for rank, r in enumerate(rows, start=1):
        price = r["total_price"]
        items.append(
            {
                "rank": rank,
                "bid_id": r["id"],
                "vendor_id": r["vendor_id"],
                "vendor_code": r["vendor_code"],
                "vendor_name": r["vendor_name"],
                "total_price": price,
                "price_score": round(min_price / price * 100, 2) if price else 0.0,
                "delivery_days": r["delivery_days"],
                "validity_days": r["validity_days"],
                "status": r["status"],
            }
        )
    return {
        "rfq_id": rfq["id"],
        "rfq_number": rfq["number"],
        "status": rfq["status"],
        "min_price": min_price,
        "items": items,
    }
