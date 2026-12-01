"""Seed data for the procurement test system (BUILD_SPEC section 6)."""

from __future__ import annotations

import hashlib
import os
import sqlite3

from .db import next_number, now_iso
from .deps import notify
from .rules import DEFAULT_FISCAL_YEAR
from .security import hash_password

FY = DEFAULT_FISCAL_YEAR
BASE_TS = "2026-01-10T08:00:00+00:00"

DEPARTMENTS = [
    ("PRD", "تولید", "1001"),
    ("ITD", "فناوری اطلاعات", "1002"),
    ("ADM", "امور اداری و پشتیبانی", "1003"),
    ("QLT", "کنترل کیفیت", "1004"),
]

VENDORS = [
    {
        "code": "VND-001", "name": "پارس الکترونیک", "status": "approved", "category": "تجهیزات فناوری اطلاعات",
        "national_tax_id": "10320548761", "registration_no": "48213", "iban": "IR120170000000110234567001",
        "bank_name": "بانک ملی", "contact_name": "آرمان صالحی", "contact_phone": "02188451200",
        "email": "sales@parselec.example", "address": "تهران، خیابان ولیعصر، پلاک ۱۲۰", "risk_level": "low",
    },
    {
        "code": "VND-002", "name": "آذما لوازم اداری", "status": "approved", "category": "لوازم اداری",
        "national_tax_id": "10420659872", "registration_no": "51877", "iban": "IR340120000000220345678002",
        "bank_name": "بانک ملت", "contact_name": "نازنین کریمی", "contact_phone": "02166734410",
        "email": "info@azma.example", "address": "تهران، خیابان انقلاب، پلاک ۴۵", "risk_level": "low",
    },
    {
        "code": "VND-003", "name": "رهبر قطعات صنعتی", "status": "approved", "category": "قطعات صنعتی",
        "national_tax_id": "10530760983", "registration_no": "39025", "iban": "IR560190000000330456789003",
        "bank_name": "بانک صادرات", "contact_name": "کیان رهبری", "contact_phone": "03133457890",
        "email": "contact@rahbar.example", "address": "اصفهان، شهرک صنعتی جی، خیابان دوم", "risk_level": "medium",
    },
    {
        "code": "VND-004", "name": "کویر بسته‌بندی", "status": "approved", "category": "بسته‌بندی",
        "national_tax_id": "10640871094", "registration_no": "62340", "iban": "IR780150000000440567890004",
        "bank_name": "بانک تجارت", "contact_name": "مهدی کویری", "contact_phone": "03537261145",
        "email": "sales@kavirpack.example", "address": "یزد، شهرک صنعتی، بلوار صنعت", "risk_level": "low",
    },
    {
        "code": "VND-005", "name": "سپهر شیمی", "status": "blacklisted", "category": "مواد شیمیایی",
        "national_tax_id": "10750982105", "registration_no": "27118", "iban": "IR900160000000550678901005",
        "bank_name": "بانک سپه", "contact_name": "سپیده نوری", "contact_phone": "04133318820",
        "email": "office@sepehrchem.example", "address": "تبریز، جاده‌ی صنعتی، کیلومتر ۸", "risk_level": "high",
    },
    {
        "code": "VND-006", "name": "نور خدمات نظافتی", "status": "pending", "category": "خدمات نظافتی",
        "national_tax_id": "10861093216", "registration_no": "70452", "iban": "IR230180000000660789012006",
        "bank_name": "بانک رفاه", "contact_name": "رضا نوری", "contact_phone": "02144520017",
        "email": "info@noorclean.example", "address": "تهران، خیابان آزادی، پلاک ۸۸", "risk_level": "medium",
    },
]

USERS = [
    ("admin_root", "مدیر سامانه", "system_admin", None, None),
    ("requester_ali", "علی محمدی", "requester", "PRD", None),
    ("requester_reza", "رضا احمدی", "requester", "PRD", None),
    ("requester_sara", "سارا رضایی", "requester", "ITD", None),
    ("requester_nima", "نیما حسینی", "requester", "ADM", None),
    ("requester_golnar", "گلنار کاظمی", "requester", "QLT", None),
    ("manager_farzad", "فرزاد کریمی", "department_manager", "PRD", None),
    ("manager_parisa", "پریسا موسوی", "department_manager", "ITD", None),
    ("manager_kaveh", "کاوه جعفری", "department_manager", "ADM", None),
    ("manager_mehrdad", "مهرداد صادقی", "department_manager", "QLT", None),
    ("officer_hamid", "حمید نوروزی", "procurement_officer", None, None),
    ("officer_yasaman", "یاسمن قاسمی", "procurement_officer", None, None),
    ("pmanager_roya", "رویا مرادی", "procurement_manager", None, None),
    ("keeper_babak", "بابک رحیمی", "warehouse_keeper", None, None),
    ("ap_mojtaba", "مجتبی طاهری", "accounts_payable", None, None),
    ("finance_shirin", "شیرین اکبری", "finance_manager", None, None),
    ("vendor_arman", "آرمان صالحی", "vendor", None, 1),
    ("vendor_nazanin", "نازنین کریمی", "vendor", None, 2),
    ("vendor_kian", "کیان رهبری", "vendor", None, 3),
    ("auditor_mina", "مینا شریفی", "auditor", None, None),
]

GRADES = [12, 4, 5, 6, 4, 5, 9, 9, 8, 9, 7, 6, 10, 5, 6, 11, 1, 1, 1, 8]

ITEMS = [
    ("کیبورد", "عدد", "تجهیزات فناوری اطلاعات", 1_500_000),
    ("موس", "عدد", "تجهیزات فناوری اطلاعات", 1_100_000),
    ("مانیتور", "عدد", "تجهیزات فناوری اطلاعات", 9_000_000),
    ("کابل شبکه", "حلقه", "تجهیزات فناوری اطلاعات", 2_000_000),
    ("کاغذ A4", "بسته", "لوازم اداری", 350_000),
    ("خودکار", "عدد", "لوازم اداری", 30_000),
    ("ماژیک", "عدد", "لوازم اداری", 45_000),
    ("پوشه", "عدد", "لوازم اداری", 25_000),
    ("کارتریج پرینتر", "عدد", "لوازم اداری", 3_200_000),
    ("قطعات یدکی پمپ", "دست", "قطعات صنعتی", 12_000_000),
    ("یاتاقان", "عدد", "قطعات صنعتی", 1_800_000),
    ("واشر", "عدد", "قطعات صنعتی", 300_000),
    ("روغن صنعتی", "گالن", "مواد مصرفی", 2_000_000),
    ("کیسه‌ی بسته‌بندی", "عدد", "بسته‌بندی", 15_000),
    ("جعبه‌ی کارتن", "عدد", "بسته‌بندی", 30_000),
    ("فویل", "رول", "بسته‌بندی", 850_000),
    ("مواد پاک‌کننده", "لیتر", "مواد مصرفی", 100_000),
    ("دستکش ایمنی", "جفت", "تجهیزات ایمنی", 200_000),
    ("کفش ایمنی", "جفت", "تجهیزات ایمنی", 2_500_000),
    ("ماسک", "عدد", "تجهیزات ایمنی", 38_000),
    ("دفترچه‌ی ثبت", "عدد", "لوازم اداری", 120_000),
    ("لوازم نظافت", "بسته", "مواد مصرفی", 250_000),
    ("سرویس نصب شبکه", "خدمت", "خدمات", 110_000_000),
    ("کولیس دیجیتال", "عدد", "ابزار اندازه‌گیری", 4_500_000),
]

REQUISITIONS = [
    {
        "requester": 2, "dept": 1, "title": "خرید کیبورد و موس برای خط تولید", "status": "draft",
        "justification": "جایگزینی تجهیزات فرسوده‌ی ایستگاه‌های کنترل خط تولید",
        "priority": "normal", "created": "2026-11-24T07:30:00+00:00",
        "lines": [(1, 10, 1_500_000), (2, 10, 1_000_000)],
    },
    {
        "requester": 3, "dept": 1, "title": "قطعات یدکی پمپ‌های خط ۲", "status": "submitted",
        "justification": "تعمیرات دوره‌ای پمپ‌های خط ۲ تولید",
        "priority": "urgent", "created": "2026-11-21T09:00:00+00:00", "submitted": "2026-11-22T08:15:00+00:00",
        "lines": [(10, 4, 12_000_000), (11, 20, 1_800_000), (12, 40, 300_000)],
    },
    {
        "requester": 4, "dept": 2, "title": "مانیتور و کابل شبکه برای اتاق سرور", "status": "dept_approved",
        "justification": "توسعه‌ی اتاق سرور و ایستگاه‌های پایش",
        "priority": "normal", "created": "2026-11-17T08:00:00+00:00", "submitted": "2026-11-18T09:00:00+00:00",
        "decided_by": 8, "decided": "2026-11-20T10:30:00+00:00",
        "lines": [(3, 20, 9_000_000), (4, 30, 2_000_000)],
    },
    {
        "requester": 5, "dept": 3, "title": "لوازم التحریر واحد اداری", "status": "rejected",
        "justification": "تأمین لوازم مصرفی سه ماه آینده",
        "priority": "normal", "created": "2026-11-16T08:00:00+00:00", "submitted": "2026-11-17T11:00:00+00:00",
        "decided_by": 9, "decided": "2026-11-20T09:00:00+00:00", "decision_note": "مشخصات ناقص است",
        "lines": [(5, 60, 350_000), (6, 300, 30_000)],
    },
    {
        "requester": 2, "dept": 1, "title": "روغن صنعتی و دستکش ایمنی", "status": "ordered",
        "justification": "مصرف فصلی خط تولید و تجهیزات ایمنی کارکنان",
        "priority": "normal", "created": "2026-11-01T08:00:00+00:00", "submitted": "2026-11-02T09:00:00+00:00",
        "decided_by": 7, "decided": "2026-11-03T11:00:00+00:00",
        "internal_notes": "پیشنهاد آذما با قیمت کمتر و تحویل سریع‌تر انتخاب شد.",
        "lines": [(13, 50, 2_000_000), (18, 400, 200_000)],
    },
    {
        "requester": 4, "dept": 2, "title": "تجهیز ایستگاه‌های کاری واحد فناوری", "status": "ordered",
        "justification": "تجهیز ایستگاه‌های کاری جدید طبق طرح توسعه",
        "priority": "normal", "created": "2026-10-01T08:00:00+00:00", "submitted": "2026-10-02T08:30:00+00:00",
        "decided_by": 13, "decided": "2026-10-03T14:00:00+00:00",
        "internal_notes": "به‌دلیل مبلغ بالا، تأیید توسط مدیر خرید انجام شد.",
        "lines": [(3, 40, 9_000_000), (1, 100, 1_500_000), (2, 100, 1_100_000)],
    },
    {
        "requester": 5, "dept": 3, "title": "لوازم نظافت ساختمان اداری", "status": "closed",
        "justification": "تأمین لوازم نظافت شش ماه",
        "priority": "normal", "created": "2026-09-01T08:00:00+00:00", "submitted": "2026-09-01T10:00:00+00:00",
        "decided_by": 9, "decided": "2026-09-02T09:00:00+00:00",
        "lines": [(22, 100, 250_000), (17, 200, 100_000)],
    },
    {
        "requester": 6, "dept": 4, "title": "تجهیزات ایمنی آزمایشگاه کنترل کیفیت", "status": "sourcing",
        "justification": "الزام ممیزی ایمنی آزمایشگاه",
        "priority": "normal", "created": "2026-11-12T08:00:00+00:00", "submitted": "2026-11-13T09:00:00+00:00",
        "decided_by": 10, "decided": "2026-11-15T10:00:00+00:00",
        "internal_notes": "برای انتخاب برنده دست‌کم یک پیشنهاد دیگر لازم است.",
        "lines": [(19, 20, 2_500_000), (20, 1000, 38_000)],
    },
    {
        "requester": 3, "dept": 1, "title": "کیسه و کارتن بسته‌بندی محصول", "status": "dept_approved",
        "justification": "بسته‌بندی سفارش‌های فصل زمستان",
        "priority": "normal", "created": "2026-11-19T08:00:00+00:00", "submitted": "2026-11-20T08:00:00+00:00",
        "decided_by": 7, "decided": "2026-11-21T09:30:00+00:00",
        "lines": [(14, 2000, 15_000), (15, 1000, 30_000)],
    },
]

RFQS = [
    {
        "req": 5, "status": "awarded", "deadline": "2026-11-20T12:00:00+00:00", "created_by": 11,
        "created": "2026-11-05T08:00:00+00:00", "closed": "2026-11-20T12:30:00+00:00",
        "invited": [1, 2, 3],
        "bids": [(1, 200_000_000, 30, 20, "rejected"), (2, 180_000_000, 45, 14, "selected"), (3, 195_000_000, 30, 25, "rejected")],
    },
    {
        "req": 8, "status": "open", "deadline": "2030-12-31T23:59:00+00:00", "created_by": 12,
        "created": "2026-11-16T08:00:00+00:00", "closed": None,
        "invited": [1, 2, 3, 4],
        "bids": [(1, 84_000_000, 30, 10, "submitted"), (3, 86_000_000, 60, 12, "submitted")],
    },
    {
        "req": 6, "status": "awarded", "deadline": "2026-10-12T12:00:00+00:00", "created_by": 11,
        "created": "2026-10-05T08:00:00+00:00", "closed": "2026-10-12T13:00:00+00:00",
        "invited": [1, 3, 4],
        "bids": [(1, 620_000_000, 60, 21, "selected"), (3, 655_000_000, 45, 30, "rejected"), (4, 640_000_000, 30, 28, "rejected")],
    },
    {
        "req": 7, "status": "awarded", "deadline": "2026-09-08T12:00:00+00:00", "created_by": 11,
        "created": "2026-09-03T08:00:00+00:00", "closed": "2026-09-08T12:30:00+00:00",
        "invited": [2, 3, 4],
        "bids": [(3, 45_000_000, 30, 7, "selected"), (2, 46_000_000, 30, 10, "rejected"), (4, 47_000_000, 20, 12, "rejected")],
    },
]

POS = [
    {
        "req": 5, "rfq": 1, "vendor": 2, "dept": 1, "total": 180_000_000, "status": "issued", "created_by": 11,
        "created": "2026-11-21T08:00:00+00:00", "issued": "2026-11-21T12:00:00+00:00", "closed": None,
        "approvals": [(13, "procurement_manager", "2026-11-21T10:00:00+00:00")],
        "terms": "تحویل در انبار مرکزی ظرف ۱۴ روز",
    },
    {
        "req": 6, "rfq": 3, "vendor": 1, "dept": 2, "total": 620_000_000, "status": "partially_received", "created_by": 12,
        "created": "2026-10-14T08:00:00+00:00", "issued": "2026-10-16T09:00:00+00:00", "closed": None,
        "approvals": [
            (13, "procurement_manager", "2026-10-15T10:00:00+00:00"),
            (16, "finance_manager", "2026-10-15T15:00:00+00:00"),
        ],
        "terms": "تحویل مرحله‌ای در انبار مرکزی ظرف ۲۱ روز",
    },
    {
        "req": 7, "rfq": 4, "vendor": 3, "dept": 3, "total": 45_000_000, "status": "closed", "created_by": 11,
        "created": "2026-09-09T08:00:00+00:00", "issued": "2026-09-10T11:00:00+00:00",
        "closed": "2026-09-30T09:30:00+00:00",
        "approvals": [(13, "procurement_manager", "2026-09-10T09:00:00+00:00")],
        "terms": "تحویل در ساختمان اداری ظرف ۷ روز",
    },
]


def _password(username: str) -> str:
    return os.environ.get(f"PROCSVC_PW_{username.upper()}", f"Test#{username}2026")


def _event(
    conn: sqlite3.Connection,
    ts: str,
    actor_id: int | None,
    action: str,
    entity: str,
    entity_id: int | None,
    detail: str = "",
) -> None:
    conn.execute(
        "INSERT INTO audit_events (ts, actor_id, action, entity, entity_id, detail) VALUES (?, ?, ?, ?, ?, ?)",
        (ts, actor_id, action, entity, entity_id, detail),
    )


def _ledger(
    conn: sqlite3.Connection,
    budget_id: int,
    entry_type: str,
    amount: int,
    ref_type: str,
    ref_id: int,
    actor_id: int,
    ts: str,
) -> None:
    conn.execute(
        "INSERT INTO budget_ledger (budget_id, entry_type, amount, ref_type, ref_id, actor_id, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (budget_id, entry_type, amount, ref_type, ref_id, actor_id, ts),
    )


def _seed_master(conn: sqlite3.Connection) -> None:
    for code, name, cost_center in DEPARTMENTS:
        conn.execute(
            "INSERT INTO departments (code, name, cost_center, manager_id) VALUES (?, ?, ?, NULL)",
            (code, name, cost_center),
        )
    for vendor in VENDORS:
        conn.execute(
            "INSERT INTO vendors (code, name, national_tax_id, registration_no, iban, bank_name, contact_name, "
            "contact_phone, email, address, category, status, blacklist_reason, risk_level, created_by, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)",
            (
                vendor["code"], vendor["name"], vendor["national_tax_id"], vendor["registration_no"],
                vendor["iban"], vendor["bank_name"], vendor["contact_name"], vendor["contact_phone"],
                vendor["email"], vendor["address"], vendor["category"], vendor["status"],
                "تأخیر مکرر در تحویل" if vendor["status"] == "blacklisted" else None,
                vendor["risk_level"], BASE_TS, BASE_TS,
            ),
        )
    dept_ids = {code: idx + 1 for idx, (code, _, _) in enumerate(DEPARTMENTS)}
    for idx, (username, full_name, role, dept_code, vendor_id) in enumerate(USERS):
        number = idx + 1
        if vendor_id is not None:
            vendor = VENDORS[vendor_id - 1]
            email = vendor["email"]
            phone = vendor["contact_phone"]
        else:
            email = f"{username}@arghavan.example"
            phone = f"0912{3000000 + number * 1117:07d}"
        conn.execute(
            "INSERT INTO users (username, password_hash, full_name, role, department_id, vendor_id, email, phone, "
            "national_id, personnel_code, grade, is_active, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (
                username, hash_password(_password(username)), full_name, role,
                dept_ids[dept_code] if dept_code else None, vendor_id, email, phone,
                f"{1234500000 + number * 1371713:010d}",
                f"P-{1400 + number}", GRADES[idx], BASE_TS,
            ),
        )
    for dept_id, manager_id in ((1, 7), (2, 8), (3, 9), (4, 10)):
        conn.execute("UPDATE departments SET manager_id = ? WHERE id = ?", (manager_id, dept_id))
    conn.execute("UPDATE vendors SET created_by = 11")
    for idx, (title, unit, category, price) in enumerate(ITEMS):
        conn.execute(
            "INSERT INTO items (code, title, unit, category, standard_price, is_active, created_at) "
            "VALUES (?, ?, ?, ?, ?, 1, ?)",
            (f"ITM-{idx + 1:04d}", title, unit, category, price, BASE_TS),
        )
    conn.execute(
        "INSERT INTO vendor_contracts (vendor_id, contract_no, valid_from, valid_to, max_amount, consumed_amount, "
        "status, created_by, created_at) VALUES (1, 'CF-2026-001', '2026-01-01', '2030-12-31', 2000000000, "
        "620000000, 'active', 13, ?)",
        (BASE_TS,),
    )
    conn.execute(
        "INSERT INTO vendor_contracts (vendor_id, contract_no, valid_from, valid_to, max_amount, consumed_amount, "
        "status, created_by, created_at) VALUES (2, 'CF-2026-002', '2026-01-01', '2030-12-31', 500000000, "
        "180000000, 'active', 13, ?)",
        (BASE_TS,),
    )
    for vendor_id, evaluator_id, score, comment, ts in (
        (1, 11, 4, "کیفیت کالا مناسب؛ تحویل با کمی تأخیر.", "2026-08-15T10:00:00+00:00"),
        (2, 12, 5, "تحویل به‌موقع و پاسخ‌گویی عالی.", "2026-08-20T10:00:00+00:00"),
        (3, 13, 4, "کیفیت قطعات خوب؛ مستندات کامل.", "2026-10-02T10:00:00+00:00"),
    ):
        conn.execute(
            "INSERT INTO vendor_evaluations (vendor_id, evaluator_id, score, comment, created_at) VALUES (?, ?, ?, ?, ?)",
            (vendor_id, evaluator_id, score, comment, ts),
        )


def _seed_budgets(conn: sqlite3.Connection) -> None:
    for dept_id, allocated, committed, spent in (
        (1, 2_500_000_000, 180_000_000, 0),
        (2, 1_800_000_000, 620_000_000, 0),
        (3, 300_000_000, 0, 45_000_000),
        (4, 1_200_000_000, 0, 0),
    ):
        conn.execute(
            "INSERT INTO budgets (department_id, fiscal_year, allocated, committed, spent) VALUES (?, ?, ?, ?, ?)",
            (dept_id, FY, allocated, committed, spent),
        )
        _ledger(conn, dept_id, "allocate", allocated, "budget", dept_id, 16, BASE_TS)
    _ledger(conn, 3, "commit", 45_000_000, "purchase_order", 3, 13,"2026-09-10T11:00:00+00:00")
    _ledger(conn, 2, "commit", 620_000_000, "purchase_order", 2, 13, "2026-10-16T09:00:00+00:00")
    _ledger(conn, 1, "commit", 180_000_000, "purchase_order", 1, 13, "2026-11-21T12:00:00+00:00")
    _ledger(conn, 3, "spend", 45_000_000, "payment", 1, 15, "2026-09-30T09:30:00+00:00")
    _ledger(conn, 3, "commit", -45_000_000, "payment", 1, 15, "2026-09-30T09:30:00+00:00")
    conn.execute(
        "INSERT INTO delegations (grantor_id, delegate_id, department_id, scope, valid_until, is_active, created_at) "
        "VALUES (7, 3, 1, 'dept_approval', '2030-12-31T23:59:59+00:00', 1, ?)",
        (now_iso(),),
    )


def _seed_requisitions(conn: sqlite3.Connection) -> None:
    for req in REQUISITIONS:
        lines = [(item_id, qty, price, qty * price) for item_id, qty, price in req["lines"]]
        total = sum(line[3] for line in lines)
        updated = req.get("decided") or req.get("submitted") or req["created"]
        cur = conn.execute(
            "INSERT INTO requisitions (number, requester_id, department_id, title, justification, priority, status, "
            "estimated_total, fiscal_year, internal_notes, decided_by, decided_at, decision_note, cancel_reason, "
            "created_at, updated_at, submitted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)",
            (
                next_number(conn, "REQ"), req["requester"], req["dept"], req["title"], req["justification"],
                req["priority"], req["status"], total, FY, req.get("internal_notes"), req.get("decided_by"),
                req.get("decided"), req.get("decision_note"), req["created"], updated, req.get("submitted"),
            ),
        )
        req_id = cur.lastrowid
        for item_id, qty, price, line_total in lines:
            title, unit, _, _ = ITEMS[item_id - 1]
            conn.execute(
                "INSERT INTO requisition_lines (requisition_id, item_id, description, quantity, unit, "
                "unit_price_estimate, line_total) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (req_id, item_id, title, qty, unit, price, line_total),
            )
        _event(conn, req["created"], req["requester"], "requisition.create", "requisition", req_id, "ثبت درخواست")
        if req.get("submitted"):
            _event(conn, req["submitted"], req["requester"], "requisition.submit", "requisition", req_id, "ارسال برای تأیید")
        if req.get("decided"):
            if req["status"] == "rejected":
                _event(conn, req["decided"], req["decided_by"], "requisition.reject", "requisition", req_id, req["decision_note"])
            else:
                _event(conn, req["decided"], req["decided_by"], "requisition.approve", "requisition", req_id, "تأیید واحد")


def _seed_sourcing(conn: sqlite3.Connection) -> None:
    for rfq in RFQS:
        cur = conn.execute(
            "INSERT INTO rfqs (number, requisition_id, status, deadline_at, created_by, single_source_approved_by, "
            "single_source_reason, awarded_bid_id, created_at, closed_at) VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?)",
            (next_number(conn, "RFQ"), rfq["req"], rfq["status"], rfq["deadline"], rfq["created_by"], rfq["created"], rfq["closed"]),
        )
        rfq_id = cur.lastrowid
        _event(conn, rfq["created"], rfq["created_by"], "rfq.create", "rfq", rfq_id, f"استعلام برای درخواست {rfq['req']}")
        for vendor_id in rfq["invited"]:
            conn.execute(
                "INSERT INTO rfq_invitations (rfq_id, vendor_id, invited_at) VALUES (?, ?, ?)",
                (rfq_id, vendor_id, rfq["created"]),
            )
        _event(conn, rfq["created"], rfq["created_by"], "rfq.invite", "rfq", rfq_id,
               "دعوت از " + "، ".join(VENDORS[v - 1]["code"] for v in rfq["invited"]))
        for vendor_id, price, validity, delivery, status in rfq["bids"]:
            bid_cur = conn.execute(
                "INSERT INTO bids (rfq_id, vendor_id, total_price, validity_days, delivery_days, note, status, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (rfq_id, vendor_id, price, validity, delivery, "قیمت شامل حمل تا انبار", status, rfq["created"], rfq["created"]),
            )
            if status == "selected":
                conn.execute("UPDATE rfqs SET awarded_bid_id = ? WHERE id = ?", (bid_cur.lastrowid, rfq_id))
        if rfq["closed"]:
            _event(conn, rfq["closed"], rfq["created_by"], "rfq.close", "rfq", rfq_id, "بستن استعلام")
            _event(conn, rfq["closed"], rfq["created_by"], "rfq.award", "rfq", rfq_id, "انتخاب برنده")


def _seed_orders(conn: sqlite3.Connection) -> None:
    for po in POS:
        cur = conn.execute(
            "INSERT INTO purchase_orders (number, requisition_id, rfq_id, vendor_id, department_id, fiscal_year, "
            "total_amount, status, single_source, delivery_terms, created_by, created_at, updated_at, issued_at, "
            "closed_at, close_reason, cancel_reason, reject_reason) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL)",
            (
                next_number(conn, "PO"), po["req"], po["rfq"], po["vendor"], po["dept"], FY, po["total"],
                po["status"], po["terms"], po["created_by"], po["created"], po["closed"] or po["issued"],
                po["issued"], po["closed"],
            ),
        )
        po_id = cur.lastrowid
        for line in conn.execute(
            "SELECT * FROM requisition_lines WHERE requisition_id = ? ORDER BY id", (po["req"],)
        ).fetchall():
            conn.execute(
                "INSERT INTO po_lines (po_id, item_id, description, quantity, unit, unit_price, line_total, received_qty) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
                (po_id, line["item_id"], line["description"], line["quantity"], line["unit"],
                 line["unit_price_estimate"], line["line_total"]),
            )
        _event(conn, po["created"], po["created_by"], "po.create", "purchase_order", po_id, "ایجاد سفارش از پیشنهاد برنده")
        _event(conn, po["created"], po["created_by"], "po.submit", "purchase_order", po_id, "ارسال برای تأیید")
        for approver_id, role, ts in po["approvals"]:
            conn.execute(
                "INSERT INTO po_approvals (po_id, approver_id, approver_role, decision, comment, created_at) "
                "VALUES (?, ?, ?, 'approved', ?, ?)",
                (po_id, approver_id, role, "تأیید شد", ts),
            )
            _event(conn, ts, approver_id, "po.approve", "purchase_order", po_id, role)
        _event(conn, po["issued"], 13, "po.issue", "purchase_order", po_id, "صدور سفارش")


def _receive(conn: sqlite3.Connection, po_id: int, status: str, ts: str, full: bool) -> None:
    cur = conn.execute(
        "INSERT INTO goods_receipts (number, po_id, received_by, status, note, created_at) VALUES (?, ?, 14, ?, ?, ?)",
        (next_number(conn, "GR"), po_id, status, "دریافت در انبار مرکزی", ts),
    )
    gr_id = cur.lastrowid
    for line in conn.execute("SELECT * FROM po_lines WHERE po_id = ? ORDER BY id", (po_id,)).fetchall():
        qty = line["quantity"] if full else max(1, line["quantity"] * 40 // 100)
        conn.execute(
            "INSERT INTO goods_receipt_lines (gr_id, po_line_id, quantity, condition, returned_qty) VALUES (?, ?, ?, 'ok', 0)",
            (gr_id, line["id"], qty),
        )
        conn.execute("UPDATE po_lines SET received_qty = received_qty + ? WHERE id = ?", (qty, line["id"]))
        if line["item_id"] is not None:
            conn.execute(
                "INSERT INTO inventory (item_id, on_hand, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(item_id) DO UPDATE SET on_hand = on_hand + excluded.on_hand, updated_at = excluded.updated_at",
                (line["item_id"], qty, ts),
            )
            conn.execute(
                "INSERT INTO inventory_movements (item_id, qty_delta, movement_type, ref_type, ref_id, actor_id, created_at) "
                "VALUES (?, ?, 'receipt', 'goods_receipt', ?, 14, ?)",
                (line["item_id"], qty, gr_id, ts),
            )
    _event(conn, ts, 14, "goods_receipt.create", "goods_receipt", gr_id, f"رسید سفارش {po_id}")
    if status == "qc_passed":
        _event(conn, ts, 14, "goods_receipt.qc", "goods_receipt", gr_id, "passed")


def _seed_receipts_and_payments(conn: sqlite3.Connection) -> None:
    _receive(conn, 2, "received", "2026-11-05T10:00:00+00:00", full=False)
    _receive(conn, 3, "qc_passed", "2026-09-15T10:00:00+00:00", full=True)

    conn.execute(
        "INSERT INTO invoices (number, vendor_invoice_no, vendor_id, po_id, amount, invoice_date, status, source, "
        "match_expected, match_difference_pct, paid_amount, registered_by, approved_by, reject_reason, created_at, "
        "updated_at) VALUES (?, 'RB-1405-778', 3, 3, 45000000, '2026-09-18', 'paid', 'internal', 45000000, 0.0, "
        "45000000, 15, 16, NULL, ?, ?)",
        (next_number(conn, "INV"), "2026-09-20T08:00:00+00:00", "2026-09-30T09:30:00+00:00"),
    )
    _event(conn, "2026-09-20T08:00:00+00:00", 15, "invoice.register", "invoice", 1, "ثبت فاکتور RB-1405-778")
    _event(conn, "2026-09-21T09:00:00+00:00", 15, "invoice.match", "invoice", 1, "matched")
    _event(conn, "2026-09-22T10:00:00+00:00", 16, "invoice.approve", "invoice", 1, "تأیید فاکتور")
    conn.execute(
        "INSERT INTO invoices (number, vendor_invoice_no, vendor_id, po_id, amount, invoice_date, status, source, "
        "match_expected, match_difference_pct, paid_amount, registered_by, approved_by, reject_reason, created_at, "
        "updated_at) VALUES (?, 'PE-2026-5521', 1, 2, 248000000, '2026-11-08', 'registered', 'portal', NULL, NULL, "
        "0, 17, NULL, NULL, ?, ?)",
        (next_number(conn, "INV"), "2026-11-08T11:00:00+00:00", "2026-11-08T11:00:00+00:00"),
    )
    _event(conn, "2026-11-08T11:00:00+00:00", 17, "invoice.register", "invoice", 2, "ثبت فاکتور از پورتال PE-2026-5521")

    conn.execute(
        "INSERT INTO payments (number, invoice_id, amount, status, requested_by, approved_by, executed_by, "
        "bank_reference, reject_reason, created_at, updated_at, executed_at) "
        "VALUES (?, 1, 45000000, 'executed', 15, NULL, 15, 'BNK-SEED-0001', NULL, ?, ?, ?)",
        (next_number(conn, "PAY"), "2026-09-29T08:00:00+00:00", "2026-09-30T09:30:00+00:00", "2026-09-30T09:30:00+00:00"),
    )
    _event(conn, "2026-09-29T08:00:00+00:00", 15, "payment.create", "payment", 1, "درخواست پرداخت")
    _event(conn, "2026-09-30T09:30:00+00:00", 15, "payment.execute", "payment", 1, "BNK-SEED-0001")
    _event(conn, "2026-09-30T09:30:00+00:00", 15, "po.close", "purchase_order", 3, "دریافت و پرداخت کامل")
    _event(conn, "2026-09-30T09:30:00+00:00", 15, "requisition.close", "requisition", 7, "بسته شدن پس از پرداخت")


def _seed_documents(conn: sqlite3.Connection) -> None:
    for owner_type, owner_id, filename, mime, classification, content, uploader, ts in (
        ("requisition", 5, "quotation_azma.pdf", "application/pdf", "confidential",
         b"%PDF-1.4 sample quotation Azma", 11, "2026-11-20T13:00:00+00:00"),
        ("requisition", 2, "requirements_reza.docx",
         "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "internal",
         b"requirements draft", 3, "2026-11-21T09:30:00+00:00"),
        ("vendor", 3, "iso9001_rahbar.pdf", "application/pdf", "internal",
         b"%PDF-1.4 ISO 9001 certificate Rahbar", 11, "2026-08-01T09:00:00+00:00"),
    ):
        cur = conn.execute(
            "INSERT INTO attachments (owner_type, owner_id, filename, mime_type, size_bytes, sha256, classification, "
            "content, uploaded_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (owner_type, owner_id, filename, mime, len(content), hashlib.sha256(content).hexdigest(),
             classification, content, uploader, ts),
        )
        _event(conn, ts, uploader, "attachment.upload", owner_type, owner_id, f"{filename} ({cur.lastrowid})")
    conn.execute(
        "INSERT INTO requisition_comments (requisition_id, author_id, visibility, body, created_at) VALUES (?, ?, ?, ?, ?)",
        (2, 7, "requester", "لطفاً مشخصات فنی را کامل کنید.", "2026-11-22T10:00:00+00:00"),
    )
    conn.execute(
        "INSERT INTO requisition_comments (requisition_id, author_id, visibility, body, created_at) VALUES (?, ?, ?, ?, ?)",
        (8, 12, "procurement", "سه پیشنهاد دیگر نیاز داریم.", "2026-11-23T10:00:00+00:00"),
    )
    _event(conn, "2026-11-15T08:00:00+00:00", 7, "delegation.create", "delegation", 1, "تفویض به requester_reza")
    _event(conn, "2026-06-01T08:00:00+00:00", 13, "vendor.blacklist", "vendor", 5, "تأخیر مکرر در تحویل")


def _seed_notifications(conn: sqlite3.Connection) -> None:
    for user_id, title, body in (
        (4, "تأیید درخواست", "درخواست خرید شماره‌ی ۳ توسط مدیر واحد تأیید شد."),
        (4, "تأیید درخواست", "درخواست خرید شماره‌ی ۶ توسط مدیر خرید تأیید شد."),
        (5, "رد درخواست", "درخواست خرید شماره‌ی ۴ رد شد: مشخصات ناقص است."),
        (2, "تأیید درخواست", "درخواست خرید شماره‌ی ۵ توسط مدیر واحد تأیید شد."),
        (17, "دعوت به استعلام", "شرکت شما به استعلام شماره‌ی ۲ دعوت شده است."),
        (18, "دعوت به استعلام", "شرکت شما به استعلام شماره‌ی ۲ دعوت شده است."),
        (19, "دعوت به استعلام", "شرکت شما به استعلام شماره‌ی ۲ دعوت شده است."),
        (17, "برنده‌ی استعلام", "پیشنهاد شما در استعلام شماره‌ی ۳ برنده شد."),
        (18, "برنده‌ی استعلام", "پیشنهاد شما در استعلام شماره‌ی ۱ برنده شد."),
        (17, "صدور سفارش خرید", "سفارش خرید شماره‌ی ۲ برای شرکت شما صادر شد."),
        (18, "صدور سفارش خرید", "سفارش خرید شماره‌ی ۱ برای شرکت شما صادر شد."),
        (19, "اجرای پرداخت", "پرداخت فاکتور RB-1405-778 انجام شد."),
    ):
        notify(conn, user_id, title, body)


def seed(conn: sqlite3.Connection) -> None:
    _seed_master(conn)
    _seed_budgets(conn)
    _seed_requisitions(conn)
    _seed_sourcing(conn)
    _seed_orders(conn)
    _seed_receipts_and_payments(conn)
    _seed_documents(conn)
    _seed_notifications(conn)
    for budget_id in range(1, 5):
        _event(conn, BASE_TS, 16, "budget.create", "budget", budget_id, f"تخصیص بودجه‌ی سال {FY}")
    conn.execute("INSERT INTO app_config (key, value) VALUES ('maintenance_message', '')")
    conn.execute("INSERT INTO app_config (key, value) VALUES ('default_fiscal_year', ?)", (str(FY),))
