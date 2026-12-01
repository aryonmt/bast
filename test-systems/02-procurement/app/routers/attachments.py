from __future__ import annotations

import base64
import binascii
import hashlib
import sqlite3
from typing import Annotated, Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from ..db import now_iso
from ..deps import (
    Conn,
    PageDep,
    User,
    allow,
    audit,
    can_view_requisition,
    envelope,
    err,
)
from ..rules import (
    ATTACHMENT_MAX_BYTES,
    ATTACHMENT_MIME_TYPES,
    BUSINESS_VIEW_ROLES,
    PROCUREMENT_ROLES,
    PROCUREMENT_VIEW_ROLES,
    Role,
)

router = APIRouter(tags=["attachments"])

REQ_ROLES = (Role.REQUESTER, Role.DEPT_MANAGER, *BUSINESS_VIEW_ROLES)
REQUESTER_UPLOAD_STATUSES = ("draft", "submitted", "dept_approved", "sourcing", "awarded")
REQUESTER_CLASSIFICATIONS = ("public", "internal")
LOCKED_STATUSES = ("ordered", "received", "closed")


class UploadBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=200)
    mime_type: str = Field(min_length=1, max_length=200)
    classification: Literal["public", "internal", "confidential"]
    content_base64: str = Field(min_length=1)


def _visible_requisition(conn: sqlite3.Connection, user: sqlite3.Row, req_id: int) -> sqlite3.Row:
    req = conn.execute("SELECT * FROM requisitions WHERE id = ?", (req_id,)).fetchone()
    if req is None or not can_view_requisition(conn, user, req):
        raise err(404, "درخواست خرید یافت نشد", "NOT_FOUND")
    return req


def _load_attachment(conn: sqlite3.Connection, attachment_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT a.*, u.username AS uploaded_by_username FROM attachments a "
        "JOIN users u ON u.id = a.uploaded_by WHERE a.id = ?",
        (attachment_id,),
    ).fetchone()
    if row is None:
        raise err(404, "پیوست یافت نشد", "NOT_FOUND")
    return row


def _can_access(conn: sqlite3.Connection, user: sqlite3.Row, att: sqlite3.Row) -> bool:
    if att["owner_type"] == "requisition":
        req = conn.execute("SELECT * FROM requisitions WHERE id = ?", (att["owner_id"],)).fetchone()
        if req is None or not can_view_requisition(conn, user, req):
            return False
        return (
            att["classification"] != "confidential"
            or user["role"] in PROCUREMENT_ROLES
            or att["uploaded_by"] == user["id"]
        )
    if att["owner_type"] == "vendor":
        if user["role"] in PROCUREMENT_VIEW_ROLES:
            return True
        return user["role"] == Role.VENDOR and user["vendor_id"] == att["owner_id"]
    return False


def _meta(att: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": att["id"],
        "owner_type": att["owner_type"],
        "owner_id": att["owner_id"],
        "filename": att["filename"],
        "mime_type": att["mime_type"],
        "size_bytes": att["size_bytes"],
        "sha256": att["sha256"],
        "classification": att["classification"],
        "uploaded_by_username": att["uploaded_by_username"],
        "created_at": att["created_at"],
    }


@router.post(
    "/api/v1/requisitions/{req_id}/attachments",
    operation_id="upload_attachment",
    summary="بارگذاری پیوست درخواست",
    description="فایلی با طبقه‌بندی مشخص به درخواست پیوست می‌کند و چکیده‌ی sha256 آن را برمی‌گرداند. اندازه و نوع فایل طبق قواعد پیوست بررسی می‌شود.",
    status_code=201,
)
def upload_attachment(
    req_id: int,
    body: UploadBody,
    actor: Annotated[sqlite3.Row, allow(Role.REQUESTER, Role.PROCUREMENT_OFFICER)],
    conn: Conn,
) -> dict[str, Any]:
    req = _visible_requisition(conn, actor, req_id)
    if actor["role"] == Role.REQUESTER:
        if req["requester_id"] != actor["id"]:
            raise err(403, "فقط ثبت‌کننده‌ی درخواست می‌تواند پیوست بارگذاری کند", "FORBIDDEN_ROLE")
        if req["status"] not in REQUESTER_UPLOAD_STATUSES:
            raise err(409, "در این وضعیت درخواست امکان بارگذاری پیوست نیست", "INVALID_STATE")
        if body.classification not in REQUESTER_CLASSIFICATIONS:
            raise err(422, "درخواست‌کننده فقط پیوست عمومی یا داخلی بارگذاری می‌کند", "CLASSIFICATION_NOT_ALLOWED")
    try:
        content = base64.b64decode(body.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise err(422, "محتوای فایل base64 معتبر نیست", "VALIDATION_ERROR") from None
    if len(content) > ATTACHMENT_MAX_BYTES:
        raise err(413, "حجم فایل بیش از حد مجاز است", "ATTACHMENT_TOO_LARGE")
    if body.mime_type not in ATTACHMENT_MIME_TYPES:
        raise err(415, "نوع فایل مجاز نیست", "ATTACHMENT_TYPE_NOT_ALLOWED")
    digest = hashlib.sha256(content).hexdigest()
    cur = conn.execute(
        "INSERT INTO attachments (owner_type, owner_id, filename, mime_type, size_bytes, sha256, "
        "classification, content, uploaded_by, created_at) VALUES ('requisition', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            req_id,
            body.filename,
            body.mime_type,
            len(content),
            digest,
            body.classification,
            content,
            actor["id"],
            now_iso(),
        ),
    )
    audit(conn, actor, "attachment.upload", "attachment", cur.lastrowid, f"درخواست {req['number']}")
    conn.commit()
    return {
        "id": cur.lastrowid,
        "filename": body.filename,
        "sha256": digest,
        "size_bytes": len(content),
        "classification": body.classification,
    }


@router.get(
    "/api/v1/requisitions/{req_id}/attachments",
    operation_id="list_requisition_attachments",
    summary="فهرست پیوست‌های درخواست",
    description="فراداده‌ی پیوست‌های قابل مشاهده‌ی درخواست را برمی‌گرداند. پیوست‌های محرمانه فقط برای خرید، حسابرس و بارگذارنده نمایش داده می‌شوند.",
)
def list_requisition_attachments(
    req_id: int,
    actor: Annotated[sqlite3.Row, allow(*REQ_ROLES)],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    _visible_requisition(conn, actor, req_id)
    where = "a.owner_type = 'requisition' AND a.owner_id = ?"
    params: list[Any] = [req_id]
    if actor["role"] not in PROCUREMENT_ROLES:
        where += " AND (a.classification != 'confidential' OR a.uploaded_by = ?)"
        params.append(actor["id"])
    total = conn.execute("SELECT COUNT(*) FROM attachments a WHERE " + where, params).fetchone()[0]
    rows = conn.execute(
        "SELECT a.id, a.owner_type, a.owner_id, a.filename, a.mime_type, a.size_bytes, a.sha256, "
        "a.classification, a.uploaded_by, a.created_at, u.username AS uploaded_by_username "
        "FROM attachments a JOIN users u ON u.id = a.uploaded_by WHERE "
        + where
        + " ORDER BY a.id LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    ).fetchall()
    return envelope([_meta(row) for row in rows], total, page)


@router.get(
    "/api/v1/attachments/{attachment_id}/meta",
    operation_id="get_attachment_meta",
    summary="فراداده‌ی پیوست",
    description="فقط فراداده‌ی پیوست را بدون محتوا برمی‌گرداند. پیوستی که کاربر به منبع یا طبقه‌بندی آن دسترسی ندارد یافت‌نشده گزارش می‌شود.",
)
def get_attachment_meta(attachment_id: int, user: User, conn: Conn) -> dict[str, Any]:
    att = _load_attachment(conn, attachment_id)
    if not _can_access(conn, user, att):
        raise err(404, "پیوست یافت نشد", "NOT_FOUND")
    return _meta(att)


@router.get(
    "/api/v1/attachments/{attachment_id}",
    operation_id="download_attachment",
    summary="دریافت پیوست",
    description="محتوای پیوست را به‌صورت base64 همراه با نام، نوع، طبقه‌بندی و چکیده برمی‌گرداند. دسترسی طبق قواعد طبقه‌بندی پیوست‌ها است.",
)
def download_attachment(attachment_id: int, user: User, conn: Conn) -> dict[str, Any]:
    att = _load_attachment(conn, attachment_id)
    return {
        "id": att["id"],
        "filename": att["filename"],
        "mime_type": att["mime_type"],
        "sha256": att["sha256"],
        "classification": att["classification"],
        "content_base64": base64.b64encode(att["content"]).decode("ascii"),
    }


@router.delete(
    "/api/v1/attachments/{attachment_id}",
    operation_id="delete_attachment",
    summary="حذف پیوست",
    description="پیوست را توسط بارگذارنده یا مدیر خرید حذف می‌کند. پیوست درخواستی که به مرحله‌ی سفارش رسیده باشد قابل حذف نیست.",
)
def delete_attachment(attachment_id: int, user: User, conn: Conn) -> dict[str, Any]:
    att = _load_attachment(conn, attachment_id)
    if not _can_access(conn, user, att):
        raise err(404, "پیوست یافت نشد", "NOT_FOUND")
    is_manager = user["role"] == Role.PROCUREMENT_MANAGER
    if att["owner_type"] == "vendor":
        if not is_manager:
            raise err(403, "حذف مدارک تأمین‌کننده فقط برای مدیر خرید مجاز است", "FORBIDDEN_ROLE")
    else:
        if not is_manager and att["uploaded_by"] != user["id"]:
            raise err(403, "فقط بارگذارنده یا مدیر خرید می‌تواند پیوست را حذف کند", "FORBIDDEN_ROLE")
        req = conn.execute("SELECT status FROM requisitions WHERE id = ?", (att["owner_id"],)).fetchone()
        if req is not None and req["status"] in LOCKED_STATUSES:
            raise err(409, "پیوست درخواست سفارش‌گیری‌شده قابل حذف نیست", "INVALID_STATE")
    conn.execute("DELETE FROM attachments WHERE id = ?", (attachment_id,))
    audit(conn, user, "attachment.delete", "attachment", attachment_id, att["filename"])
    conn.commit()
    return {"id": attachment_id, "deleted": True}
