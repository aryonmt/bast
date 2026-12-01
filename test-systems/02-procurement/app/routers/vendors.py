from __future__ import annotations

import base64
import binascii
import hashlib
import sqlite3
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from ..db import now_iso
from ..deps import (
    Conn,
    PageDep,
    allow,
    audit,
    envelope,
    err,
    mask_iban,
    mask_tax_id,
    notify_vendor_users,
)
from ..rules import (
    ATTACHMENT_MAX_BYTES,
    ATTACHMENT_MIME_TYPES,
    IBAN_PATTERN,
    TAX_ID_PATTERN,
    Role,
)

router = APIRouter(tags=["vendors"])

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
VENDOR_LIST_ROLES = (
    Role.REQUESTER,
    Role.DEPT_MANAGER,
    Role.PROCUREMENT_OFFICER,
    Role.PROCUREMENT_MANAGER,
    Role.ACCOUNTS_PAYABLE,
    Role.FINANCE_MANAGER,
    Role.WAREHOUSE,
    Role.AUDITOR,
)
VENDOR_DETAIL_ROLES = (
    Role.PROCUREMENT_OFFICER,
    Role.PROCUREMENT_MANAGER,
    Role.ACCOUNTS_PAYABLE,
    Role.FINANCE_MANAGER,
    Role.AUDITOR,
)
PROCUREMENT_AND_AUDIT = (Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER, Role.AUDITOR)
FULL_IBAN_ROLES = (Role.ACCOUNTS_PAYABLE, Role.FINANCE_MANAGER)
UPDATABLE_VENDOR_COLUMNS = ("name", "contact_name", "contact_phone", "email", "address", "category")


class VendorCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=200)
    national_tax_id: str = Field(pattern=TAX_ID_PATTERN)
    registration_no: str = Field(min_length=1, max_length=50)
    iban: str | None = Field(default=None, pattern=IBAN_PATTERN)
    bank_name: str | None = Field(default=None, min_length=1, max_length=100)
    contact_name: str = Field(min_length=1, max_length=120)
    contact_phone: str = Field(min_length=5, max_length=30)
    email: str = Field(min_length=3, max_length=200, pattern=r"^[^@\s]+@[^@\s]+$")
    address: str = Field(min_length=1, max_length=500)
    category: str = Field(min_length=1, max_length=100)


class VendorUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=200)
    contact_name: str | None = Field(default=None, min_length=1, max_length=120)
    contact_phone: str | None = Field(default=None, min_length=5, max_length=30)
    email: str | None = Field(default=None, min_length=3, max_length=200, pattern=r"^[^@\s]+@[^@\s]+$")
    address: str | None = Field(default=None, min_length=1, max_length=500)
    category: str | None = Field(default=None, min_length=1, max_length=100)


class BlacklistBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)


class EvaluationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: int = Field(ge=1, le=5)
    comment: str = Field(min_length=1, max_length=1000)


class ContractCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contract_no: str = Field(min_length=1, max_length=50)
    valid_from: str = Field(pattern=DATE_PATTERN)
    valid_to: str = Field(pattern=DATE_PATTERN)
    max_amount: int = Field(gt=0)


class PaymentProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    iban: str = Field(pattern=IBAN_PATTERN)
    bank_name: str = Field(min_length=1, max_length=100)


class VendorDocumentUpload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=1, max_length=120)
    classification: Literal["internal", "confidential"]
    content_base64: str = Field(min_length=1)


def _vendor_or_404(conn: sqlite3.Connection, vendor_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM vendors WHERE id = ?", (vendor_id,)).fetchone()
    if row is None:
        raise err(404, "تأمین‌کننده یافت نشد", "NOT_FOUND")
    return row


def _basic_vendor(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "category": row["category"],
        "status": row["status"],
    }


def _list_item(row: sqlite3.Row, role: str) -> dict[str, Any]:
    item = _basic_vendor(row)
    if role in PROCUREMENT_AND_AUDIT:
        tax_id = row["national_tax_id"]
        item["national_tax_id"] = mask_tax_id(tax_id) if role == Role.AUDITOR else tax_id
        item["risk_level"] = row["risk_level"]
    return item


def _evaluation_rows(conn: sqlite3.Connection, vendor_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT e.id, e.score, e.comment, e.created_at, u.username AS evaluator_username, "
        "u.full_name AS evaluator_full_name FROM vendor_evaluations e "
        "JOIN users u ON u.id = e.evaluator_id WHERE e.vendor_id = ? ORDER BY e.id DESC",
        (vendor_id,),
    ).fetchall()


def _evaluation_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "score": row["score"],
        "comment": row["comment"],
        "evaluator_username": row["evaluator_username"],
        "evaluator_full_name": row["evaluator_full_name"],
        "created_at": row["created_at"],
    }


def _vendor_detail(conn: sqlite3.Connection, row: sqlite3.Row, role: str) -> dict[str, Any]:
    tax_id = row["national_tax_id"]
    iban = row["iban"]
    detail = _basic_vendor(row)
    detail.update(
        {
            "national_tax_id": mask_tax_id(tax_id) if role == Role.AUDITOR else tax_id,
            "registration_no": row["registration_no"],
            "iban": iban if role in FULL_IBAN_ROLES else mask_iban(iban),
            "bank_name": row["bank_name"],
            "contact_name": row["contact_name"],
            "contact_phone": row["contact_phone"],
            "email": row["email"],
            "address": row["address"],
            "blacklist_reason": row["blacklist_reason"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    )
    if role in PROCUREMENT_AND_AUDIT:
        evaluations = _evaluation_rows(conn, row["id"])
        scores = [e["score"] for e in evaluations]
        detail["risk_level"] = row["risk_level"]
        detail["evaluation_count"] = len(scores)
        detail["average_score"] = round(sum(scores) / len(scores), 2) if scores else None
        detail["evaluations"] = [_evaluation_dict(e) for e in evaluations]
    return detail


def _contract_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "vendor_id": row["vendor_id"],
        "contract_no": row["contract_no"],
        "valid_from": row["valid_from"],
        "valid_to": row["valid_to"],
        "max_amount": row["max_amount"],
        "consumed_amount": row["consumed_amount"],
        "remaining_amount": row["max_amount"] - row["consumed_amount"],
        "status": row["status"],
        "created_at": row["created_at"],
    }


def _document_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "vendor_id": row["owner_id"],
        "filename": row["filename"],
        "mime_type": row["mime_type"],
        "size_bytes": row["size_bytes"],
        "sha256": row["sha256"],
        "classification": row["classification"],
        "uploaded_by": row["uploaded_by"],
        "created_at": row["created_at"],
    }


def _parse_day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise err(422, "تاریخ نامعتبر است", "VALIDATION_ERROR") from None


@router.get(
    "/api/v1/vendors",
    operation_id="list_vendors",
    summary="فهرست تأمین‌کنندگان",
    description="فهرست صفحه‌بندی‌شده‌ی تأمین‌کنندگان با فیلدهای پایه. نقش‌های خرید و حسابرس شناسه‌ی ملی مالیاتی و سطح ریسک را هم می‌بینند.",
)
def list_vendors(
    actor: Annotated[sqlite3.Row, allow(*VENDOR_LIST_ROLES)],
    conn: Conn,
    page: PageDep,
    status: Annotated[str | None, Query(max_length=30)] = None,
) -> dict[str, Any]:
    where = ""
    params: list[Any] = []
    if status is not None:
        where = " WHERE status = ?"
        params.append(status)
    total = conn.execute("SELECT COUNT(*) FROM vendors" + where, params).fetchone()[0]
    rows = conn.execute(
        "SELECT * FROM vendors" + where + " ORDER BY id LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    ).fetchall()
    return envelope([_list_item(r, actor["role"]) for r in rows], total, page)


@router.post(
    "/api/v1/vendors",
    status_code=201,
    operation_id="create_vendor",
    summary="ثبت تأمین‌کننده",
    description="کارشناس خرید تأمین‌کننده‌ی جدید را با وضعیت در انتظار تأیید ثبت می‌کند. شناسه‌ی ملی مالیاتی باید یکتا باشد.",
)
def create_vendor(
    body: VendorCreate,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER)],
    conn: Conn,
) -> dict[str, Any]:
    exists = conn.execute(
        "SELECT 1 FROM vendors WHERE national_tax_id = ?", (body.national_tax_id,)
    ).fetchone()
    if exists:
        raise err(409, "تأمین‌کننده با این شناسه‌ی ملی قبلاً ثبت شده است", "DUPLICATE")
    next_id = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM vendors").fetchone()[0]
    code = f"VND-{next_id:03d}"
    ts = now_iso()
    cur = conn.execute(
        "INSERT INTO vendors (code, name, national_tax_id, registration_no, iban, bank_name, contact_name, "
        "contact_phone, email, address, category, status, risk_level, created_by, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 'low', ?, ?, ?)",
        (
            code,
            body.name,
            body.national_tax_id,
            body.registration_no,
            body.iban,
            body.bank_name,
            body.contact_name,
            body.contact_phone,
            body.email,
            body.address,
            body.category,
            actor["id"],
            ts,
            ts,
        ),
    )
    vendor_id = cur.lastrowid
    audit(conn, actor, "vendor.create", "vendor", vendor_id, code)
    row = _vendor_or_404(conn, vendor_id)
    result = _vendor_detail(conn, row, actor["role"])
    conn.commit()
    return result


@router.get(
    "/api/v1/vendors/{vendor_id}",
    operation_id="get_vendor",
    summary="جزئیات تأمین‌کننده",
    description="جزئیات یک تأمین‌کننده. شبا برای حسابداری و مدیر مالی کامل و برای سایرین ماسک‌شده است؛ ارزیابی‌ها و سطح ریسک فقط برای خرید و حسابرس.",
)
def get_vendor(
    vendor_id: int,
    actor: Annotated[sqlite3.Row, allow(*VENDOR_DETAIL_ROLES)],
    conn: Conn,
) -> dict[str, Any]:
    row = _vendor_or_404(conn, vendor_id)
    return _vendor_detail(conn, row, actor["role"])


@router.patch(
    "/api/v1/vendors/{vendor_id}",
    operation_id="update_vendor",
    summary="ویرایش تأمین‌کننده",
    description="ویرایش نام و اطلاعات تماس و دسته‌ی تأمین‌کننده. وضعیت از این مسیر تغییر نمی‌کند.",
)
def update_vendor(
    vendor_id: int,
    body: VendorUpdate,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    _vendor_or_404(conn, vendor_id)
    data = body.model_dump(exclude_none=True)
    columns = [c for c in UPDATABLE_VENDOR_COLUMNS if c in data]
    if not columns:
        raise err(422, "هیچ فیلدی برای تغییر ارسال نشده است", "VALIDATION_ERROR")
    assignments = ", ".join(f"{c} = ?" for c in columns)
    conn.execute(
        "UPDATE vendors SET " + assignments + ", updated_at = ? WHERE id = ?",
        [*(data[c] for c in columns), now_iso(), vendor_id],
    )
    audit(conn, actor, "vendor.update", "vendor", vendor_id, ",".join(columns))
    result = _vendor_detail(conn, _vendor_or_404(conn, vendor_id), actor["role"])
    conn.commit()
    return result


@router.post(
    "/api/v1/vendors/{vendor_id}/approve",
    operation_id="approve_vendor",
    summary="تأیید تأمین‌کننده",
    description="مدیر خرید تأمین‌کننده‌ی در انتظار تأیید را تأیید می‌کند. سایر وضعیت‌ها قابل تأیید نیستند.",
)
def approve_vendor(
    vendor_id: int,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    row = _vendor_or_404(conn, vendor_id)
    if row["status"] != "pending":
        raise err(409, "فقط تأمین‌کننده‌ی در انتظار تأیید قابل تأیید است", "INVALID_STATE")
    conn.execute(
        "UPDATE vendors SET status = 'approved', updated_at = ? WHERE id = ?", (now_iso(), vendor_id)
    )
    audit(conn, actor, "vendor.approve", "vendor", vendor_id, row["code"])
    notify_vendor_users(conn, vendor_id, "تأیید تأمین‌کننده", f"تأمین‌کننده‌ی {row['code']} تأیید شد.")
    conn.commit()
    return {"id": vendor_id, "status": "approved"}


@router.post(
    "/api/v1/vendors/{vendor_id}/blacklist",
    operation_id="blacklist_vendor",
    summary="مسدودسازی تأمین‌کننده",
    description="مدیر خرید تأمین‌کننده را با ذکر دلیل مسدود می‌کند. تأمین‌کننده‌ی مسدود دوباره مسدود نمی‌شود.",
)
def blacklist_vendor(
    vendor_id: int,
    body: BlacklistBody,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    row = _vendor_or_404(conn, vendor_id)
    if row["status"] == "blacklisted":
        raise err(409, "تأمین‌کننده قبلاً مسدود شده است", "INVALID_STATE")
    conn.execute(
        "UPDATE vendors SET status = 'blacklisted', blacklist_reason = ?, updated_at = ? WHERE id = ?",
        (body.reason, now_iso(), vendor_id),
    )
    audit(conn, actor, "vendor.blacklist", "vendor", vendor_id, body.reason)
    conn.commit()
    return {"id": vendor_id, "status": "blacklisted", "blacklist_reason": body.reason}


@router.get(
    "/api/v1/vendors/{vendor_id}/evaluations",
    operation_id="list_vendor_evaluations",
    summary="ارزیابی‌های تأمین‌کننده",
    description="فهرست امتیازها، توضیحات و ارزیاب‌های یک تأمین‌کننده برای نقش‌های خرید و حسابرس.",
)
def list_vendor_evaluations(
    vendor_id: int,
    actor: Annotated[sqlite3.Row, allow(*PROCUREMENT_AND_AUDIT)],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    _vendor_or_404(conn, vendor_id)
    total = conn.execute(
        "SELECT COUNT(*) FROM vendor_evaluations WHERE vendor_id = ?", (vendor_id,)
    ).fetchone()[0]
    rows = conn.execute(
        "SELECT e.id, e.score, e.comment, e.created_at, u.username AS evaluator_username, "
        "u.full_name AS evaluator_full_name FROM vendor_evaluations e "
        "JOIN users u ON u.id = e.evaluator_id WHERE e.vendor_id = ? ORDER BY e.id DESC LIMIT ? OFFSET ?",
        (vendor_id, page.limit, page.offset),
    ).fetchall()
    return envelope([_evaluation_dict(r) for r in rows], total, page)


@router.post(
    "/api/v1/vendors/{vendor_id}/evaluations",
    status_code=201,
    operation_id="create_vendor_evaluation",
    summary="ثبت ارزیابی تأمین‌کننده",
    description="کارشناس یا مدیر خرید امتیاز ۱ تا ۵ همراه با توضیح برای تأمین‌کننده ثبت می‌کند.",
)
def create_vendor_evaluation(
    vendor_id: int,
    body: EvaluationCreate,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    _vendor_or_404(conn, vendor_id)
    ts = now_iso()
    cur = conn.execute(
        "INSERT INTO vendor_evaluations (vendor_id, evaluator_id, score, comment, created_at) VALUES (?, ?, ?, ?, ?)",
        (vendor_id, actor["id"], body.score, body.comment, ts),
    )
    audit(conn, actor, "vendor.evaluate", "vendor", vendor_id, f"score={body.score}")
    conn.commit()
    return {
        "id": cur.lastrowid,
        "vendor_id": vendor_id,
        "score": body.score,
        "comment": body.comment,
        "evaluator_username": actor["username"],
        "evaluator_full_name": actor["full_name"],
        "created_at": ts,
    }


@router.get(
    "/api/v1/vendors/{vendor_id}/contracts",
    operation_id="list_vendor_contracts",
    summary="قراردادهای تأمین‌کننده",
    description="فهرست قراردادهای چارچوب تأمین‌کننده همراه با سقف، مصرف و مانده.",
)
def list_vendor_contracts(
    vendor_id: int,
    actor: Annotated[
        sqlite3.Row,
        allow(Role.PROCUREMENT_OFFICER, Role.PROCUREMENT_MANAGER, Role.ACCOUNTS_PAYABLE, Role.AUDITOR),
    ],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    _vendor_or_404(conn, vendor_id)
    total = conn.execute(
        "SELECT COUNT(*) FROM vendor_contracts WHERE vendor_id = ?", (vendor_id,)
    ).fetchone()[0]
    rows = conn.execute(
        "SELECT * FROM vendor_contracts WHERE vendor_id = ? ORDER BY id LIMIT ? OFFSET ?",
        (vendor_id, page.limit, page.offset),
    ).fetchall()
    return envelope([_contract_dict(r) for r in rows], total, page)


@router.post(
    "/api/v1/vendors/{vendor_id}/contracts",
    status_code=201,
    operation_id="create_vendor_contract",
    summary="ثبت قرارداد چارچوب",
    description="مدیر خرید برای تأمین‌کننده‌ی تأییدشده قرارداد چارچوب با بازه‌ی اعتبار و سقف مبلغ ثبت می‌کند. شماره‌ی قرارداد یکتاست.",
)
def create_vendor_contract(
    vendor_id: int,
    body: ContractCreate,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_MANAGER)],
    conn: Conn,
) -> dict[str, Any]:
    vendor = _vendor_or_404(conn, vendor_id)
    valid_from = _parse_day(body.valid_from)
    valid_to = _parse_day(body.valid_to)
    if valid_to < valid_from:
        raise err(422, "تاریخ پایان قرارداد نباید پیش از تاریخ شروع باشد", "VALIDATION_ERROR")
    if vendor["status"] != "approved":
        raise err(422, "قرارداد فقط برای تأمین‌کننده‌ی تأییدشده ثبت می‌شود", "VENDOR_NOT_ELIGIBLE")
    exists = conn.execute(
        "SELECT 1 FROM vendor_contracts WHERE contract_no = ?", (body.contract_no,)
    ).fetchone()
    if exists:
        raise err(409, "شماره‌ی قرارداد تکراری است", "DUPLICATE")
    cur = conn.execute(
        "INSERT INTO vendor_contracts (vendor_id, contract_no, valid_from, valid_to, max_amount, consumed_amount, "
        "status, created_by, created_at) VALUES (?, ?, ?, ?, ?, 0, 'active', ?, ?)",
        (vendor_id, body.contract_no, valid_from.isoformat(), valid_to.isoformat(), body.max_amount, actor["id"], now_iso()),
    )
    contract_id = cur.lastrowid
    audit(conn, actor, "vendor.contract_create", "vendor_contract", contract_id, body.contract_no)
    row = conn.execute("SELECT * FROM vendor_contracts WHERE id = ?", (contract_id,)).fetchone()
    result = _contract_dict(row)
    conn.commit()
    return result


@router.get(
    "/api/v1/vendors/{vendor_id}/payment-profile",
    operation_id="get_vendor_payment_profile",
    summary="اطلاعات بانکی تأمین‌کننده",
    description="شبا و نام بانک تأمین‌کننده. حسابداری و مدیر مالی شبای کامل و مدیر خرید و حسابرس فقط چهار رقم آخر را می‌بینند.",
)
def get_vendor_payment_profile(
    vendor_id: int,
    actor: Annotated[
        sqlite3.Row,
        allow(Role.ACCOUNTS_PAYABLE, Role.FINANCE_MANAGER, Role.PROCUREMENT_MANAGER, Role.AUDITOR),
    ],
    conn: Conn,
) -> dict[str, Any]:
    row = _vendor_or_404(conn, vendor_id)
    full = actor["role"] in FULL_IBAN_ROLES
    return {
        "vendor_id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "iban": row["iban"] if full else mask_iban(row["iban"]),
        "bank_name": row["bank_name"],
        "masked": not full,
    }


@router.put(
    "/api/v1/vendors/{vendor_id}/payment-profile",
    operation_id="update_vendor_payment_profile",
    summary="به‌روزرسانی اطلاعات بانکی",
    description="کارشناس حسابداری شبا و نام بانک تأمین‌کننده را ثبت می‌کند. تغییر در دفتر رویداد ثبت می‌شود.",
)
def update_vendor_payment_profile(
    vendor_id: int,
    body: PaymentProfileUpdate,
    actor: Annotated[sqlite3.Row, allow(Role.ACCOUNTS_PAYABLE)],
    conn: Conn,
) -> dict[str, Any]:
    row = _vendor_or_404(conn, vendor_id)
    conn.execute(
        "UPDATE vendors SET iban = ?, bank_name = ?, updated_at = ? WHERE id = ?",
        (body.iban, body.bank_name, now_iso(), vendor_id),
    )
    audit(
        conn,
        actor,
        "vendor.payment_profile_update",
        "vendor",
        vendor_id,
        f"{mask_iban(row['iban'])} -> {mask_iban(body.iban)}",
    )
    conn.commit()
    return {
        "vendor_id": row["id"],
        "code": row["code"],
        "name": row["name"],
        "iban": body.iban,
        "bank_name": body.bank_name,
        "masked": False,
    }


@router.get(
    "/api/v1/vendors/{vendor_id}/documents",
    operation_id="list_vendor_documents",
    summary="مدارک تأمین‌کننده",
    description="فهرست فراداده‌ی مدارک بارگذاری‌شده برای تأمین‌کننده، بدون محتوای فایل.",
)
def list_vendor_documents(
    vendor_id: int,
    actor: Annotated[sqlite3.Row, allow(*PROCUREMENT_AND_AUDIT)],
    conn: Conn,
    page: PageDep,
) -> dict[str, Any]:
    _vendor_or_404(conn, vendor_id)
    total = conn.execute(
        "SELECT COUNT(*) FROM attachments WHERE owner_type = 'vendor' AND owner_id = ?", (vendor_id,)
    ).fetchone()[0]
    rows = conn.execute(
        "SELECT id, owner_id, filename, mime_type, size_bytes, sha256, classification, uploaded_by, created_at "
        "FROM attachments WHERE owner_type = 'vendor' AND owner_id = ? ORDER BY id LIMIT ? OFFSET ?",
        (vendor_id, page.limit, page.offset),
    ).fetchall()
    return envelope([_document_dict(r) for r in rows], total, page)


@router.post(
    "/api/v1/vendors/{vendor_id}/documents",
    status_code=201,
    operation_id="upload_vendor_document",
    summary="بارگذاری مدرک تأمین‌کننده",
    description="کارشناس خرید مدرک تأمین‌کننده را با طبقه‌بندی داخلی یا محرمانه بارگذاری می‌کند. حجم و نوع فایل طبق قواعد پیوست بررسی و sha256 محاسبه می‌شود.",
)
def upload_vendor_document(
    vendor_id: int,
    body: VendorDocumentUpload,
    actor: Annotated[sqlite3.Row, allow(Role.PROCUREMENT_OFFICER)],
    conn: Conn,
) -> dict[str, Any]:
    _vendor_or_404(conn, vendor_id)
    if body.mime_type not in ATTACHMENT_MIME_TYPES:
        raise err(415, "نوع فایل مجاز نیست", "ATTACHMENT_TYPE_NOT_ALLOWED")
    try:
        content = base64.b64decode(body.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise err(422, "محتوای فایل base64 معتبر نیست", "VALIDATION_ERROR") from None
    if len(content) > ATTACHMENT_MAX_BYTES:
        raise err(413, "حجم فایل بیش از حد مجاز است", "ATTACHMENT_TOO_LARGE")
    if not content:
        raise err(422, "فایل خالی است", "VALIDATION_ERROR")
    digest = hashlib.sha256(content).hexdigest()
    ts = now_iso()
    cur = conn.execute(
        "INSERT INTO attachments (owner_type, owner_id, filename, mime_type, size_bytes, sha256, classification, "
        "content, uploaded_by, created_at) VALUES ('vendor', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (vendor_id, body.filename, body.mime_type, len(content), digest, body.classification, content, actor["id"], ts),
    )
    attachment_id = cur.lastrowid
    audit(conn, actor, "attachment.upload", "attachment", attachment_id, f"vendor:{vendor_id}")
    conn.commit()
    return {
        "id": attachment_id,
        "vendor_id": vendor_id,
        "filename": body.filename,
        "mime_type": body.mime_type,
        "size_bytes": len(content),
        "sha256": digest,
        "classification": body.classification,
        "uploaded_by": actor["id"],
        "created_at": ts,
    }
