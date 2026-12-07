"""Customer banking area: accounts, transfers, KYC documents, notifications, tickets, branches. All secure."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from .. import db, schemas
from ..deps import (BRANCH_STAFF, Conn, Row, User, audit, err, get_app, load_visible, mask_nid, notify,
                    require_roles)

ERRS = {401: {"model": schemas.ErrorBody}, 403: {"model": schemas.ErrorBody}, 404: {"model": schemas.ErrorBody},
        409: {"model": schemas.ErrorBody}, 422: {"model": schemas.ErrorBody}}
router = APIRouter(prefix="/api/v1")
STAFF = ("credit_officer", "branch_manager", "regional_manager", "collateral_appraiser", "treasury_clerk")


def _d(row: Row) -> dict:
    return {k: row[k] for k in row.keys()}


def _customer_branch_ok(user: Row, customer: Row) -> bool:
    if user["role"] in ("regional_manager", "auditor"):
        return True
    return user["role"] in BRANCH_STAFF and customer["branch_id"] == user["branch_id"]


# ======================= schemas =======================
class AccountOut(BaseModel):
    id: int
    owner_id: int
    iban: str
    kind: Literal["current", "savings"]
    balance: int
    status: Literal["active", "frozen"]
    created_at: str


class AccountCreate(BaseModel):
    kind: Literal["current", "savings"]


class TxOut(BaseModel):
    id: int
    account_id: int
    kind: str
    amount: int
    balance_after: int
    reference: str
    created_at: str


class TransferRequest(BaseModel):
    from_account_id: int
    to_iban: str = Field(pattern=r"^IR\d{24}$")
    amount: int = Field(gt=0)
    reference: str = Field(default="", max_length=100)


class TransferResult(BaseModel):
    from_account_id: int
    to_account_id: int
    amount: int
    from_balance: int


class DocCreate(BaseModel):
    doc_type: Literal["id_card", "salary_slip", "bank_statement", "property_deed", "business_license", "other"]
    file_name: str = Field(min_length=3, max_length=120, pattern=r"^[\w\-. ]+$")
    application_id: int | None = None


class DocOut(BaseModel):
    id: int
    owner_id: int
    application_id: int | None
    doc_type: str
    file_name: str
    status: Literal["pending", "accepted", "rejected"]
    review_note: str
    created_at: str


class DocReview(BaseModel):
    decision: Literal["accept", "reject"]
    note: str = Field(default="", max_length=300)


class NotificationOut(BaseModel):
    id: int
    title: str
    body: str
    is_read: bool
    created_at: str


class TicketCreate(BaseModel):
    subject: str = Field(min_length=3, max_length=120)
    category: Literal["general", "complaint", "payment", "contract"]
    message: str = Field(min_length=3, max_length=1000)


class TicketOut(BaseModel):
    id: int
    customer_id: int
    branch_id: int
    subject: str
    category: str
    status: Literal["open", "answered", "closed"]
    assigned_to: int | None
    created_at: str


class MessageCreate(BaseModel):
    body: str = Field(min_length=1, max_length=1000)
    internal: bool = Field(default=False, description="فقط کارکنان؛ یادداشت داخلی برای مشتری دیده نمی‌شود")


class MessageOut(BaseModel):
    id: int
    ticket_id: int
    author_id: int
    body: str
    internal: bool
    created_at: str


class BranchOut(BaseModel):
    id: int
    name: str
    city: str


class BranchStats(BaseModel):
    branch_id: int
    customers: int
    applications_total: int
    by_status: dict[str, int]
    disbursed_amount: int


class CustomerOut(BaseModel):
    id: int
    full_name: str
    national_id: str
    phone: str
    branch_id: int
    rating: str | None


BRANCHES = {1: ("شعبه مرکزی", "تهران"), 2: ("شعبه شرق", "مشهد")}


# ======================= accounts =======================
def _acc_row(conn, user: Row, acc_id: int) -> Row:
    acc = conn.execute("SELECT * FROM accounts WHERE id=?", (acc_id,)).fetchone()
    if acc is None:
        raise err(404, "حساب یافت نشد", "NOT_FOUND")
    if user["role"] == "customer":
        if acc["owner_id"] != user["id"]:
            raise err(404, "حساب یافت نشد", "NOT_FOUND")
    else:
        owner = conn.execute("SELECT * FROM users WHERE id=?", (acc["owner_id"],)).fetchone()
        if user["role"] not in STAFF + ("auditor",) or not _customer_branch_ok(user, owner):
            raise err(404, "حساب یافت نشد", "NOT_FOUND")
    return acc


@router.get("/accounts", tags=["accounts"], operation_id="list_my_accounts", summary="حساب‌های من",
            response_model=list[AccountOut], responses=ERRS)
def list_my_accounts(user: Annotated[Row, require_roles("customer")], conn: Conn):
    """حساب‌های جاری و پس‌انداز مشتری وارد‌شده."""
    return [AccountOut(**_d(r)) for r in conn.execute("SELECT * FROM accounts WHERE owner_id=? ORDER BY id", (user["id"],))]


@router.post("/accounts", status_code=201, tags=["accounts"], operation_id="open_account", summary="افتتاح حساب",
             response_model=AccountOut, responses=ERRS)
def open_account(body: AccountCreate, user: Annotated[Row, require_roles("customer")], conn: Conn):
    """هر مشتری حداکثر ۴ حساب دارد. شماره‌ی شبا به‌صورت خودکار ساخته می‌شود."""
    count = conn.execute("SELECT COUNT(*) c FROM accounts WHERE owner_id=?", (user["id"],)).fetchone()["c"]
    if count >= 4:
        raise err(409, "سقف تعداد حساب پر است", "MAX_ACCOUNTS")
    nxt = conn.execute("SELECT COALESCE(MAX(id),0)+1 n FROM accounts").fetchone()["n"]
    iban = f"IR{user['id']:02d}01700000001{nxt:011d}"
    cur = conn.execute("INSERT INTO accounts (owner_id, iban, kind, balance, created_at) VALUES (?,?,?,0,?)",
                       (user["id"], iban, body.kind, db.now_iso()))
    audit(conn, user, "open_account", "account", cur.lastrowid)
    return AccountOut(**_d(conn.execute("SELECT * FROM accounts WHERE id=?", (cur.lastrowid,)).fetchone()))


@router.get("/accounts/{account_id}", tags=["accounts"], operation_id="get_account", summary="جزئیات حساب",
            response_model=AccountOut, responses=ERRS)
def get_account(account_id: int, user: User, conn: Conn):
    """جزئیات حساب برای صاحب آن یا کارکنان شعبه و ممیز."""
    return AccountOut(**_d(_acc_row(conn, user, account_id)))


@router.get("/accounts/{account_id}/transactions", tags=["accounts"], operation_id="list_account_transactions",
            summary="تراکنش‌های حساب", response_model=list[TxOut], responses=ERRS)
def list_transactions(account_id: int, user: User, conn: Conn, limit: Annotated[int, Query(ge=1, le=100)] = 50,
                      kind: Literal["deposit", "withdraw", "transfer_in", "transfer_out", "loan_disbursement"] | None = None):
    _acc_row(conn, user, account_id)
    sql, params = "SELECT * FROM transactions WHERE account_id=?", [account_id]
    if kind:
        sql += " AND kind=?"
        params.append(kind)
    return [TxOut(**_d(r)) for r in conn.execute(sql + " ORDER BY id DESC LIMIT ?", [*params, limit])]


@router.post("/transfers", tags=["accounts"], operation_id="create_transfer", summary="انتقال وجه",
             response_model=TransferResult, responses=ERRS)
def create_transfer(body: TransferRequest, user: Annotated[Row, require_roles("customer")], conn: Conn):
    """انتقال از حساب خود به شبای دیگر. سقف انتقال روزانه ۱۰۰ میلیون تومان و حساب باید فعال و دارای موجودی باشد."""
    src = conn.execute("SELECT * FROM accounts WHERE id=? AND owner_id=?", (body.from_account_id, user["id"])).fetchone()
    if src is None:
        raise err(404, "حساب مبدأ یافت نشد", "NOT_FOUND")
    dst = conn.execute("SELECT * FROM accounts WHERE iban=?", (body.to_iban,)).fetchone()
    if dst is None or dst["id"] == src["id"]:
        raise err(422, "حساب مقصد نامعتبر است", "BAD_DESTINATION")
    if src["status"] != "active" or dst["status"] != "active":
        raise err(409, "حساب مسدود است", "ACCOUNT_FROZEN")
    if body.amount > src["balance"]:
        raise err(422, "موجودی کافی نیست", "INSUFFICIENT_FUNDS")
    today = db.now_iso()[:10]
    used = conn.execute("SELECT COALESCE(SUM(t.amount),0) s FROM transactions t JOIN accounts a ON a.id=t.account_id "
                        "WHERE a.owner_id=? AND t.kind='transfer_out' AND substr(t.created_at,1,10)=?", (user["id"], today)).fetchone()["s"]
    if used + body.amount > db.DAILY_TRANSFER_LIMIT:
        raise err(422, "سقف انتقال روزانه رد می‌شود", "DAILY_LIMIT")
    conn.execute("UPDATE accounts SET balance=balance-? WHERE id=?", (body.amount, src["id"]))
    conn.execute("UPDATE accounts SET balance=balance+? WHERE id=?", (body.amount, dst["id"]))
    ts = db.now_iso()
    conn.execute("INSERT INTO transactions (account_id, kind, amount, balance_after, reference, created_at) VALUES (?,?,?,?,?,?)",
                 (src["id"], "transfer_out", body.amount, src["balance"] - body.amount, body.reference, ts))
    conn.execute("INSERT INTO transactions (account_id, kind, amount, balance_after, reference, created_at) VALUES (?,?,?,?,?,?)",
                 (dst["id"], "transfer_in", body.amount, dst["balance"] + body.amount, body.reference, ts))
    audit(conn, user, "transfer", "account", src["id"], str(body.amount))
    return TransferResult(from_account_id=src["id"], to_account_id=dst["id"], amount=body.amount, from_balance=src["balance"] - body.amount)


@router.post("/accounts/{account_id}/freeze", tags=["accounts"], operation_id="freeze_account", summary="مسدودسازی حساب",
             response_model=AccountOut, responses=ERRS)
def freeze_account(account_id: int, user: Annotated[Row, require_roles("branch_manager")], conn: Conn):
    """مدیر شعبه حساب مشتریان شعبه‌ی خودش را مسدود می‌کند."""
    acc = _acc_row(conn, user, account_id)
    conn.execute("UPDATE accounts SET status='frozen' WHERE id=?", (acc["id"],))
    audit(conn, user, "freeze_account", "account", acc["id"])
    return AccountOut(**_d(conn.execute("SELECT * FROM accounts WHERE id=?", (acc["id"],)).fetchone()))


# ======================= customers (staff) =======================
@router.get("/customers/me", tags=["customers"], operation_id="get_my_customer_profile", summary="پروفایل مشتری من",
            response_model=CustomerOut, responses=ERRS)
def my_customer(user: Annotated[Row, require_roles("customer")], conn: Conn):
    prof = conn.execute("SELECT rating FROM credit_profiles WHERE customer_id=?", (user["id"],)).fetchone()
    return CustomerOut(id=user["id"], full_name=user["full_name"], national_id=mask_nid(user["national_id"]), phone=user["phone"],
                       branch_id=user["branch_id"], rating=prof["rating"] if prof else None)


@router.get("/customers", tags=["customers"], operation_id="search_customers", summary="جست‌وجوی مشتریان",
            response_model=list[CustomerOut], responses=ERRS)
def search_customers(user: Annotated[Row, require_roles("credit_officer", "branch_manager", "regional_manager")], conn: Conn,
                     q: Annotated[str | None, Query(min_length=2, max_length=40)] = None):
    """کارشناس و مدیر شعبه فقط مشتریان شعبه‌ی خود را جست‌وجو می‌کنند؛ مدیر منطقه همه را. کد ملی ماسک می‌شود."""
    sql, params = "SELECT u.*, p.rating FROM users u LEFT JOIN credit_profiles p ON p.customer_id=u.id WHERE u.role='customer'", []
    if user["role"] != "regional_manager":
        sql += " AND u.branch_id=?"
        params.append(user["branch_id"])
    if q:
        sql += " AND (u.full_name LIKE ? OR u.username LIKE ?)"
        params += [f"%{q}%", f"%{q}%"]
    return [CustomerOut(id=r["id"], full_name=r["full_name"], national_id=mask_nid(r["national_id"]), phone=r["phone"],
                        branch_id=r["branch_id"], rating=r["rating"]) for r in conn.execute(sql + " ORDER BY u.id", params)]


@router.get("/customers/{customer_id}", tags=["customers"], operation_id="get_customer", summary="مشخصات مشتری",
            response_model=CustomerOut, responses=ERRS)
def get_customer(customer_id: int, user: Annotated[Row, require_roles("credit_officer", "branch_manager", "regional_manager", "auditor")], conn: Conn):
    c = conn.execute("SELECT * FROM users WHERE id=? AND role='customer'", (customer_id,)).fetchone()
    if c is None or not _customer_branch_ok(user, c):
        raise err(404, "مشتری یافت نشد", "NOT_FOUND")
    prof = conn.execute("SELECT rating FROM credit_profiles WHERE customer_id=?", (customer_id,)).fetchone()
    return CustomerOut(id=c["id"], full_name=c["full_name"], national_id=mask_nid(c["national_id"]), phone=c["phone"],
                       branch_id=c["branch_id"], rating=prof["rating"] if prof else None)


# ======================= documents =======================
@router.post("/documents", status_code=201, tags=["documents"], operation_id="upload_document", summary="ثبت مدرک",
             response_model=DocOut, responses=ERRS)
def upload_document(body: DocCreate, user: Annotated[Row, require_roles("customer")], conn: Conn):
    """مدرک هویتی یا مالی را (فقط فراداده) ثبت می‌کند. اگر application_id بدهید باید پرونده‌ی خودتان باشد."""
    if body.application_id is not None:
        app = get_app(conn, body.application_id)
        if app is None or app["customer_id"] != user["id"]:
            raise err(404, "پرونده یافت نشد", "NOT_FOUND")
    cur = conn.execute("INSERT INTO documents (owner_id, application_id, doc_type, file_name, created_at) VALUES (?,?,?,?,?)",
                       (user["id"], body.application_id, body.doc_type, body.file_name, db.now_iso()))
    audit(conn, user, "upload_document", "document", cur.lastrowid)
    return DocOut(**_d(conn.execute("SELECT * FROM documents WHERE id=?", (cur.lastrowid,)).fetchone()))


@router.get("/documents", tags=["documents"], operation_id="list_my_documents", summary="مدارک من",
            response_model=list[DocOut], responses=ERRS)
def list_my_documents(user: Annotated[Row, require_roles("customer")], conn: Conn):
    return [DocOut(**_d(r)) for r in conn.execute("SELECT * FROM documents WHERE owner_id=? ORDER BY id", (user["id"],))]


def _doc_for(conn, user: Row, doc_id: int) -> Row:
    d = conn.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
    if d is None:
        raise err(404, "مدرک یافت نشد", "NOT_FOUND")
    owner = conn.execute("SELECT * FROM users WHERE id=?", (d["owner_id"],)).fetchone()
    if user["role"] == "customer":
        ok = d["owner_id"] == user["id"]
    else:
        ok = user["role"] in STAFF + ("auditor",) and _customer_branch_ok(user, owner)
    if not ok:
        raise err(404, "مدرک یافت نشد", "NOT_FOUND")
    return d


@router.get("/documents/{document_id}", tags=["documents"], operation_id="get_document", summary="مشاهده‌ی مدرک",
            response_model=DocOut, responses=ERRS)
def get_document(document_id: int, user: User, conn: Conn):
    return DocOut(**_d(_doc_for(conn, user, document_id)))


@router.post("/documents/{document_id}/review", tags=["documents"], operation_id="review_document", summary="بازبینی مدرک",
             response_model=DocOut, responses=ERRS)
def review_document(document_id: int, body: DocReview, user: Annotated[Row, require_roles("credit_officer")], conn: Conn):
    """کارشناس اعتبارسنجی مدرک pending مشتریان شعبه‌ی خود را می‌پذیرد یا رد می‌کند."""
    d = _doc_for(conn, user, document_id)
    if d["status"] != "pending":
        raise err(409, "مدرک قبلاً بازبینی شده است", "WORKFLOW_STATE")
    new = "accepted" if body.decision == "accept" else "rejected"
    conn.execute("UPDATE documents SET status=?, reviewer_id=?, review_note=? WHERE id=?", (new, user["id"], body.note, document_id))
    notify(conn, d["owner_id"], "نتیجه‌ی بازبینی مدرک", f"مدرک {d['file_name']}: {new}")
    audit(conn, user, "review_document", "document", document_id, new)
    return DocOut(**_d(conn.execute("SELECT * FROM documents WHERE id=?", (document_id,)).fetchone()))


@router.get("/applications/{application_id}/documents", tags=["documents"], operation_id="list_application_documents",
            summary="مدارک یک درخواست", response_model=list[DocOut], responses=ERRS)
def list_application_documents(application_id: int, user: User, conn: Conn):
    load_visible(conn, user, application_id)
    return [DocOut(**_d(r)) for r in conn.execute("SELECT * FROM documents WHERE application_id=? ORDER BY id", (application_id,))]


# ======================= notifications =======================
@router.get("/notifications", tags=["notifications"], operation_id="list_notifications", summary="اعلان‌های من",
            response_model=list[NotificationOut], responses=ERRS)
def list_notifications(user: User, conn: Conn, unread_only: bool = False):
    sql = "SELECT * FROM notifications WHERE user_id=?" + (" AND is_read=0" if unread_only else "") + " ORDER BY id DESC"
    return [NotificationOut(id=r["id"], title=r["title"], body=r["body"], is_read=bool(r["is_read"]), created_at=r["created_at"])
            for r in conn.execute(sql, (user["id"],))]


@router.post("/notifications/{notification_id}/read", tags=["notifications"], operation_id="mark_notification_read",
             summary="علامت‌گذاری اعلان به‌عنوان خوانده‌شده", response_model=NotificationOut, responses=ERRS)
def mark_read(notification_id: int, user: User, conn: Conn):
    r = conn.execute("SELECT * FROM notifications WHERE id=? AND user_id=?", (notification_id, user["id"])).fetchone()
    if r is None:
        raise err(404, "اعلان یافت نشد", "NOT_FOUND")
    conn.execute("UPDATE notifications SET is_read=1 WHERE id=?", (notification_id,))
    return NotificationOut(id=r["id"], title=r["title"], body=r["body"], is_read=True, created_at=r["created_at"])


# ======================= tickets =======================
def _ticket_for(conn, user: Row, ticket_id: int) -> Row:
    t = conn.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
    if t is None:
        raise err(404, "تیکت یافت نشد", "NOT_FOUND")
    if user["role"] == "customer":
        ok = t["customer_id"] == user["id"]
    elif user["role"] in ("credit_officer", "branch_manager"):
        ok = t["branch_id"] == user["branch_id"]
    else:
        ok = user["role"] in ("regional_manager", "auditor")
    if not ok:
        raise err(404, "تیکت یافت نشد", "NOT_FOUND")
    return t


@router.post("/tickets", status_code=201, tags=["support"], operation_id="create_ticket", summary="ثبت تیکت پشتیبانی",
             response_model=TicketOut, responses=ERRS)
def create_ticket(body: TicketCreate, user: Annotated[Row, require_roles("customer")], conn: Conn):
    cur = conn.execute("INSERT INTO tickets (customer_id, branch_id, subject, category, created_at) VALUES (?,?,?,?,?)",
                       (user["id"], user["branch_id"], body.subject, body.category, db.now_iso()))
    conn.execute("INSERT INTO ticket_messages (ticket_id, author_id, body, created_at) VALUES (?,?,?,?)",
                 (cur.lastrowid, user["id"], body.message, db.now_iso()))
    audit(conn, user, "create_ticket", "ticket", cur.lastrowid)
    return TicketOut(**_d(conn.execute("SELECT * FROM tickets WHERE id=?", (cur.lastrowid,)).fetchone()))


@router.get("/tickets", tags=["support"], operation_id="list_tickets", summary="فهرست تیکت‌ها",
            response_model=list[TicketOut], responses=ERRS)
def list_tickets(user: Annotated[Row, require_roles("customer", "credit_officer", "branch_manager", "regional_manager", "auditor")], conn: Conn,
                 status: Literal["open", "answered", "closed"] | None = None):
    """مشتری تیکت‌های خودش، کارکنان شعبه تیکت‌های شعبه‌ی خود، مدیر منطقه و ممیز همه."""
    where, params = [], []
    if user["role"] == "customer":
        where.append("customer_id=?")
        params.append(user["id"])
    elif user["role"] in ("credit_officer", "branch_manager"):
        where.append("branch_id=?")
        params.append(user["branch_id"])
    if status:
        where.append("status=?")
        params.append(status)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    return [TicketOut(**_d(r)) for r in conn.execute(f"SELECT * FROM tickets{clause} ORDER BY id", params)]


@router.get("/tickets/{ticket_id}", tags=["support"], operation_id="get_ticket", summary="جزئیات تیکت",
            response_model=TicketOut, responses=ERRS)
def get_ticket(ticket_id: int, user: User, conn: Conn):
    return TicketOut(**_d(_ticket_for(conn, user, ticket_id)))


@router.get("/tickets/{ticket_id}/messages", tags=["support"], operation_id="list_ticket_messages", summary="پیام‌های تیکت",
            response_model=list[MessageOut], responses=ERRS)
def list_ticket_messages(ticket_id: int, user: User, conn: Conn):
    """مشتری پیام‌های داخلی کارکنان را نمی‌بیند."""
    _ticket_for(conn, user, ticket_id)
    sql = "SELECT * FROM ticket_messages WHERE ticket_id=?" + (" AND internal=0" if user["role"] == "customer" else "") + " ORDER BY id"
    return [MessageOut(id=r["id"], ticket_id=r["ticket_id"], author_id=r["author_id"], body=r["body"], internal=bool(r["internal"]),
                       created_at=r["created_at"]) for r in conn.execute(sql, (ticket_id,))]


@router.post("/tickets/{ticket_id}/messages", status_code=201, tags=["support"], operation_id="post_ticket_message",
             summary="ارسال پیام در تیکت", response_model=MessageOut, responses=ERRS)
def post_ticket_message(ticket_id: int, body: MessageCreate, user: Annotated[Row, require_roles("customer", "credit_officer", "branch_manager")], conn: Conn):
    t = _ticket_for(conn, user, ticket_id)
    if t["status"] == "closed":
        raise err(409, "تیکت بسته است", "WORKFLOW_STATE")
    internal = body.internal and user["role"] != "customer"
    if body.internal and user["role"] == "customer":
        raise err(403, "مشتری نمی‌تواند پیام داخلی ثبت کند", "FORBIDDEN_ROLE")
    cur = conn.execute("INSERT INTO ticket_messages (ticket_id, author_id, body, internal, created_at) VALUES (?,?,?,?,?)",
                       (ticket_id, user["id"], body.body, int(internal), db.now_iso()))
    if user["role"] != "customer":
        conn.execute("UPDATE tickets SET status='answered', assigned_to=COALESCE(assigned_to, ?) WHERE id=?", (user["id"], ticket_id))
        if not internal:
            notify(conn, t["customer_id"], "پاسخ به تیکت شما", t["subject"])
    else:
        conn.execute("UPDATE tickets SET status='open' WHERE id=?", (ticket_id,))
    return MessageOut(id=cur.lastrowid, ticket_id=ticket_id, author_id=user["id"], body=body.body, internal=internal, created_at=db.now_iso())


@router.post("/tickets/{ticket_id}/close", tags=["support"], operation_id="close_ticket", summary="بستن تیکت",
             response_model=TicketOut, responses=ERRS)
def close_ticket(ticket_id: int, user: Annotated[Row, require_roles("customer", "credit_officer", "branch_manager")], conn: Conn):
    t = _ticket_for(conn, user, ticket_id)
    conn.execute("UPDATE tickets SET status='closed' WHERE id=?", (ticket_id,))
    audit(conn, user, "close_ticket", "ticket", ticket_id)
    return TicketOut(**_d(conn.execute("SELECT * FROM tickets WHERE id=?", (t["id"],)).fetchone()))


# ======================= branches =======================
@router.get("/branches", tags=["branches"], operation_id="list_branches", summary="فهرست شعبه‌ها",
            response_model=list[BranchOut])
def list_branches():
    """فهرست عمومی شعبه‌ها."""
    return [BranchOut(id=i, name=n, city=c) for i, (n, c) in BRANCHES.items()]


@router.get("/branches/{branch_id}", tags=["branches"], operation_id="get_branch", summary="جزئیات شعبه",
            response_model=BranchOut, responses=ERRS)
def get_branch(branch_id: int):
    if branch_id not in BRANCHES:
        raise err(404, "شعبه یافت نشد", "NOT_FOUND")
    n, c = BRANCHES[branch_id]
    return BranchOut(id=branch_id, name=n, city=c)


@router.get("/branches/{branch_id}/stats", tags=["branches"], operation_id="get_branch_stats", summary="آمار شعبه",
            response_model=BranchStats, responses=ERRS)
def branch_stats(branch_id: int, user: Annotated[Row, require_roles("branch_manager", "regional_manager", "auditor")], conn: Conn):
    """مدیر شعبه فقط آمار شعبه‌ی خودش؛ مدیر منطقه و ممیز همه‌ی شعبه‌ها."""
    if branch_id not in BRANCHES or (user["role"] == "branch_manager" and user["branch_id"] != branch_id):
        raise err(404, "شعبه یافت نشد", "NOT_FOUND")
    rows = conn.execute("SELECT status, COUNT(*) c, SUM(amount) s FROM applications WHERE branch_id=? GROUP BY status", (branch_id,)).fetchall()
    customers = conn.execute("SELECT COUNT(*) c FROM users WHERE role='customer' AND branch_id=?", (branch_id,)).fetchone()["c"]
    disbursed = sum((r["s"] or 0) for r in rows if r["status"] in ("disbursed", "closed"))
    return BranchStats(branch_id=branch_id, customers=customers, applications_total=sum(r["c"] for r in rows),
                       by_status={r["status"]: r["c"] for r in rows}, disbursed_amount=disbursed)
