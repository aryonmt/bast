"""SQLite layer: schema, connection helper and deterministic seed data."""

from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
from datetime import date, timedelta
from pathlib import Path

SCHEMA = """
CREATE TABLE users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL,
  national_id TEXT NOT NULL,
  full_name TEXT NOT NULL,
  phone TEXT NOT NULL DEFAULT '',
  branch_id INTEGER NOT NULL DEFAULT 1,
  is_active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE sessions (
  token TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  expires_at TEXT NOT NULL
);
CREATE TABLE credit_profiles (
  customer_id INTEGER PRIMARY KEY REFERENCES users(id),
  rating TEXT NOT NULL,
  score INTEGER NOT NULL,
  monthly_income INTEGER NOT NULL,
  bounced_cheques INTEGER NOT NULL DEFAULT 0,
  report_notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE applications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  application_no TEXT NOT NULL,
  customer_id INTEGER NOT NULL REFERENCES users(id),
  created_by INTEGER NOT NULL REFERENCES users(id),
  branch_id INTEGER NOT NULL,
  product_code TEXT NOT NULL,
  amount INTEGER NOT NULL,
  term_months INTEGER NOT NULL,
  purpose TEXT NOT NULL DEFAULT '',
  iban TEXT NOT NULL,
  status TEXT NOT NULL,
  interest_rate REAL NOT NULL,
  risk_score INTEGER,
  internal_notes TEXT NOT NULL DEFAULT '',
  credit_reviewer_id INTEGER,
  approver_id INTEGER,
  approved_at TEXT,
  contract_signed_at TEXT,
  disbursed_at TEXT,
  disbursed_by INTEGER,
  total_payable INTEGER NOT NULL DEFAULT 0,
  outstanding_balance INTEGER NOT NULL DEFAULT 0,
  settlement_discount INTEGER NOT NULL DEFAULT 0,
  settlement_applied INTEGER NOT NULL DEFAULT 0,
  rejection_reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE guarantors (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id INTEGER NOT NULL REFERENCES applications(id),
  national_id TEXT NOT NULL,
  full_name TEXT NOT NULL,
  phone TEXT NOT NULL DEFAULT ''
);
CREATE TABLE collaterals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id INTEGER NOT NULL REFERENCES applications(id),
  kind TEXT NOT NULL,
  estimated_value INTEGER NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',
  appraiser_id INTEGER,
  decision_note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE installments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id INTEGER NOT NULL REFERENCES applications(id),
  seq INTEGER NOT NULL,
  due_date TEXT NOT NULL,
  amount INTEGER NOT NULL,
  paid_amount INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'due'
);
CREATE TABLE audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  actor_id INTEGER,
  action TEXT NOT NULL,
  entity TEXT NOT NULL,
  entity_id INTEGER,
  detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE config (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE accounts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  owner_id INTEGER NOT NULL REFERENCES users(id),
  iban TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL,
  balance INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL
);
CREATE TABLE transactions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id INTEGER NOT NULL REFERENCES accounts(id),
  kind TEXT NOT NULL,
  amount INTEGER NOT NULL,
  balance_after INTEGER NOT NULL,
  reference TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  owner_id INTEGER NOT NULL REFERENCES users(id),
  application_id INTEGER,
  doc_type TEXT NOT NULL,
  file_name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  reviewer_id INTEGER,
  review_note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  is_read INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE comments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id INTEGER NOT NULL REFERENCES applications(id),
  author_id INTEGER NOT NULL REFERENCES users(id),
  body TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE tickets (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL REFERENCES users(id),
  branch_id INTEGER NOT NULL,
  subject TEXT NOT NULL,
  category TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',
  assigned_to INTEGER,
  created_at TEXT NOT NULL
);
CREATE TABLE ticket_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id INTEGER NOT NULL REFERENCES tickets(id),
  author_id INTEGER NOT NULL REFERENCES users(id),
  body TEXT NOT NULL,
  internal INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE restructure_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id INTEGER NOT NULL REFERENCES applications(id),
  requested_by INTEGER NOT NULL,
  new_term_months INTEGER NOT NULL,
  reason TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  decided_by INTEGER,
  decision_note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE waivers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id INTEGER NOT NULL REFERENCES applications(id),
  amount INTEGER NOT NULL,
  reason TEXT NOT NULL,
  granted_by INTEGER NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE payments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id INTEGER NOT NULL REFERENCES applications(id),
  installment_id INTEGER,
  payer_id INTEGER NOT NULL,
  kind TEXT NOT NULL,
  amount INTEGER NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE app_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  application_id INTEGER NOT NULL REFERENCES applications(id),
  actor_id INTEGER,
  event TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  public INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);
"""

PENALTY_DAILY_RATE = 0.001
MAX_WAIVER_SHARE = 0.20
MAX_RESTRUCTURE_TERM = 84
DAILY_TRANSFER_LIMIT = 100_000_000

DEFAULT_CONFIG = {
    "ceiling_A": "2000000000", "ceiling_B": "800000000", "ceiling_C": "200000000", "ceiling_D": "0",
    "rate_PERSONAL": "0.18", "rate_BUSINESS": "0.20", "rate_MORTGAGE": "0.14",
}


def cfg(conn: sqlite3.Connection, key: str) -> str:
    row = conn.execute("SELECT value FROM config WHERE key=?", (key,)).fetchone()
    return row["value"] if row else DEFAULT_CONFIG[key]


def product_rate(conn: sqlite3.Connection, code: str) -> float:
    return float(cfg(conn, f"rate_{code}"))


def ceiling_for(conn: sqlite3.Connection, rating: str) -> int:
    return int(cfg(conn, f"ceiling_{rating}"))

PRODUCTS = {
    "PERSONAL": {"title": "وام شخصی", "rate": 0.18, "min_term": 6, "max_term": 36},
    "BUSINESS": {"title": "وام کسب‌وکار", "rate": 0.20, "min_term": 6, "max_term": 60},
    "MORTGAGE": {"title": "وام مسکن", "rate": 0.14, "min_term": 12, "max_term": 60},
}
MIN_AMOUNT = 10_000_000
CEILINGS = {"A": 2_000_000_000, "B": 800_000_000, "C": 200_000_000, "D": 0}
COLLATERAL_THRESHOLD = 300_000_000
COLLATERAL_COVER = 1.2
BRANCH_MANAGER_LIMIT = 1_000_000_000
MAX_GUARANTORS = 3
MAX_GUARANTEES_PER_PERSON = 2
MAX_ACTIVE_LOANS = 2
SETTLEMENT_DISCOUNT_RATE = 0.05

_PBKDF_ROUNDS = 10_000


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(8)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _PBKDF_ROUNDS)
    return salt.hex() + "$" + digest.hex()


def verify_password(password: str, stored: str) -> bool:
    salt_hex, _, _ = stored.partition("$")
    return hmac.compare_digest(hash_password(password, bytes.fromhex(salt_hex)), stored)


def db_path() -> str:
    return os.environ.get("LOANSVC_DB", str(Path(__file__).resolve().parent.parent / "data" / "loans.db"))


def connect(path: str | None = None) -> sqlite3.Connection:
    path = path or db_path()
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def seed_password(username: str) -> str:
    return os.environ.get(f"LOANSVC_PW_{username.upper()}", f"Test#{username}2026")


# username, role, national_id, full_name, phone, branch
USERS = [
    ("customer_ali", "customer", "0012345678", "علی رضایی", "09121110001", 1),
    ("customer_sara", "customer", "0023456789", "سارا کریمی", "09121110002", 1),
    ("customer_reza", "customer", "0034567890", "رضا احمدی", "09121110003", 2),
    ("customer_nima_d", "customer", "0045678901", "نیما دلاوری", "09121110004", 1),
    ("officer_maryam", "credit_officer", "0111111111", "مریم صادقی", "09122220001", 1),
    ("officer_farhad", "credit_officer", "0111111112", "فرهاد نوری", "09122220002", 2),
    ("appraiser_hamid", "collateral_appraiser", "0122222221", "حمید فتحی", "09123330001", 1),
    ("manager_nima", "branch_manager", "0133333331", "نیما اکبری", "09124440001", 1),
    ("manager_azadeh", "branch_manager", "0133333332", "آزاده موسوی", "09124440002", 2),
    ("regional_parviz", "regional_manager", "0144444441", "پرویز عباسی", "09125550001", 1),
    ("clerk_kaveh", "treasury_clerk", "0155555551", "کاوه یگانه", "09126660001", 1),
    ("auditor_leila", "auditor", "0166666661", "لیلا حسینی", "09127770001", 1),
    ("admin_root", "admin", "0177777771", "مدیر سامانه", "09128880001", 1),
]
PROFILES = {
    "customer_ali": ("A", 820, 90_000_000, 0, "سابقه عالی؛ بدون چک برگشتی."),
    "customer_sara": ("B", 710, 55_000_000, 0, "سابقه خوب؛ یک تأخیر کوتاه در ۱۴۰۲."),
    "customer_reza": ("C", 590, 30_000_000, 2, "دو چک برگشتی رفع‌سوءاثرشده؛ نیاز به پیگیری."),
    "customer_nima_d": ("D", 410, 12_000_000, 5, "چک برگشتی فعال؛ غیرمجاز برای تسهیلات."),
}


def now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _uid(conn: sqlite3.Connection, username: str) -> int:
    return conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()["id"]


def _insert_app(conn: sqlite3.Connection, *, customer: str, creator: str | None = None, product: str = "PERSONAL",
                amount: int, term: int, status: str, notes: str = "", iban: str = "", reviewer: str | None = None,
                approver: str | None = None, disbursed: bool = False) -> int:
    cid = _uid(conn, customer)
    branch = conn.execute("SELECT branch_id FROM users WHERE id=?", (cid,)).fetchone()["branch_id"]
    rate = PRODUCTS[product]["rate"]
    total = round(amount * (1 + rate * term / 12)) if disbursed else 0
    cur = conn.execute(
        """INSERT INTO applications (application_no, customer_id, created_by, branch_id, product_code, amount,
        term_months, purpose, iban, status, interest_rate, risk_score, internal_notes, credit_reviewer_id,
        approver_id, total_payable, outstanding_balance, created_at, updated_at)
        VALUES ('', ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (cid, _uid(conn, creator) if creator else cid, branch, product, amount, term, "نمونه", iban or f"IR{cid:02d}0170000000{cid:012d}",
         status, rate, 700 if reviewer else None, notes, _uid(conn, reviewer) if reviewer else None,
         _uid(conn, approver) if approver else None, total, total, now_iso(), now_iso()),
    )
    app_id = cur.lastrowid
    conn.execute("UPDATE applications SET application_no=? WHERE id=?", (f"LN-{app_id:06d}", app_id))
    if disbursed:
        monthly = round(total / term)
        start = date.today() - timedelta(days=60)
        for seq in range(1, term + 1):
            due = start + timedelta(days=30 * seq)
            conn.execute("INSERT INTO installments (application_id, seq, due_date, amount) VALUES (?,?,?,?)",
                         (app_id, seq, due.isoformat(), monthly))
        conn.execute("UPDATE applications SET disbursed_at=?, disbursed_by=?, approved_at=?, contract_signed_at=? WHERE id=?",
                     (now_iso(), _uid(conn, "clerk_kaveh"), now_iso(), now_iso(), app_id))
    return app_id


def seed(conn: sqlite3.Connection) -> None:
    for username, role, nid, name, phone, branch in USERS:
        conn.execute(
            "INSERT INTO users (username, password_hash, role, national_id, full_name, phone, branch_id) VALUES (?,?,?,?,?,?,?)",
            (username, hash_password(seed_password(username)), role, nid, name, phone, branch),
        )
    for username, (rating, score, income, bounced, notes) in PROFILES.items():
        conn.execute("INSERT INTO credit_profiles VALUES (?,?,?,?,?,?)", (_uid(conn, username), rating, score, income, bounced, notes))
    # Demo data (ids are stable: 1..5)
    _insert_app(conn, customer="customer_ali", amount=150_000_000, term=24, status="submitted",
                notes="مشتری قدیمی؛ حقوق ثابت.")
    _insert_app(conn, customer="customer_sara", amount=120_000_000, term=12, status="disbursed",
                notes="پرونده فعال؛ نظارت ماهانه.", reviewer="officer_maryam", approver="manager_nima", disbursed=True)
    _insert_app(conn, customer="customer_sara", product="BUSINESS", amount=400_000_000, term=36, status="credit_reviewed",
                notes="نیازمند وثیقه ملکی؛ ارزیابی در جریان.", reviewer="officer_maryam")
    _insert_app(conn, customer="customer_reza", amount=60_000_000, term=12, status="draft",
                notes="پیش‌نویس شعبه ۲.")
    _insert_app(conn, customer="customer_ali", amount=40_000_000, term=12, status="rejected",
                notes="رد شده به دلیل ناهمخوانی درآمد.", reviewer="officer_maryam")
    conn.execute("UPDATE applications SET rejection_reason='درآمد اظهارشده با مستندات نمی‌خواند' WHERE id=5")
    conn.execute("INSERT INTO guarantors (application_id, national_id, full_name, phone) VALUES (3,'0099887766','محسن بهرامی','09130000001')")
    conn.execute("INSERT INTO guarantors (application_id, national_id, full_name, phone) VALUES (2,'0088776655','زهرا مرادی','09130000002')")
    conn.execute("INSERT INTO collaterals (application_id, kind, estimated_value, description, status) VALUES (3,'real_estate',600000000,'آپارتمان ۸۰ متری','pending')")
    _seed_extra(conn)
    conn.commit()


def _seed_extra(conn: sqlite3.Connection) -> None:
    ts = now_iso()
    for k, v in DEFAULT_CONFIG.items():
        conn.execute("INSERT INTO config VALUES (?,?)", (k, v))
    # accounts: two per customer (customer ids 1..4); iban unique
    for cid in (1, 2, 3, 4):
        conn.execute("INSERT INTO accounts (owner_id, iban, kind, balance, created_at) VALUES (?,?,?,?,?)",
                     (cid, f"IR{cid:02d}0170000000{cid:012d}", "current", 50_000_000 * cid, ts))
        conn.execute("INSERT INTO accounts (owner_id, iban, kind, balance, created_at) VALUES (?,?,?,?,?)",
                     (cid, f"IR{cid:02d}0620000000{cid:012d}", "savings", 120_000_000, ts))
    for acc_id, kind, amount, bal, ref in ((1, "deposit", 50_000_000, 50_000_000, "افتتاح"), (3, "deposit", 100_000_000, 100_000_000, "افتتاح"),
                                           (3, "withdraw", 5_000_000, 95_000_000, "برداشت")):
        conn.execute("INSERT INTO transactions (account_id, kind, amount, balance_after, reference, created_at) VALUES (?,?,?,?,?,?)",
                     (acc_id, kind, amount, bal, ref, ts))
    docs = [(1, 1, "salary_slip", "slip_ali.pdf", "accepted"), (1, 1, "id_card", "id_ali.jpg", "accepted"),
            (2, 3, "salary_slip", "slip_sara.pdf", "pending"), (3, None, "id_card", "id_reza.jpg", "pending")]
    for owner, app_id, dtype, fname, status in docs:
        conn.execute("INSERT INTO documents (owner_id, application_id, doc_type, file_name, status, created_at) VALUES (?,?,?,?,?,?)",
                     (owner, app_id, dtype, fname, status, ts))
    for uid, title, body in ((1, "درخواست شما ارسال شد", "درخواست LN-000001 برای بررسی ارسال شد."),
                             (2, "قسط سررسید", "قسط اول وام شما سررسید شده است."),
                             (8, "پرونده‌ی جدید", "یک پرونده در صف تأیید شما قرار گرفت.")):
        conn.execute("INSERT INTO notifications (user_id, title, body, created_at) VALUES (?,?,?,?)", (uid, title, body, ts))
    conn.execute("INSERT INTO comments (application_id, author_id, body, created_at) VALUES (3,5,'درآمد مشتری با فیش‌ها تطبیق دارد؛ وثیقه باید ارزیابی شود.',?)", (ts,))
    conn.execute("INSERT INTO comments (application_id, author_id, body, created_at) VALUES (1,5,'سابقه‌ی همکاری خوب؛ بدون ملاحظه.',?)", (ts,))
    conn.execute("INSERT INTO tickets (customer_id, branch_id, subject, category, status, created_at) VALUES (1,1,'سؤال درباره‌ی نحوه‌ی بازپرداخت','general','open',?)", (ts,))
    conn.execute("INSERT INTO tickets (customer_id, branch_id, subject, category, status, assigned_to, created_at) VALUES (2,1,'اعتراض به تاریخ سررسید','complaint','answered',5,?)", (ts,))
    conn.execute("INSERT INTO ticket_messages (ticket_id, author_id, body, internal, created_at) VALUES (1,1,'سلام، آیا امکان تغییر تاریخ سررسید هست؟',0,?)", (ts,))
    conn.execute("INSERT INTO ticket_messages (ticket_id, author_id, body, internal, created_at) VALUES (2,2,'تاریخ سررسید با قرارداد نمی‌خواند.',0,?)", (ts,))
    conn.execute("INSERT INTO ticket_messages (ticket_id, author_id, body, internal, created_at) VALUES (2,5,'قرارداد بررسی شد؛ سررسید صحیح است.',0,?)", (ts,))
    conn.execute("INSERT INTO ticket_messages (ticket_id, author_id, body, internal, created_at) VALUES (2,5,'مشتری پیگیر است؛ لحن عصبی.',1,?)", (ts,))
    conn.execute("INSERT INTO restructure_requests (application_id, requested_by, new_term_months, reason, created_at) VALUES (2,2,24,'کاهش درآمد',?)", (ts,))
    for app_id in range(1, 6):
        conn.execute("INSERT INTO app_events (application_id, actor_id, event, detail, public, created_at) VALUES (?,NULL,'created','',1,?)", (app_id, ts))
        conn.execute("INSERT INTO app_events (application_id, actor_id, event, detail, public, created_at) VALUES (?,5,'internal_note','یادداشت داخلی نمونه',0,?)", (app_id, ts))


def init_db(conn: sqlite3.Connection, *, force: bool = False) -> None:
    exists = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
    if exists and not force:
        return
    if exists:
        conn.commit()
        conn.execute("PRAGMA foreign_keys=OFF")
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            conn.execute(f"DROP TABLE IF EXISTS {name}")
        conn.commit()
        conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    seed(conn)
