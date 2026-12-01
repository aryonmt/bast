from __future__ import annotations

import sqlite3
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from ..db import next_number, now_iso
from ..deps import (
    Conn,
    PageDep,
    active_delegation,
    allow,
    audit,
    can_view_requisition,
    envelope,
    err,
    is_procurement_viewer,
    notify,
)
from ..rules import (
    BUSINESS_VIEW_ROLES,
    DEFAULT_FISCAL_YEAR,
    DEPT_APPROVAL_LIMIT,
    PROCUREMENT_ROLES,
    REJECT_MIN_REASON,
    Role,
)

router = APIRouter(tags=["requisitions"])

REQ_ROLES = (Role.REQUESTER, Role.DEPT_MANAGER, *BUSINESS_VIEW_ROLES)
DECISION_ROLES = (Role.REQUESTER, Role.DEPT_MANAGER, Role.PROCUREMENT_MANAGER)
COMMENT_ROLES = (
    Role.REQUESTER,
    Role.DEPT_MANAGER,
    Role.PROCUREMENT_OFFICER,
    Role.PROCUREMENT_MANAGER,
    Role.WAREHOUSE,
    Role.ACCOUNTS_PAYABLE,
    Role.FINANCE_MANAGER,
)


class RequisitionCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=200)
    justification: str = Field(min_length=3, max_length=2000)
    priority: Literal["normal", "urgent"] = "normal"


class RequisitionUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=3, max_length=200)
    justification: str | None = Field(default=None, min_length=3, max_length=2000)
    priority: Literal["normal", "urgent"] | None = None


class CancelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=1000)


class ApproveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=1000)


class RejectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=REJECT_MIN_REASON, max_length=1000)


class LineCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: int | None = Field(default=None, ge=1)
    description: str = Field(min_length=1, max_length=500)
    quantity: int = Field(gt=0, le=1_000_000)
    unit: str = Field(min_length=1, max_length=50)
    unit_price_estimate: int = Field(ge=0, le=1_000_000_000_000)


class LineUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: int | None = Field(default=None, ge=1)
    description: str | None = Field(default=None, min_length=1, max_length=500)
    quantity: int | None = Field(default=None, gt=0, le=1_000_000)
    unit: str | None = Field(default=None, min_length=1, max_length=50)
    unit_price_estimate: int | None = Field(default=None, ge=0, le=1_000_000_000_000)


class CommentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=2000)
    visibility: Literal["requester", "procurement"] = "requester"


def _fiscal_year(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM app_config WHERE key = ?", ("default_fiscal_year",)).fetchone()
    if row is None:
        return DEFAULT_FISCAL_YEAR
    try:
        return int(row["value"])
    except (TypeError, ValueError):
        return DEFAULT_FISCAL_YEAR


def _load(conn: sqlite3.Connection, req_id: int) -> sqlite3.Row:
    req = conn.execute("SELECT * FROM requisitions WHERE id = ?", (req_id,)).fetchone()
    if req is None:
        raise err(404, "درخواست خرید یافت نشد", "NOT_FOUND")
    return req


def _visible(conn: sqlite3.Connection, user: sqlite3.Row, req_id: int) -> sqlite3.Row:
    req = _load(conn, req_id)
    if not can_view_requisition(conn, user, req):
        raise err(404, "درخواست خرید یافت نشد", "NOT_FOUND")
    return req


def _ensure_owner(user: sqlite3.Row, req: sqlite3.Row) -> None:
    if req["requester_id"] != user["id"]:
        raise err(403, "فقط ثبت‌کننده‌ی درخواست مجاز به این عملیات است", "FORBIDDEN_ROLE")


def _ensure_draft(req: sqlite3.Row) -> None:
    if req["status"] != "draft":
        raise err(409, "درخواست در وضعیت پیش‌نویس نیست", "INVALID_STATE")


def _owned_draft(conn: sqlite3.Connection, user: sqlite3.Row, req_id: int) -> sqlite3.Row:
    req = _visible(conn, user, req_id)
    _ensure_owner(user, req)
    _ensure_draft(req)
    return req


def _recompute_total(conn: sqlite3.Connection, req_id: int) -> int:
    total = conn.execute(
        "SELECT COALESCE(SUM(line_total), 0) FROM requisition_lines WHERE requisition_id = ?",
        (req_id,),
    ).fetchone()[0]
    conn.execute(
        "UPDATE requisitions SET estimated_total = ?, updated_at = ? WHERE id = ?",
        (total, now_iso(), req_id),
    )
    return int(total)


def _line_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "requisition_id": row["requisition_id"],
        "item_id": row["item_id"],
        "description": row["description"],
        "quantity": row["quantity"],
        "unit": row["unit"],
        "unit_price_estimate": row["unit_price_estimate"],
        "line_total": row["line_total"],
    }


def _summary(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "number": row["number"],
        "title": row["title"],
        "priority": row["priority"],
        "status": row["status"],
        "estimated_total": row["estimated_total"],
        "fiscal_year": row["fiscal_year"],
        "department_code": row["department_code"],
        "requester_username": row["requester_username"],
        "created_at": row["created_at"],
        "submitted_at": row["submitted_at"],
    }


def _detail(conn: sqlite3.Connection, user: sqlite3.Row, req_id: int) -> dict[str, Any]:
    row = conn.execute(
        "SELECT r.*, d.code AS department_code, u.username AS requester_username, "
        "u.full_name AS requester_full_name, du.username AS decided_by_username "
        "FROM requisitions r JOIN departments d ON d.id = r.department_id "
        "JOIN users u ON u.id = r.requester_id LEFT JOIN users du ON du.id = r.decided_by "
        "WHERE r.id = ?",
        (req_id,),
    ).fetchone()
    lines = conn.execute(
        "SELECT * FROM requisition_lines WHERE requisition_id = ? ORDER BY id", (req_id,)
    ).fetchall()
    po = conn.execute(
        "SELECT id, number FROM purchase_orders WHERE requisition_id = ? ORDER BY id DESC LIMIT 1", (req_id,)
    ).fetchone()
    rfq = conn.execute(
        "SELECT number, status FROM rfqs WHERE requisition_id = ? ORDER BY id DESC LIMIT 1", (req_id,)
    ).fetchone()
    data = _summary(row)
    data.update(
        {
            "justification": row["justification"],
            "department_id": row["department_id"],
            "requester_id": row["requester_id"],
            "requester_full_name": row["requester_full_name"],
            "decided_by": row["decided_by"],
            "decided_by_username": row["decided_by_username"],
            "decided_at": row["decided_at"],
            "decision_note": row["decision_note"],
            "cancel_reason": row["cancel_reason"],
            "updated_at": row["updated_at"],
            "lines": [_line_dict(line) for line in lines],
            "po_id": po["id"] if po else None,
            "po_number": po["number"] if po else None,
            "rfq_number": rfq["number"] if rfq else None,
            "rfq_status": rfq["status"] if rfq else None,
        }
    )
    if is_procurement_viewer(user):
        data["internal_notes"] = row["internal_notes"]
    return data


def _decision_gate(conn: sqlite3.Connection, actor: sqlite3.Row, req: sqlite3.Row) -> None:
    role = actor["role"]
    if role == Role.REQUESTER:
        if active_delegation(conn, actor["id"], req["department_id"]) is None:
            raise err(403, "نقش شما مجاز به تأیید یا رد درخواست نیست", "FORBIDDEN_ROLE")
    elif role not in (Role.DEPT_MANAGER, Role.PROCUREMENT_MANAGER):
        raise err(403, "نقش شما مجاز به تأیید یا رد درخواست نیست", "FORBIDDEN_ROLE")


def _decision_checks(actor: sqlite3.Row, req: sqlite3.Row) -> None:
    if req["requester_id"] == actor["id"]:
        raise err(403, "ثبت‌کننده نمی‌تواند درباره‌ی درخواست خودش تصمیم بگیرد", "SEGREGATION_OF_DUTIES")
    if req["status"] != "submitted":
        raise err(409, "فقط درخواست ارسال‌شده قابل تصمیم‌گیری است", "INVALID_STATE")
    if req["estimated_total"] > DEPT_APPROVAL_LIMIT and actor["role"] != Role.PROCUREMENT_MANAGER:
        raise err(403, "مبلغ درخواست از سقف تأیید واحد بیشتر است", "LIMIT_EXCEEDED")


@router.get(
    "/api/v1/requisitions",
    operation_id="list_requisitions",
    summary="فهرست درخواست‌های خرید",
    description="درخواست‌هایی را که کاربر اجازه‌ی دیدنشان را دارد با صفحه‌بندی برمی‌گرداند. فیلتر بر اساس وضعیت و کد واحد ممکن است.",
)
def list_requisitions(
    actor: Annotated[sqlite3.Row, allow(*REQ_ROLES)],
    conn: Conn,
    page: PageDep,
    status: Annotated[str | None, Query(max_length=30)] = None,
    department_code: Annotated[str | None, Query(max_length=20)] = None,
) -> dict[str, Any]:
    where: list[str] = []
    params: list[Any] = []
    if actor["role"] == Role.REQUESTER:
        where.append("r.requester_id = ?")
        params.append(actor["id"])
    elif actor["role"] == Role.DEPT_MANAGER:
        where.append("r.department_id = ?")
        params.append(actor["department_id"])
    if status:
        where.append("r.status = ?")
        params.append(status)
    if department_code:
        where.append("d.code = ?")
        params.append(department_code)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    base = (
        " FROM requisitions r JOIN departments d ON d.id = r.department_id "
        "JOIN users u ON u.id = r.requester_id" + clause
    )
    total = conn.execute("SELECT COUNT(*)" + base, params).fetchone()[0]
    rows = conn.execute(
        "SELECT r.*, d.code AS department_code, u.username AS requester_username"
        + base
        + " ORDER BY r.id DESC LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    ).fetchall()
    return envelope([_summary(row) for row in rows], total, page)


@router.post(
    "/api/v1/requisitions",
    operation_id="create_requisition",
    summary="ثبت درخواست خرید",
    description="درخواست خرید جدید در واحد کاربر و با وضعیت پیش‌نویس ثبت می‌کند. شماره‌ی درخواست خودکار ساخته می‌شود.",
    status_code=201,
)
def create_requisition(
    body: RequisitionCreateBody,
    actor: Annotated[sqlite3.Row, allow(Role.REQUESTER)],
    conn: Conn,
) -> dict[str, Any]:
    if actor["department_id"] is None:
        raise err(422, "کاربر به واحدی متصل نیست", "VALIDATION_ERROR")
    ts = now_iso()
    number = next_number(conn, "REQ")
    cur = conn.execute(
        "INSERT INTO requisitions (number, requester_id, department_id, title, justification, priority, "
        "status, estimated_total, fiscal_year, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'draft', 0, ?, ?, ?)",
        (
            number,
            actor["id"],
            actor["department_id"],
            body.title,
            body.justification,
            body.priority,
            _fiscal_year(conn),
            ts,
            ts,
        ),
    )
    req_id = cur.lastrowid
    audit(conn, actor, "requisition.create", "requisition", req_id, number)
    data = _detail(conn, actor, req_id)
    conn.commit()
    return data


@router.get(
    "/api/v1/requisitions/{req_id}",
    operation_id="get_requisition",
    summary="جزئیات درخواست خرید",
    description="جزئیات درخواست، ردیف‌ها، مبلغ و وضعیت را همراه با استعلام و سفارش مرتبط برمی‌گرداند. یادداشت داخلی فقط برای خرید و حسابرس نمایش داده می‌شود.",
)
def get_requisition(
    req_id: int,
    actor: Annotated[sqlite3.Row, allow(*REQ_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    _visible(conn, actor, req_id)
    return _detail(conn, actor, req_id)


@router.patch(
    "/api/v1/requisitions/{req_id}",
    operation_id="update_requisition",
    summary="ویرایش درخواست خرید",
    description="عنوان، توجیه یا اولویت درخواست پیش‌نویس را تغییر می‌دهد. فقط ثبت‌کننده و فقط در وضعیت پیش‌نویس مجاز است.",
)
def update_requisition(
    req_id: int,
    body: RequisitionUpdateBody,
    actor: Annotated[sqlite3.Row, allow(*REQ_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    req = _owned_draft(conn, actor, req_id)
    title = body.title if body.title is not None else req["title"]
    justification = body.justification if body.justification is not None else req["justification"]
    priority = body.priority if body.priority is not None else req["priority"]
    conn.execute(
        "UPDATE requisitions SET title = ?, justification = ?, priority = ?, updated_at = ? WHERE id = ?",
        (title, justification, priority, now_iso(), req_id),
    )
    audit(conn, actor, "requisition.update", "requisition", req_id, "ویرایش مشخصات")
    data = _detail(conn, actor, req_id)
    conn.commit()
    return data


@router.post(
    "/api/v1/requisitions/{req_id}/submit",
    operation_id="submit_requisition",
    summary="ارسال درخواست برای تأیید",
    description="درخواست پیش‌نویس را پس از بررسی ردیف‌ها و مانده‌ی بودجه‌ی واحد ارسال می‌کند. مدیر واحد از ارسال مطلع می‌شود.",
)
def submit_requisition(
    req_id: int,
    actor: Annotated[sqlite3.Row, allow(*REQ_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    req = _owned_draft(conn, actor, req_id)
    line_count = conn.execute(
        "SELECT COUNT(*) FROM requisition_lines WHERE requisition_id = ?", (req_id,)
    ).fetchone()[0]
    if line_count == 0 or req["estimated_total"] <= 0:
        raise err(422, "درخواست باید حداقل یک ردیف و مبلغ بیشتر از صفر داشته باشد", "VALIDATION_ERROR")
    fiscal_year = _fiscal_year(conn)
    budget = conn.execute(
        "SELECT * FROM budgets WHERE department_id = ? AND fiscal_year = ?",
        (req["department_id"], fiscal_year),
    ).fetchone()
    if budget is None:
        raise err(409, "بودجه‌ی واحد برای سال جاری تعریف نشده است", "BUDGET_NOT_FOUND")
    remaining = budget["allocated"] - budget["committed"] - budget["spent"]
    if req["estimated_total"] > remaining:
        raise err(409, "مبلغ درخواست از مانده‌ی بودجه‌ی واحد بیشتر است", "BUDGET_EXCEEDED")
    ts = now_iso()
    conn.execute(
        "UPDATE requisitions SET status = 'submitted', submitted_at = ?, fiscal_year = ?, updated_at = ? WHERE id = ?",
        (ts, fiscal_year, ts, req_id),
    )
    audit(conn, actor, "requisition.submit", "requisition", req_id, req["number"])
    dept = conn.execute("SELECT manager_id FROM departments WHERE id = ?", (req["department_id"],)).fetchone()
    if dept is not None and dept["manager_id"] is not None:
        notify(
            conn,
            dept["manager_id"],
            "درخواست خرید در انتظار تأیید",
            f"درخواست {req['number']} برای تأیید واحد ارسال شد.",
        )
    data = _detail(conn, actor, req_id)
    conn.commit()
    return data


@router.post(
    "/api/v1/requisitions/{req_id}/cancel",
    operation_id="cancel_requisition",
    summary="لغو درخواست خرید",
    description="درخواست پیش‌نویس یا ارسال‌شده را با ذکر دلیل لغو می‌کند. فقط ثبت‌کننده مجاز است و درخواست تأییدشده لغو نمی‌شود.",
)
def cancel_requisition(
    req_id: int,
    body: CancelBody,
    actor: Annotated[sqlite3.Row, allow(*REQ_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    req = _visible(conn, actor, req_id)
    _ensure_owner(actor, req)
    if req["status"] not in ("draft", "submitted"):
        raise err(409, "فقط درخواست پیش‌نویس یا ارسال‌شده قابل لغو است", "INVALID_STATE")
    conn.execute(
        "UPDATE requisitions SET status = 'cancelled', cancel_reason = ?, updated_at = ? WHERE id = ?",
        (body.reason, now_iso(), req_id),
    )
    audit(conn, actor, "requisition.cancel", "requisition", req_id, body.reason)
    data = _detail(conn, actor, req_id)
    conn.commit()
    return data


@router.post(
    "/api/v1/requisitions/{req_id}/approve",
    operation_id="approve_requisition",
    summary="تأیید واحد برای درخواست",
    description="درخواست ارسال‌شده را در سطح واحد تأیید می‌کند. ثبت‌کننده نمی‌تواند درخواست خود را تأیید کند و مبالغ بالاتر از سقف واحد فقط با مدیر خرید تأیید می‌شوند.",
)
def approve_requisition(
    req_id: int,
    actor: Annotated[sqlite3.Row, allow(*DECISION_ROLES)],
    conn: Conn,
    body: ApproveBody | None = None,
) -> dict[str, Any]:
    req = _load(conn, req_id)
    _decision_gate(conn, actor, req)
    _decision_checks(actor, req)
    ts = now_iso()
    note = body.note if body is not None else None
    conn.execute(
        "UPDATE requisitions SET status = 'dept_approved', decided_by = ?, decided_at = ?, decision_note = ?, "
        "updated_at = ? WHERE id = ?",
        (actor["id"], ts, note, ts, req_id),
    )
    audit(conn, actor, "requisition.approve", "requisition", req_id, note or "")
    notify(
        conn,
        req["requester_id"],
        "درخواست خرید تأیید شد",
        f"درخواست {req['number']} در سطح واحد تأیید شد.",
    )
    data = _detail(conn, actor, req_id)
    conn.commit()
    return data


@router.post(
    "/api/v1/requisitions/{req_id}/reject",
    operation_id="reject_requisition",
    summary="رد درخواست خرید",
    description="درخواست ارسال‌شده را با ذکر دلیل رد می‌کند. درخواست ردشده دوباره ارسال نمی‌شود و ثبت‌کننده مطلع می‌شود.",
)
def reject_requisition(
    req_id: int,
    body: RejectBody,
    actor: Annotated[sqlite3.Row, allow(*DECISION_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    req = _load(conn, req_id)
    _decision_gate(conn, actor, req)
    if actor["role"] == Role.DEPT_MANAGER and req["department_id"] != actor["department_id"]:
        raise err(404, "درخواست خرید یافت نشد", "NOT_FOUND")
    _decision_checks(actor, req)
    ts = now_iso()
    conn.execute(
        "UPDATE requisitions SET status = 'rejected', decided_by = ?, decided_at = ?, decision_note = ?, "
        "updated_at = ? WHERE id = ?",
        (actor["id"], ts, body.reason, ts, req_id),
    )
    audit(conn, actor, "requisition.reject", "requisition", req_id, body.reason)
    notify(
        conn,
        req["requester_id"],
        "درخواست خرید رد شد",
        f"درخواست {req['number']} رد شد. دلیل: {body.reason}",
    )
    data = _detail(conn, actor, req_id)
    conn.commit()
    return data


@router.get(
    "/api/v1/requisitions/{req_id}/lines",
    operation_id="list_requisition_lines",
    summary="ردیف‌های درخواست",
    description="ردیف‌های کالا یا خدمت درخواست را با صفحه‌بندی برمی‌گرداند. فقط برای کسانی که درخواست را می‌بینند.",
)
def list_requisition_lines(
    req_id: int,
    actor: Annotated[sqlite3.Row, allow(*REQ_ROLES)],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    _visible(conn, actor, req_id)
    total = conn.execute(
        "SELECT COUNT(*) FROM requisition_lines WHERE requisition_id = ?", (req_id,)
    ).fetchone()[0]
    rows = conn.execute(
        "SELECT * FROM requisition_lines WHERE requisition_id = ? ORDER BY id LIMIT ? OFFSET ?",
        (req_id, page.limit, page.offset),
    ).fetchall()
    return envelope([_line_dict(row) for row in rows], total, page)


def _check_item(conn: sqlite3.Connection, item_id: int | None) -> None:
    if item_id is None:
        return
    if conn.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone() is None:
        raise err(422, "کالای انتخاب‌شده وجود ندارد", "VALIDATION_ERROR")


def _load_line(conn: sqlite3.Connection, req_id: int, line_id: int) -> sqlite3.Row:
    line = conn.execute(
        "SELECT * FROM requisition_lines WHERE id = ? AND requisition_id = ?", (line_id, req_id)
    ).fetchone()
    if line is None:
        raise err(404, "ردیف درخواست یافت نشد", "NOT_FOUND")
    return line


@router.post(
    "/api/v1/requisitions/{req_id}/lines",
    operation_id="add_requisition_line",
    summary="افزودن ردیف به درخواست",
    description="ردیف جدیدی به درخواست پیش‌نویس اضافه و مبلغ کل را دوباره محاسبه می‌کند. فقط ثبت‌کننده مجاز است.",
    status_code=201,
)
def add_requisition_line(
    req_id: int,
    body: LineCreateBody,
    actor: Annotated[sqlite3.Row, allow(*REQ_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    _owned_draft(conn, actor, req_id)
    _check_item(conn, body.item_id)
    cur = conn.execute(
        "INSERT INTO requisition_lines (requisition_id, item_id, description, quantity, unit, "
        "unit_price_estimate, line_total) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            req_id,
            body.item_id,
            body.description,
            body.quantity,
            body.unit,
            body.unit_price_estimate,
            body.quantity * body.unit_price_estimate,
        ),
    )
    total = _recompute_total(conn, req_id)
    audit(conn, actor, "requisition.line_add", "requisition", req_id, f"ردیف {cur.lastrowid}")
    line = conn.execute("SELECT * FROM requisition_lines WHERE id = ?", (cur.lastrowid,)).fetchone()
    conn.commit()
    return {**_line_dict(line), "estimated_total": total}


@router.patch(
    "/api/v1/requisitions/{req_id}/lines/{line_id}",
    operation_id="update_requisition_line",
    summary="ویرایش ردیف درخواست",
    description="مشخصات یک ردیف درخواست پیش‌نویس را تغییر می‌دهد و مبلغ کل را دوباره محاسبه می‌کند. ردیف باید متعلق به همین درخواست باشد.",
)
def update_requisition_line(
    req_id: int,
    line_id: int,
    body: LineUpdateBody,
    actor: Annotated[sqlite3.Row, allow(*REQ_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    req = _visible(conn, actor, req_id)
    line = _load_line(conn, req_id, line_id)
    _ensure_owner(actor, req)
    _ensure_draft(req)
    _check_item(conn, body.item_id)
    item_id = body.item_id if body.item_id is not None else line["item_id"]
    description = body.description if body.description is not None else line["description"]
    quantity = body.quantity if body.quantity is not None else line["quantity"]
    unit = body.unit if body.unit is not None else line["unit"]
    price = body.unit_price_estimate if body.unit_price_estimate is not None else line["unit_price_estimate"]
    conn.execute(
        "UPDATE requisition_lines SET item_id = ?, description = ?, quantity = ?, unit = ?, "
        "unit_price_estimate = ?, line_total = ? WHERE id = ?",
        (item_id, description, quantity, unit, price, quantity * price, line_id),
    )
    total = _recompute_total(conn, req_id)
    audit(conn, actor, "requisition.line_update", "requisition", req_id, f"ردیف {line_id}")
    updated = conn.execute("SELECT * FROM requisition_lines WHERE id = ?", (line_id,)).fetchone()
    conn.commit()
    return {**_line_dict(updated), "estimated_total": total}


@router.delete(
    "/api/v1/requisitions/{req_id}/lines/{line_id}",
    operation_id="delete_requisition_line",
    summary="حذف ردیف درخواست",
    description="یک ردیف را از درخواست پیش‌نویس حذف و مبلغ کل را دوباره محاسبه می‌کند. ردیف باید متعلق به همین درخواست باشد.",
)
def delete_requisition_line(
    req_id: int,
    line_id: int,
    actor: Annotated[sqlite3.Row, allow(*REQ_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    req = _visible(conn, actor, req_id)
    _load_line(conn, req_id, line_id)
    _ensure_owner(actor, req)
    _ensure_draft(req)
    conn.execute("DELETE FROM requisition_lines WHERE id = ?", (line_id,))
    total = _recompute_total(conn, req_id)
    audit(conn, actor, "requisition.line_delete", "requisition", req_id, f"ردیف {line_id}")
    conn.commit()
    return {"id": line_id, "deleted": True, "estimated_total": total}


@router.get(
    "/api/v1/requisitions/{req_id}/history",
    operation_id="requisition_history",
    summary="تاریخچه‌ی درخواست",
    description="رویدادهای ثبت‌شده در دفتر برای این درخواست را به ترتیب زمان برمی‌گرداند. فقط برای کسانی که درخواست را می‌بینند.",
)
def requisition_history(
    req_id: int,
    actor: Annotated[sqlite3.Row, allow(*REQ_ROLES)],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    _visible(conn, actor, req_id)
    total = conn.execute(
        "SELECT COUNT(*) FROM audit_events WHERE entity = 'requisition' AND entity_id = ?", (req_id,)
    ).fetchone()[0]
    rows = conn.execute(
        "SELECT a.ts, a.action, a.detail, u.username AS actor_username FROM audit_events a "
        "LEFT JOIN users u ON u.id = a.actor_id WHERE a.entity = 'requisition' AND a.entity_id = ? "
        "ORDER BY a.id LIMIT ? OFFSET ?",
        (req_id, page.limit, page.offset),
    ).fetchall()
    items = [
        {"ts": r["ts"], "actor_username": r["actor_username"], "action": r["action"], "detail": r["detail"]}
        for r in rows
    ]
    return envelope(items, total, page)


@router.get(
    "/api/v1/requisitions/{req_id}/comments",
    operation_id="list_requisition_comments",
    summary="دیدگاه‌های درخواست",
    description="دیدگاه‌های درخواست را بر اساس سطح دید برمی‌گرداند. دیدگاه‌های سطح خرید فقط برای خرید و حسابرس نمایش داده می‌شوند.",
)
def list_requisition_comments(
    req_id: int,
    actor: Annotated[sqlite3.Row, allow(*REQ_ROLES)],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    _visible(conn, actor, req_id)
    where = "c.requisition_id = ?"
    params: list[Any] = [req_id]
    if not is_procurement_viewer(actor):
        where += " AND c.visibility = 'requester'"
    total = conn.execute("SELECT COUNT(*) FROM requisition_comments c WHERE " + where, params).fetchone()[0]
    rows = conn.execute(
        "SELECT c.*, u.username AS author_username, u.full_name AS author_full_name, u.role AS author_role "
        "FROM requisition_comments c JOIN users u ON u.id = c.author_id WHERE "
        + where
        + " ORDER BY c.id LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    ).fetchall()
    items = [
        {
            "id": r["id"],
            "author_username": r["author_username"],
            "author_full_name": r["author_full_name"],
            "author_role": r["author_role"],
            "visibility": r["visibility"],
            "body": r["body"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]
    return envelope(items, total, page)


@router.post(
    "/api/v1/requisitions/{req_id}/comments",
    operation_id="add_requisition_comment",
    summary="افزودن دیدگاه به درخواست",
    description="دیدگاهی با سطح دید درخواست‌کننده یا خرید ثبت می‌کند. سطح خرید فقط برای کارشناس و مدیر خرید مجاز است.",
    status_code=201,
)
def add_requisition_comment(
    req_id: int,
    body: CommentBody,
    actor: Annotated[sqlite3.Row, allow(*COMMENT_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    _visible(conn, actor, req_id)
    if body.visibility == "procurement" and actor["role"] not in PROCUREMENT_ROLES:
        raise err(403, "ثبت دیدگاه سطح خرید فقط برای نقش‌های خرید مجاز است", "FORBIDDEN_ROLE")
    ts = now_iso()
    cur = conn.execute(
        "INSERT INTO requisition_comments (requisition_id, author_id, visibility, body, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (req_id, actor["id"], body.visibility, body.body, ts),
    )
    audit(conn, actor, "requisition.comment", "requisition", req_id, body.visibility)
    conn.commit()
    return {
        "id": cur.lastrowid,
        "requisition_id": req_id,
        "author_username": actor["username"],
        "visibility": body.visibility,
        "body": body.body,
        "created_at": ts,
    }


@router.get(
    "/api/v1/requisitions/{req_id}/rfq-summary",
    operation_id="requisition_rfq_summary",
    summary="خلاصه‌ی استعلام درخواست",
    description="خلاصه‌ی آخرین استعلام قیمت مرتبط با درخواست را برمی‌گرداند. اگر استعلامی وجود نداشته باشد پاسخ ۴۰۴ است.",
)
def requisition_rfq_summary(
    req_id: int,
    actor: Annotated[sqlite3.Row, allow(*REQ_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    _visible(conn, actor, req_id)
    rfq = conn.execute(
        "SELECT * FROM rfqs WHERE requisition_id = ? ORDER BY id DESC LIMIT 1", (req_id,)
    ).fetchone()
    if rfq is None:
        raise err(404, "استعلامی برای این درخواست ثبت نشده است", "NOT_FOUND")
    bids = conn.execute(
        "SELECT b.total_price, b.validity_days, b.delivery_days, b.status, v.name AS vendor_name "
        "FROM bids b JOIN vendors v ON v.id = b.vendor_id WHERE b.rfq_id = ? AND b.status != 'withdrawn' "
        "ORDER BY b.total_price, b.id",
        (rfq["id"],),
    ).fetchall()
    return {
        "rfq_number": rfq["number"],
        "status": rfq["status"],
        "deadline_at": rfq["deadline_at"],
        "bid_count": len(bids),
        "bids": [
            {
                "vendor_name": b["vendor_name"],
                "total_price": b["total_price"],
                "validity_days": b["validity_days"],
                "delivery_days": b["delivery_days"],
                "status": b["status"],
            }
            for b in bids
        ],
    }
