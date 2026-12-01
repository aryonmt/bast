"""Authentication, DB dependency and shared domain helpers."""

from __future__ import annotations

import os
import secrets
import sqlite3
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import db

TOKEN_TTL = 8 * 3600
bearer = HTTPBearer(auto_error=False, description="توکن دریافتی از auth/login")

BRANCH_STAFF = ("credit_officer", "collateral_appraiser", "branch_manager", "treasury_clerk")
OPEN_STATUSES = ("submitted", "credit_reviewed", "approved", "contract_signed")
ACTIVE_STATUSES = ("approved", "contract_signed", "disbursed")

Row = sqlite3.Row


def err(status: int, detail: str, code: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"detail": detail, "code": code})


def get_db() -> Iterator[sqlite3.Connection]:
    conn = db.connect()
    db.init_db(conn)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


Conn = Annotated[sqlite3.Connection, Depends(get_db)]


def current_user(
    conn: Conn, creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
) -> Row:
    if creds is None:
        raise err(401, "توکن ارسال نشده است", "UNAUTHENTICATED")
    row = conn.execute(
        "SELECT u.*, s.expires_at FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ?",
        (creds.credentials,),
    ).fetchone()
    if row is None or row["expires_at"] < db.now_iso() or not row["is_active"]:
        raise err(401, "توکن نامعتبر یا منقضی است", "UNAUTHENTICATED")
    return row


User = Annotated[Row, Depends(current_user)]


def require_roles(*roles: str) -> Any:
    def checker(user: User) -> Row:
        if user["role"] not in roles:
            raise err(403, "نقش شما مجاز به این عملیات نیست", "FORBIDDEN_ROLE")
        return user

    return Depends(checker)


def issue_token(conn: sqlite3.Connection, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expires = (datetime.now(timezone.utc) + timedelta(seconds=TOKEN_TTL)).isoformat(timespec="seconds")
    conn.execute("INSERT INTO sessions VALUES (?,?,?)", (token, user_id, expires))
    return token


def test_mode() -> bool:
    return os.environ.get("LOANSVC_TEST_MODE", "1") == "1"


PUBLIC_EVENTS = {"create_application", "submit_application", "cancel_application", "approve", "reject", "sign_contract",
                 "disburse", "settle", "early_settlement_discount"}
NOTIFY_EVENTS = {"approve": "درخواست شما تأیید شد", "reject": "درخواست شما رد شد", "disburse": "وام شما واریز شد",
                 "credit_review": "بررسی اعتباری درخواست شما انجام شد"}


def audit(conn: sqlite3.Connection, actor: Row | None, action: str, entity: str, entity_id: int | None, detail: str = "") -> None:
    conn.execute(
        "INSERT INTO audit_log (ts, actor_id, action, entity, entity_id, detail) VALUES (?,?,?,?,?,?)",
        (db.now_iso(), actor["id"] if actor else None, action, entity, entity_id, detail),
    )
    if entity == "application" and entity_id is not None:
        conn.execute("INSERT INTO app_events (application_id, actor_id, event, detail, public, created_at) VALUES (?,?,?,?,?,?)",
                     (entity_id, actor["id"] if actor else None, action, detail, int(action in PUBLIC_EVENTS), db.now_iso()))
        if action in NOTIFY_EVENTS:
            app = conn.execute("SELECT customer_id, application_no FROM applications WHERE id=?", (entity_id,)).fetchone()
            if app:
                notify(conn, app["customer_id"], NOTIFY_EVENTS[action], f"پرونده {app['application_no']}")


def notify(conn: sqlite3.Connection, user_id: int, title: str, body: str) -> None:
    conn.execute("INSERT INTO notifications (user_id, title, body, created_at) VALUES (?,?,?,?)", (user_id, title, body, db.now_iso()))


def mask_nid(nid: str) -> str:
    return "*" * max(len(nid) - 3, 0) + nid[-3:]


# ---------- application visibility ----------

def can_view(user: Row, app: Row) -> bool:
    role = user["role"]
    if role == "customer":
        return app["customer_id"] == user["id"]
    if role in BRANCH_STAFF:
        return app["branch_id"] == user["branch_id"]
    if role in ("regional_manager", "auditor"):
        return True
    return False  # admin has no access to loan data


def get_app(conn: sqlite3.Connection, app_id: int) -> Row | None:
    return conn.execute("SELECT * FROM applications WHERE id = ?", (app_id,)).fetchone()


def load_visible(conn: sqlite3.Connection, user: Row, app_id: int) -> Row:
    app = get_app(conn, app_id)
    if app is None or not can_view(user, app):
        raise err(404, "پرونده یافت نشد", "NOT_FOUND")
    return app


def customer_ceiling(conn: sqlite3.Connection, customer_id: int) -> tuple[str, int]:
    prof = conn.execute("SELECT rating FROM credit_profiles WHERE customer_id=?", (customer_id,)).fetchone()
    rating = prof["rating"] if prof else "D"
    return rating, db.ceiling_for(conn, rating)


def committed_exposure(conn: sqlite3.Connection, customer_id: int, exclude_app: int | None = None) -> int:
    rows = conn.execute("SELECT id, status, amount, outstanding_balance FROM applications WHERE customer_id=?", (customer_id,)).fetchall()
    total = 0
    for r in rows:
        if r["id"] == exclude_app:
            continue
        if r["status"] in OPEN_STATUSES:
            total += r["amount"]
        elif r["status"] == "disbursed":
            total += r["outstanding_balance"]
    return total


def validate_terms(product_code: str, amount: int, term: int) -> None:
    product = db.PRODUCTS[product_code]
    if amount < db.MIN_AMOUNT:
        raise err(422, f"حداقل مبلغ {db.MIN_AMOUNT} تومان است", "AMOUNT_TOO_LOW")
    if not product["min_term"] <= term <= product["max_term"]:
        raise err(422, "مدت بازپرداخت خارج از بازه‌ی محصول است", "TERM_OUT_OF_RANGE")


def row_dict(row: Row) -> dict[str, Any]:
    return {k: row[k] for k in row.keys()}
