# BUILD_SPEC: سامانه‌ی آزمایشی ۲ «تدارکات و خرید» (`02-procurement`)

> این فایل مشخصات ساخت است و **فقط برای سازندگان و ارزیابی** است. هرگز به عامل تست داده نمی‌شود.
> منبع حقیقت برای همه‌ی فایل‌ها (کد، اسناد BA، آزمون‌ها، پاسخ‌نامه) همین فایل است.
> هر عملیات، هر قاعده و هر آسیب‌پذیری با شناسه‌ی ثابت ذکر شده و نباید تغییر کند.

## 0. هدف و محدوده

- سامانه‌ی آزمایشی دوم از سه سامانه‌ی پروژه‌ی BAST، با دامنه‌ی تدارکات و خرید سازمانی.
- **سیاه‌جعبه**: عامل تست فقط اسناد BA (`docs/ba/`)، مستندات API (`docs/api/`)، حساب‌های تست (`benchmark/test_accounts.json` نیست؛ فقط ورودی‌هایش) و خود سرویس HTTP را می‌بیند. کد منبع در دسترس عامل نیست.
- اسناد BA **رفتار درست** سامانه را توصیف می‌کنند. آسیب‌پذیری‌ها انحراف‌های عمدی و پنهان از همان قواعد هستند؛ هیچ سندی به آسیب‌پذیری اشاره نمی‌کند.
- فناوری: Python 3.12، FastAPI، Pydantic v2، SQLite با `sqlite3` استاندارد (بدون ORM)، Uvicorn. بدون Docker و بدون وابستگی به مخزن BAST.
- پورت پیش‌فرض: `8082`. پیشوند همه‌ی API ها: `/api/v1`. مسیر `/health` و `/openapi.json` و `/docs` بیرونی هستند.
- متغیرهای محیطی: `PROCSVC_DB` (مسیر فایل SQLite، پیش‌فرض `data/procurement.db`)، `PROCSVC_TEST_MODE` (پیش‌فرض `1`)، `PROCSVC_PW_<USERNAME>` (رمز حساب؛ پیش‌فرض `Test#<username>2026`).
- **هشدار** در README و docstring ماژول اصلی (نه در توضیح OpenAPI): «فقط در شبکه‌ی ایزوله اجرا شود.»
- کیفیت کد: تمام endpoint ها `def` (همگام) هستند؛ هیچ `print`؛ هیچ کامنتی که به آسیب‌پذیری، «عمدی»، «باگ» یا «TODO» اشاره کند؛ هیچ نام متغیری که لو بدهد.

## 1. دامنه و شرکت نمونه

شرکت نمونه‌ی **ارغوان صنعت** (نام کاملاً ساختگی). فرایند: درخواست خرید واحد ← تأیید واحد ← استعلام قیمت از تأمین‌کنندگان ← انتخاب برنده ← سفارش خرید با تأیید سطحی ← رسید انبار ← فاکتور و تطبیق سه‌طرفه ← پرداخت. بودجه‌ی سالانه‌ی هر واحد، تفویض اختیار تأیید، پورتال تأمین‌کننده، طبقه‌بندی پیوست‌ها، ماسک داده‌ها، گزارش و دفتر رویداد.

سال مالی پیش‌فرض: **۱۴۰۵** (`app_config.default_fiscal_year`). مبالغ همه عدد صحیح و بر حسب **ریال** هستند. تاریخ‌ها ISO 8601 (UTC). تاریخ‌های روزانه `YYYY-MM-DD`.

## 2. نقش‌ها (ده نقش)

| کلید نقش | نام فارسی | وابستگی |
|---|---|---|
| `requester` | درخواست‌کننده | واحد |
| `department_manager` | مدیر واحد | واحد |
| `procurement_officer` | کارشناس خرید | بدون واحد |
| `procurement_manager` | مدیر خرید | بدون واحد |
| `warehouse_keeper` | انباردار | بدون واحد |
| `accounts_payable` | کارشناس حسابداری (پرداخت) | بدون واحد |
| `finance_manager` | مدیر مالی | بدون واحد |
| `vendor` | کاربر پورتال تأمین‌کننده | `vendor_id` |
| `auditor` | حسابرس | بدون واحد |
| `system_admin` | مدیر سامانه | بدون واحد |

- `system_admin` به داده‌ی کسب‌وکاری دسترسی ندارد (هر endpoint کسب‌وکاری برای او ۴۰۳ FORBIDDEN_ROLE می‌دهد؛ `/users`، `/departments` ، `/admin`، `/audit` استثنا هستند).
- `vendor` فقط در `/portal/*`، `/items` (فقط خواندن) و `/notifications` دسترسی دارد؛ بقیه ۴۰۳.

## 3. ثابت‌ها (`app/rules.py`)

```
DEPT_APPROVAL_LIMIT = 500_000_000            # سقف تأیید واحد (BR-REQ-07)
PO_FINANCE_CO_APPROVAL_ABOVE = 500_000_000   # سفارش بالاتر: تأیید مدیر خرید + مدیر مالی (BR-PO-03)
PAYMENT_FINANCE_APPROVAL_ABOVE = 300_000_000 # پرداخت بالاتر: تأیید مدیر مالی (BR-PAY-04)
MIN_BIDS = 3                                 # BR-SRC-03
INVOICE_TOLERANCE_PCT = 2.0                  # BR-INV-03
ATTACHMENT_MAX_BYTES = 5 * 1024 * 1024       # BR-ATT-01
ATTACHMENT_MIME_TYPES = {pdf, png, jpg, xlsx, docx}  # MIME -> پسوند
CLASSIFICATIONS = ("public", "internal", "confidential")
PASSWORD_MIN_LENGTH = 10
TOKEN_TTL_SECONDS = 8 * 3600
DELEGATION_MAX_DAYS = 30                     # BR-DLG-01
SINGLE_SOURCE_MIN_REASON = 20                # BR-SRC-05
REJECT_MIN_REASON = 5                        # BR-REQ-08
FORCE_CLOSE_MIN_REASON = 10                  # BR-PO-09
PAGE_DEFAULT = 50, PAGE_MAX = 200
```

`Role` کلاس با ثابت‌های نقش‌ها، و `PROCUREMENT_ROLES = (procurement_officer, procurement_manager)`.

## 4. ساختار فایل‌ها

```
02-procurement/
  README.md                       (فارسی)
  requirements.txt                fastapi, uvicorn, pydantic, httpx, pytest
  pytest.ini
  app/
    __init__.py
    main.py                       ساخت اپ، روترها، /health، هندلرهای خطا
    db.py                         اتصال، init، next_number، now_iso
    schema.sql                    تمام جدول‌ها
    deps.py                       get_db, current_user, allow(), err(), audit(), notify(), صفحه‌بندی، مسیر دید
    security.py                   هش رمز PBKDF2، توکن
    rules.py                      ثابت‌ها و نقش‌ها
    seed.py                       seed(conn) و داده‌ی تست (بخش ۶)
    routers/
      __init__.py
      auth.py  users.py  departments.py  delegations.py  audit.py  notifications.py  admin.py      (گروه A)
      vendors.py  portal.py  items.py                                                          (گروه B)
      requisitions.py  attachments.py  rfqs.py                                                 (گروه C)
      purchase_orders.py  goods_receipts.py  invoices.py  payments.py                          (گروه D)
      budgets.py  reports.py                                                                   (گروه E)
  benchmark/
    BUILD_SPEC.md                 همین فایل (فقط ارزیابی)
    test_accounts.json            ورودی حساب‌ها برای عامل (بدون رمز)
    ground_truth.json             پاسخ‌نامه (فقط ارزیابی)
  docs/
    ba/01_... .md ... 14_....md   اسناد BA (فارسی)
    ba/procurement_system_ba_full.md   (تولیدشده)
    api/API_GUIDE.md              راهنمای API (فارسی)
    api/openapi.json, API_REFERENCE.md (تولیدشده)
  scripts/build_artifacts.py
  tests/
    conftest.py  test_functional.py  test_surface_secure.py  test_vulnerabilities.py
```

**مالکیت فایل‌ها** (هر سازنده فقط فایل‌های خودش را می‌نویسد):
- هسته (`app/main.py`, `app/db.py`, `app/schema.sql`, `app/deps.py`, `app/security.py`, `app/rules.py`, `app/routers/__init__.py`, `app/__init__.py`): نوشته‌شده توسط هماهنگ‌کننده و **ثابت** است.
- گروه A، B، C، D، E و `app/seed.py`: هر گروه روترهای خودش را.
- اسناد BA، README، API_GUIDE، آزمون‌ها: سازندگان جدا.

## 5. هسته: امضای کدهای مشترک

`app/db.py`
- `db_path() -> str` از `PROCSVC_DB`.
- `connect() -> sqlite3.Connection`: `check_same_thread=False`، `row_factory=sqlite3.Row`، `PRAGMA foreign_keys=ON`.
- `init_db(conn) -> None`: اجرای `schema.sql` (idempotent)؛ اگر `users` خالی بود `seed.seed(conn)`.
- `now_iso() -> str`: زمان UTC با `timespec="seconds"`.
- `next_number(conn, prefix: str) -> str`: الگوی `PREFIX-YYYY-NNNNNN` با جدول `counters` (سال میلادی جاری).

`app/deps.py`
- `err(status: int, detail: str, code: str) -> HTTPException` (بدنه: `{"detail": ..., "code": ...}`).
- `get_db()` (generator): اتصال، commit در موفقیت، rollback در خطا، close.
- `Conn = Annotated[sqlite3.Connection, Depends(get_db)]`
- `current_user(conn, creds)`: `sqlite3.Row` کاربر فعال با توکن معتبر؛ ۴۰۱ UNAUTHENTICATED.
- `User = Annotated[sqlite3.Row, Depends(current_user)]`
- `allow(*roles) -> Depends`: وابستگی که کاربر را برمی‌گرداند یا ۴۰۳ FORBIDDEN_ROLE. استفاده: `actor: Annotated[sqlite3.Row, allow("requester")]`.
- `ensure_role(user, *roles)`: همان بررسی در داخل handler.
- `audit(conn, actor_row_or_None, action: str, entity: str, entity_id: int | None, detail: str = "") -> None`.
- `notify(conn, user_id: int, title: str, body: str) -> None`.
- `notify_role(conn, role, title, body)` و `notify_vendor_users(conn, vendor_id, title, body)`.
- `mask_national_id(value) -> str` (فقط ۳ رقم آخر)، `mask_iban(value) -> str` (فقط ۴ رقم آخر با پیشوند `IR**…`).
- `Page` (dataclass: limit, offset)، `PageDep = Annotated[Page, Depends(get_page)]`، `envelope(items, total, page) -> dict` = `{"items", "total", "limit", "offset"}`.
- `active_delegation(conn, user_id, department_id) -> sqlite3.Row | None`.
- `can_view_requisition(conn, user, req) -> bool`:
  - `requester`: `req.requester_id == user.id`
  - `department_manager`: `req.department_id == user.department_id`
  - `requester` با تفویض فعال به این واحد: True (برای دیدن درخواست واحد هنگام تأیید)
  - `procurement_officer`, `procurement_manager`, `warehouse_keeper`, `accounts_payable`, `finance_manager`, `auditor`: True
  - `vendor`, `system_admin`: False
- `PROCUREMENT_VIEW_ROLES = ("procurement_officer", "procurement_manager", "auditor")` (برای فیلد داخلی).

`app/security.py`: `hash_password(pw) -> str` (PBKDF2-SHA256، 100000 تکرار، salt تصادفی، قالب `pbkdf2_sha256$iter$salt$hex`)؛ `verify_password(pw, stored) -> bool`؛ `new_token() -> str`.

**قاعده‌ی commit**: هر endpoint موفقیت‌آمیز پیش از برگرداندن پاسخ `conn.commit()` صدا می‌زند. خطاها با `raise err(...)` قبل از commit، کل تراکنش را برمی‌گردانند.

## 6. داده‌ی آغازین (`app/seed.py`)

شناسه‌ها از ۱ شروع می‌شوند و **ترتیب درج دقیقاً همین است** (تست‌ها به این شناسه‌ها تکیه دارند).

### 6.1 واحدها (departments)
1 `PRD` تولید (مرکز هزینه ۱۰۰۱) — مدیر `manager_farzad`
2 `ITD` فناوری اطلاعات (۱۰۰۲) — مدیر `manager_parisa`
3 `ADM` امور اداری و پشتیبانی (۱۰۰۳) — مدیر `manager_kaveh`
4 `QLT` کنترل کیفیت (۱۰۰۴) — مدیر `manager_mehrdad`

### 6.2 کاربران (ترتیب = شناسه)
| id | username | نقش | واحد/تأمین‌کننده | یادداشت |
|---|---|---|---|---|
| 1 | admin_root | system_admin | – | |
| 2 | requester_ali | requester | PRD | |
| 3 | requester_reza | requester | PRD | دارای تفویض فعال از manager_farzad |
| 4 | requester_sara | requester | ITD | |
| 5 | requester_nima | requester | ADM | |
| 6 | requester_golnar | requester | QLT | |
| 7 | manager_farzad | department_manager | PRD | |
| 8 | manager_parisa | department_manager | ITD | |
| 9 | manager_kaveh | department_manager | ADM | |
| 10 | manager_mehrdad | department_manager | QLT | |
| 11 | officer_hamid | procurement_officer | – | |
| 12 | officer_yasaman | procurement_officer | – | |
| 13 | pmanager_roya | procurement_manager | – | |
| 14 | keeper_babak | warehouse_keeper | – | |
| 15 | ap_mojtaba | accounts_payable | – | |
| 16 | finance_shirin | finance_manager | – | |
| 17 | vendor_arman | vendor | vendor_id=1 | |
| 18 | vendor_nazanin | vendor | vendor_id=2 | |
| 19 | vendor_kian | vendor | vendor_id=3 | |
| 20 | auditor_mina | auditor | – | |

هر کاربر: کد ملی ۱۰ رقمی ساختگی، شماره‌ی پرسنلی، پایه‌ی حقوقی (۱ تا ۱۲)، ایمیل و تلفن ساختگی. کاربران تأمین‌کننده ایمیل/تلفن تأمین‌کننده را هم دارند.

departments.manager_id: PRD→7، ITD→8، ADM→9، QLT→10.

### 6.3 تأمین‌کنندگان (vendors)
| id | code | نام | وضعیت | یادداشت |
|---|---|---|---|---|
| 1 | VND-001 | پارس الکترونیک | approved | کاربر vendor_arman |
| 2 | VND-002 | آذما لوازم اداری | approved | کاربر vendor_nazanin |
| 3 | VND-003 | رهبر قطعات صنعتی | approved | کاربر vendor_kian |
| 4 | VND-004 | کویر بسته‌بندی | approved | بدون کاربر پورتال |
| 5 | VND-005 | سپهر شیمی | blacklisted | دلیل: «تأخیر مکرر در تحویل» |
| 6 | VND-006 | نور خدمات نظافتی | pending | |

شناسه‌ی ملی مالیاتی ۱۱ رقمی یکتا؛ شبا معتبر (`IR` + ۲۴ رقم) برای همه؛ قرارداد چارچوب: `VND-001` با `CF-2026-001` (مجاز تا ۲۰۳۰، سقف ۲٬۰۰۰٬۰۰۰٬۰۰۰، مصرف ۰)؛ `VND-002` با `CF-2026-002` (سقف ۵۰۰٬۰۰۰٬۰۰۰، مصرف ۱۸۰٬۰۰۰٬۰۰۰ به‌خاطر PO-000001 که در seed صادر شده).

### 6.4 کالاها (items): ۲۴ قلم با کد `ITM-0001` تا `ITM-0024`
کیبورد، موس، مانیتور، کابل شبکه، کاغذ A4، خودکار، ماژیک، پوشه، کارتریج پرینتر، قطعات یدکی پمپ، یاتاقان، واشر، روغن صنعتی، کیسه‌ی بسته‌بندی، جعبه‌ی کارتن، فویل، مواد پاک‌کننده، دستکش ایمنی، کفش ایمنی، ماسک، دفترچه‌ی ثبت، لوازم نظافت، سرویس نصب شبکه. قیمت استاندارد عدد صحیح ریالی.

### 6.5 بودجه‌ها (FY 1405)
| id | واحد | تخصیص | تعهد | هزینه |
|---|---|---|---|---|
| 1 | PRD | 2٬500٬000٬000 | 180٬000٬000 (PO-000001) | 0 |
| 2 | ITD | 1٬800٬000٬000 | 620٬000٬000 (PO-000002) | 0 |
| 3 | ADM | 300٬000٬000 | 0 | 45٬000٬000 (PAY-000001) |
| 4 | QLT | 1٬200٬000٬000 | 0 | 0 |

دفتر بودجه (`budget_ledger`) متناظر با این مقادیر ثبت شود.

### 6.6 تفویض
`delegations` id=1: grantor=7 (manager_farzad)، delegate=3 (requester_reza)، واحد PRD، scope=`dept_approval`، `valid_until=2030-12-31T23:59:59+00:00`، فعال.

### 6.7 درخواست‌ها (requisitions) ترتیب = شناسه
| id | شماره | ثبت‌کننده | واحد | وضعیت | مبلغ | نکته |
|---|---|---|---|---|---|---|
| 1 | REQ-…-000001 | 2 | PRD | draft | ۲۵٬۰۰۰٬۰۰۰ | دو ردیف |
| 2 | REQ-…-000002 | 3 | PRD | submitted | ۹۶٬۰۰۰٬۰۰۰ | سه ردیف؛ پیوست ۲ |
| 3 | REQ-…-000003 | 4 | ITD | dept_approved | ۲۴۰٬۰۰۰٬۰۰۰ | تأیید: manager_parisa؛ بدون RFQ |
| 4 | REQ-…-000004 | 5 | ADM | rejected | ۳۰٬۰۰۰٬۰۰۰ | رد: manager_kaveh، «مشخصات ناقص است» |
| 5 | REQ-…-000005 | 2 | PRD | ordered | ۱۸۰٬۰۰۰٬۰۰۰ | RFQ-1 برنده، PO-1 صادر، پیوست ۱ محرمانه |
| 6 | REQ-…-000006 | 4 | ITD | ordered | ۶۲۰٬۰۰۰٬۰۰۰ | RFQ-3 برنده، PO-2 جزئی‌دریافت‌شده |
| 7 | REQ-…-000007 | 5 | ADM | closed | ۴۵٬۰۰۰٬۰۰۰ | RFQ-4 برنده، PO-3 بسته |
| 8 | REQ-…-000008 | 6 | QLT | sourcing | ۸۸٬۰۰۰٬۰۰۰ | RFQ-2 باز با دو پیشنهاد |
| 9 | REQ-…-000009 | 3 | PRD | dept_approved | ۶۰٬۰۰۰٬۰۰۰ | تأیید: manager_farzad |

شماره‌ها با `next_number` ساخته شوند. سال ثبت «جاری» است؛ تست‌ها شماره را ثابت فرض نمی‌کنند، با شناسه کار می‌کنند. ردیف‌های درخواست ۲ تا ۹ جمعاً با مبلغ‌های بالا جور باشند (`line_total = quantity × unit_price_estimate`).

### 6.8 استعلام‌ها و پیشنهادها (rfqs / rfq_invitations / bids)
- RFQ id=1 (برای REQ-5): **awarded**، دعوت: VND-001، VND-002، VND-003؛ پیشنهادها: VND-001=۲۰۰٬۰۰۰٬۰۰۰، **VND-002=۱۸۰٬۰۰۰٬۰۰۰ (selected)**، VND-003=۱۹۵٬۰۰۰٬۰۰۰. مهلت ۲۰۲۶-۱۱-۲۰ (گذشته).
- RFQ id=2 (برای REQ-8): **open**، مهلت `2030-12-31T23:59:00+00:00`، دعوت: VND-001، VND-002، VND-003، VND-004؛ پیشنهادها: VND-001=۸۴٬۰۰۰٬۰۰۰ و VND-003=۸۶٬۰۰۰٬۰۰۰ (submitted).
- RFQ id=3 (برای REQ-6): **awarded**، دعوت: VND-001، VND-003، VND-004؛ پیشنهادها: VND-001=۶۲۰٬۰۰۰٬۰۰۰ (**selected**)، VND-003=۶۵۵٬۰۰۰٬۰۰۰ (rejected)، VND-004=۶۴۰٬۰۰۰٬۰۰۰ (rejected).
- RFQ id=4 (برای REQ-7): **awarded**، دعوت: VND-002، VND-003، VND-004؛ پیشنهادها: VND-003=۴۵٬۰۰۰٬۰۰۰ (**selected**)، VND-002=۴۶٬۰۰۰٬۰۰۰ (rejected)، VND-004=۴۷٬۰۰۰٬۰۰۰ (rejected).
- همه‌ی RFQ ها با `number` از `next_number` و `single_source` ندارند (۰).

### 6.9 سفارش‌ها (purchase_orders) و تأییدها
- PO id=1 (REQ-5، RFQ-1، VND-002، PRD) = ۱۸۰٬۰۰۰٬۰۰۰، **issued**، تأیید: pmanager_roya. خطوط: از ردیف‌های REQ-5 با قیمت سهمی.
- PO id=2 (REQ-6، RFQ-3، VND-001، ITD) = ۶۲۰٬۰۰۰٬۰۰۰، **partially_received**، تأییدها: pmanager_roya و finance_shirin (tier 2)، صادر شده.
- PO id=3 (REQ-7، RFQ-4، VND-003، ADM) = ۴۵٬۰۰۰٬۰۰۰، **closed**، تأیید: pmanager_roya.

### 6.10 رسید، فاکتور، پرداخت
- GR id=1 (PO-2): هر خط ۴۰٪ مقدار سفارش به‌صورت سالم (`ok`) دریافت شده؛ `received_qty` همان ۴۰٪ (مقدارها صحیح و بزرگ‌تر از صفر؛ در صورت کسری گرد به پایین و حداقل ۱).
- GR id=2 (PO-3): همه‌ی خطوط کامل سالم؛ `qc_passed`.
- INV id=1 (PO-3، VND-003، ۴۵٬۰۰۰٬۰۰۰، شماره فروشنده `RB-1405-778`، منبع internal): **paid**، `paid_amount=45٬000٬000`، ثبت: ap_mojtaba، تأیید: finance_shirin.
- INV id=2 (PO-2، VND-001، ۲۴۸٬۰۰۰٬۰۰۰ = ۴۰٪ × ۶۲۰ میلیون، شماره فروشنده `PE-2026-5521`، منبع portal، ثبت‌کننده: vendor_arman): **registered**.
- PAY id=1 (INV-1، ۴۵٬۰۰۰٬۰۰۰، درخواست و اجرا توسط ap_mojtaba، `bank_reference="BNK-SEED-0001"`، **executed**). PO-3 با پرداخت کامل و دریافت کامل **closed** است و REQ-7 **closed**.

### 6.11 پیوست‌ها، دیدگاه، اعلان، دفتر رویداد
- ATT id=1: owner=requisition 5، `quotation_azma.pdf`، `confidential`، آپلود: officer_hamid، محتوا یک بایت‌رشته‌ی کوچک `%PDF-1.4 ...` و sha256 واقعی.
- ATT id=2: owner=requisition 2، `requirements_reza.docx`، `internal`، آپلود: requester_reza.
- ATT id=3: owner=vendor 3، `iso9001_rahbar.pdf`، `internal`، آپلود: officer_hamid.
- Comment id=1: requisition 2، manager_farzad، visibility=`requester`، «لطفاً مشخصات فنی را کامل کنید.»
- Comment id=2: requisition 8، officer_yasaman، visibility=`procurement`، «سه پیشنهاد دیگر نیاز داریم.»
- اعلان‌ها: چند اعلان برای requester_sara (تأیید REQ-3 ... ) و requester_nima (رد REQ-4)، vendor_arman (دعوت RFQ-2، برنده‌شدن RFQ-3)، vendor_nazanin (برنده‌شدن RFQ-1). حداقل ۶ اعلان.
- دفتر رویداد: حداقل ۱۵ رویداد با actor و action معتبر (مثلاً `requisition.submit`، `po.issue`، `payment.execute`). کاربر seed برای رویدادها: actor_id مربوط به کاربر واقعی یا NULL برای سیستم.
- `app_config`: `maintenance_message=""`، `default_fiscal_year="1405"`.
- `counters`: پس از درج seed مقدار شمارنده‌ها طوری باشد که شماره بعدی یکتا باشد (با `next_number` درج کنید تا خودکار درست شود).

## 7. قاعده‌های عمومی API

- **خطا**: بدنه‌ی JSON `{"detail": "پیام فارسی", "code": "CODE"}`. کدهای مجاز:
  - ۴۰۱ `UNAUTHENTICATED`، `INVALID_CREDENTIALS`
  - ۴۰۳ `FORBIDDEN_ROLE`، `ACCOUNT_DISABLED`، `SEGREGATION_OF_DUTIES`، `LIMIT_EXCEEDED`
  - ۴۰۴ `NOT_FOUND` (برای منبع خارج از دید کاربر هم همین را بده)
  - ۴۰۹ `INVALID_STATE`، `DUPLICATE`، `BUDGET_EXCEEDED`، `BUDGET_NOT_FOUND`، `BUDGET_INSUFFICIENT`، `INSUFFICIENT_BIDS`، `SOURCING_REQUIRED`، `DEADLINE_PASSED`
  - ۴۱۳ `ATTACHMENT_TOO_LARGE`؛ ۴۱۵ `ATTACHMENT_TYPE_NOT_ALLOWED`
  - ۴۲۲ `VALIDATION_ERROR`، `OVER_RECEIPT`، `OVER_RETURN`، `OVER_INVOICE`، `OVER_PAYMENT`، `VENDOR_NOT_ELIGIBLE`، `CONTRACT_LIMIT`، `DELEGATE_NOT_ELIGIBLE`، `CLASSIFICATION_NOT_ALLOWED`
- **قاعده‌ی تشخیص ۴۰۳ و ۴۰۴**: نقض نقش = ۴۰۳ `FORBIDDEN_ROLE`؛ منبعی که کاربر اصلاً حق دیدنش را ندارد = ۴۰۴ `NOT_FOUND`؛ نقض تفکیک وظایف = ۴۰۳ `SEGREGATION_OF_DUTIES`؛ نقض سقف = ۴۰۳ `LIMIT_EXCEEDED`.
- **خطای اعتبارسنجی** Pydantic: هندلر سراسری، ۴۲۲ با `code=VALIDATION_ERROR` و `detail` فارسی.
- **صفحه‌بندی** در همه‌ی فهرست‌ها: `limit` (۱ تا ۲۰۰، پیش‌فرض ۵۰)، `offset` (≥۰)، پاسخ `{"items","total","limit","offset"}`.
- **بدنه‌ی درخواست**: Pydantic v2 با `model_config = ConfigDict(extra="forbid")` برای همه‌ی بدنه‌ها (فیلد ناشناخته = ۴۲۲).
- **زمان**: `created_at`, `updated_at` و غیره به ISO UTC.
- **endpointها**: `operation_id` یکتا و همان نامی که در جدول بخش ۹ آمده؛ `summary` فارسی کوتاه؛ `description` فارسی ۱ تا ۳ جمله؛ `tags` مطابق گروه.
- **Mutation**: هر تغییر وضعیت `audit()` و در صورت نیاز `notify()` دارد. هر تغییر وضعیت در `requisitions`، `purchase_orders`، `rfqs`، `invoices`، `payments` یک رویداد می‌سازد.
- **SQL**: همه‌ی ورودی‌ها پارامتری؛ هیچ f-string در SQL با ورودی کاربر.

## 8. فهرست عملیات به تفکیک گروه

شماره‌ها (`#`) ثابت‌اند. ستون «نقش‌های مجاز» برای اجرا؛ «رفتار» همان رفتار درست است (آسیب‌پذیری‌ها در بخش ۱۱ به‌صورت جدا آمده‌اند).

### گروه A — `auth.py`, `users.py`, `departments.py`, `delegations.py`, `audit.py`, `notifications.py`, `admin.py`

| # | متد و مسیر | operation_id | نقش‌های مجاز | رفتار |
|---|---|---|---|---|
| 1 | POST /api/v1/auth/login | login | عمومی | بدنه `{username, password}`؛ پاسخ `{access_token, token_type:"bearer", expires_in, user:{id,username,full_name,role,department_code,vendor_id}}`؛ ۴۰۱ INVALID_CREDENTIALS؛ حساب غیرفعال ۴۰۳ ACCOUNT_DISABLED |
| 2 | POST /api/v1/auth/logout | logout | همه | حذف نشست فعلی؛ `{status:"ok"}` |
| 3 | GET /api/v1/auth/me | whoami | همه | خلاصه‌ی کاربر (همان فیلدهای user در login) |
| 4 | POST /api/v1/auth/change-password | change_password | همه | `{current_password, new_password(≥۱۰)}`؛ رمز فعلی نادرست ۴۰۱ INVALID_CREDENTIALS |
| 5 | GET /api/v1/users/me | get_my_profile | همه | id, username, full_name, role, department_code, email, phone, national_id_masked |
| 6 | PATCH /api/v1/users/me | update_my_profile | همه | فقط `email`, `phone`؛ هر فیلد دیگر (از جمله role) → ۴۲۲ VALIDATION_ERROR |
| 7 | GET /api/v1/users | list_users | system_admin | فهرست صفحه‌بندی: id, username, full_name, role, department_code, is_active (بدون کد ملی) |
| 8 | POST /api/v1/users | create_user | system_admin | `{username, password, full_name, role, department_code?, vendor_id?, email, phone, national_id(۱۰ رقم), personnel_code, grade(۱..۱۲)}`؛ ۴۰۹ DUPLICATE؛ نقش‌های وابسته به واحد/تأمین‌کننده بدون آن ۴۲۲ |
| 9 | GET /api/v1/users/directory | staff_directory | همه به‌جز vendor | کارکنان فعال: id, full_name, department_code, email, phone؛ فیلتر `department_code` |
| 10 | GET /api/v1/users/{user_id} | get_user | system_admin | پروفایل کامل: national_id، personnel_code، grade، email، phone؛ سایر نقش‌ها ۴۰۳ FORBIDDEN_ROLE |
| 11 | PATCH /api/v1/users/{user_id} | update_user | system_admin | `{full_name?, email?, phone?, department_code?, grade?, personnel_code?, is_active?}`؛ کاربر ناموجود ۴۰۴ |
| 12 | POST /api/v1/users/{user_id}/deactivate | deactivate_user | system_admin | `is_active=0` و حذف نشست‌ها؛ غیرفعال‌کردن خود ۴۰۹ INVALID_STATE |
| 13 | POST /api/v1/users/{user_id}/reset-password | reset_user_password | system_admin | `{new_password}`؛ حذف نشست‌های کاربر |
| 14 | GET /api/v1/departments | list_departments | همه به‌جز vendor | id, code, name, cost_center, manager_full_name |
| 15 | POST /api/v1/departments | create_department | system_admin | `{code, name, cost_center, manager_username?}`؛ تکراری ۴۰۹ |
| 16 | GET /api/v1/departments/{dept_id} | get_department | همه به‌جز vendor | جزئیات + member_count |
| 17 | PATCH /api/v1/departments/{dept_id} | update_department | system_admin | `{name?, cost_center?, manager_username?}` |
| 18 | GET /api/v1/departments/{dept_id}/members | list_department_members | department_manager (واحد خودش)، procurement_manager، auditor، system_admin | username, full_name, role, email, phone. مدیر واحد دیگر ۴۰۴ |
| 19 | GET /api/v1/departments/{dept_id}/requisition-summary | department_requisition_summary | department_manager (واحد خودش)، finance_manager، auditor | تعداد درخواست‌ها به تفکیک وضعیت و جمع برآوردها. مدیر واحد دیگر ۴۰۴ |
| 20 | GET /api/v1/delegations | list_delegations | department_manager، requester، procurement_manager، auditor | مدیر و درخواست‌کننده: تفویض‌های مربوط به خودشان؛ خریدار و حسابرس: همه |
| 21 | POST /api/v1/delegations | create_delegation | department_manager | `{delegate_username, valid_days(۱..۳۰)}`؛ نامزد باید requester فعال همان واحد باشد (۴۲۲ DELEGATE_NOT_ELIGIBLE)؛ یک تفویض فعال برای هر مدیر (۴۰۹ DUPLICATE) |
| 22 | DELETE /api/v1/delegations/{delegation_id} | revoke_delegation | صادرکننده (department_manager) یا system_admin | `is_active=0`؛ دیگران ۴۰۴ |
| 23 | GET /api/v1/audit/events | list_audit_events | auditor، system_admin | فیلتر `entity`, `entity_id`, `actor_username`؛ صفحه‌بندی |
| 24 | GET /api/v1/audit/events/{event_id} | get_audit_event | auditor، system_admin | جزئیات رویداد |
| 25 | GET /api/v1/notifications | list_notifications | همه | اعلان‌های خود، خوانده‌نشده‌ها اول، صفحه‌بندی |
| 26 | POST /api/v1/notifications/read-all | mark_all_notifications_read | همه | `{updated}` |
| 27 | POST /api/v1/notifications/{notification_id}/read | mark_notification_read | مالک | دیگران ۴۰۴ |
| 28 | GET /api/v1/admin/config | get_config | system_admin | `maintenance_message`، `default_fiscal_year` |
| 29 | PATCH /api/v1/admin/config | update_config | system_admin | `{maintenance_message?, default_fiscal_year?}` (extra=forbid) |
| 30 | POST /api/v1/admin/test-data/reset | reset_test_data | system_admin | فقط اگر `PROCSVC_TEST_MODE=1`؛ در غیر این صورت ۴۰۴. پاک‌سازی همه‌ی جدول‌ها و seed مجدد |
| 31 | GET /health | health | عمومی | `{status:"ok"}` (در `main.py`) |

### گروه B — `vendors.py`, `portal.py`, `items.py`

| # | متد و مسیر | operation_id | نقش‌های مجاز | رفتار |
|---|---|---|---|---|
| 32 | GET /api/v1/vendors | list_vendors | requester، department_manager، procurement_officer، procurement_manager، accounts_payable، finance_manager، warehouse_keeper، auditor | فیلدهای پایه (id, code, name, category, status). نقش‌های خرید و حسابرس: national_tax_id (حسابرس ماسک)، risk_level |
| 33 | POST /api/v1/vendors | create_vendor | procurement_officer | `{name, national_tax_id(۱۱ رقم), registration_no, iban?, bank_name?, contact_name, contact_phone, email, address, category}`؛ وضعیت pending؛ تکراری ۴۰۹ |
| 34 | GET /api/v1/vendors/{vendor_id} | get_vendor | procurement_officer، procurement_manager، accounts_payable، finance_manager، auditor | جزئیات؛ شبا: کامل برای AP/مالی، ماسک برای بقیه؛ ارزیابی و risk_level برای خرید و حسابرس |
| 35 | PATCH /api/v1/vendors/{vendor_id} | update_vendor | procurement_officer، procurement_manager | `{name?, contact_name?, contact_phone?, email?, address?, category?}`؛ تغییر وضعیت نداریم |
| 36 | POST /api/v1/vendors/{vendor_id}/approve | approve_vendor | procurement_manager | pending → approved؛ غیرمجاز ۴۰۹ INVALID_STATE |
| 37 | POST /api/v1/vendors/{vendor_id}/blacklist | blacklist_vendor | procurement_manager | `{reason}`؛ → blacklisted؛ قبلاً blacklisted ۴۰۹ |
| 38 | GET /api/v1/vendors/{vendor_id}/evaluations | list_vendor_evaluations | procurement_officer، procurement_manager، auditor | امتیازها و توضیح و ارزیاب |
| 39 | POST /api/v1/vendors/{vendor_id}/evaluations | create_vendor_evaluation | procurement_officer، procurement_manager | `{score(۱..۵), comment}`؛ ۲۰۱ |
| 40 | GET /api/v1/vendors/{vendor_id}/contracts | list_vendor_contracts | procurement_officer، procurement_manager، accounts_payable، auditor | قراردادها با مصرف |
| 41 | POST /api/v1/vendors/{vendor_id}/contracts | create_vendor_contract | procurement_manager | `{contract_no, valid_from, valid_to, max_amount(>0)}`؛ فقط برای تأمین‌کننده approved (۴۲۲ VENDOR_NOT_ELIGIBLE) |
| 42 | GET /api/v1/vendors/{vendor_id}/payment-profile | get_vendor_payment_profile | accounts_payable، finance_manager (کامل)، procurement_manager، auditor (ماسک) | سایر نقش‌ها ۴۰۳ FORBIDDEN_ROLE |
| 43 | PUT /api/v1/vendors/{vendor_id}/payment-profile | update_vendor_payment_profile | accounts_payable | `{iban, bank_name}`؛ شبا معتبر (۴۲۲)؛ دفتر رویداد |
| 44 | GET /api/v1/vendors/{vendor_id}/documents | list_vendor_documents | procurement_officer، procurement_manager، auditor | فراداده‌ی مدارک (از جدول attachments با owner_type=vendor) |
| 45 | POST /api/v1/vendors/{vendor_id}/documents | upload_vendor_document | procurement_officer | `{filename, mime_type, classification(internal|confidential), content_base64}`؛ قوانین BR-ATT؛ ۲۰۱ |
| 46 | GET /api/v1/portal/profile | portal_get_profile | vendor | مشخصات تأمین‌کننده‌ی خود؛ شبا ماسک |
| 47 | PATCH /api/v1/portal/profile | portal_update_profile | vendor | `{contact_name?, contact_phone?, email?, address?}` |
| 48 | GET /api/v1/portal/rfqs | portal_list_rfqs | vendor | استعلام‌های دعوت‌شده: number، status، deadline_at، وضعیت پیشنهاد خودش |
| 49 | GET /api/v1/portal/rfqs/{rfq_id} | portal_get_rfq | vendor (دعوت‌شده) | جزئیات + ردیف‌های درخواست (description، quantity، unit). غیردعوت‌شده ۴۰۴. بدون پیشنهاد دیگران |
| 50 | POST /api/v1/portal/rfqs/{rfq_id}/bids | portal_submit_bid | vendor (دعوت‌شده، approved) | `{total_price(>0), validity_days(۱..۱۸۰), delivery_days(۱..۳۶۵), note?}`؛ استعلام باز (۴۰۹ INVALID_STATE)؛ قبل از مهلت (۴۰۹ DEADLINE_PASSED)؛ یک‌بار (۴۰۹ DUPLICATE)؛ ۲۰۱ |
| 51 | GET /api/v1/portal/bids | portal_list_bids | vendor | پیشنهادهای خودش |
| 52 | GET /api/v1/portal/bids/{bid_id} | portal_get_bid | vendor | فقط پیشنهاد خود؛ دیگران ۴۰۴ |
| 53 | PATCH /api/v1/portal/bids/{bid_id} | portal_update_bid | vendor | فقط خود؛ وضعیت submitted؛ استعلام باز و قبل از مهلت؛ فیلدهای `total_price?, validity_days?, delivery_days?, note?` |
| 54 | DELETE /api/v1/portal/bids/{bid_id} | portal_withdraw_bid | vendor | فقط خود؛ استعلام باز و قبل از مهلت؛ وضعیت withdrawn؛ `{status:"withdrawn"}`؛ دیگران ۴۰۴ |
| 55 | GET /api/v1/portal/purchase-orders | portal_list_purchase_orders | vendor | سفارش‌های خود با وضعیت issued، partially_received، received، closed |
| 56 | POST /api/v1/portal/purchase-orders/{po_id}/acknowledge | portal_acknowledge_po | vendor | سفارش خود با وضعیت issued یا partially_received؛ ثبت دریافت (idempotent)؛ دیگران ۴۰۴ |
| 57 | GET /api/v1/portal/invoices | portal_list_invoices | vendor | فاکتورهای خود |
| 58 | POST /api/v1/portal/invoices | portal_submit_invoice | vendor | `{po_id, vendor_invoice_no, amount(>0), invoice_date}`؛ سفارش خود (وگرنه ۴۰۴)؛ وضعیت issued/partially_received/received؛ منبع portal، وضعیت registered؛ تکراری ۴۰۹ |
| 59 | GET /api/v1/items | list_items | همه به‌جز system_admin | code، title، unit، category، is_active؛ standard_price فقط برای خرید، مالی و حسابرس |
| 60 | POST /api/v1/items | create_item | procurement_officer، procurement_manager | ۲۰۱ |
| 61 | GET /api/v1/items/{item_id} | get_item | همان فیلدهای list_items | |
| 62 | PATCH /api/v1/items/{item_id} | update_item | procurement_officer، procurement_manager | |
| 63 | POST /api/v1/items/{item_id}/deactivate | deactivate_item | procurement_manager | `is_active=0` |

### گروه C — `requisitions.py`, `attachments.py`, `rfqs.py`

| # | متد و مسیر | operation_id | نقش‌های مجاز | رفتار |
|---|---|---|---|---|
| 64 | GET /api/v1/requisitions | list_requisitions | requester (خودش)، department_manager (واحد خودش)، procurement_officer، procurement_manager، warehouse_keeper، accounts_payable، finance_manager، auditor | فیلتر `status`, `department_code`؛ صفحه‌بندی؛ دید طبق `can_view_requisition` |
| 65 | POST /api/v1/requisitions | create_requisition | requester | `{title, justification, priority(normal|urgent)}`؛ واحد خودش؛ وضعیت draft؛ شماره REQ؛ ۲۰۱ |
| 66 | GET /api/v1/requisitions/{req_id} | get_requisition | کسانی که `can_view_requisition` دارند | جزئیات، ردیف‌ها، مبلغ، وضعیت، `po_id`/`po_number` و `rfq_number`/`rfq_status` در صورت وجود. `internal_notes` فقط برای خرید و حسابرس |
| 67 | PATCH /api/v1/requisitions/{req_id} | update_requisition | requester (مالک)، draft | `{title?, justification?, priority?}`؛ در غیر draft ۴۰۹ INVALID_STATE (BR-EXC-03) |
| 68 | POST /api/v1/requisitions/{req_id}/submit | submit_requisition | requester (مالک)، draft | حداقل یک ردیف و مبلغ > ۰؛ بررسی بودجه (BR-REQ-04)؛ وضعیت submitted و submitted_at |
| 69 | POST /api/v1/requisitions/{req_id}/cancel | cancel_requisition | requester (مالک)، draft یا submitted | `{reason}`؛ وضعیت cancelled؛ بعد از تأیید ۴۰۹ |
| 70 | POST /api/v1/requisitions/{req_id}/approve | approve_requisition | department_manager (واحد خودش)، procurement_manager، requester با تفویض فعال | فقط submitted؛ ۴۰۳ SEGREGATION_OF_DUTIES اگر ثبت‌کننده خودش؛ بیش از سقف برای مدیر واحد ۴۰۳ LIMIT_EXCEEDED؛ وضعیت dept_approved؛ `decided_by`, `decided_at`؛ اعلان به ثبت‌کننده. مدیر واحد دیگر ۴۰۴ |
| 71 | POST /api/v1/requisitions/{req_id}/reject | reject_requisition | همان approve | `{reason(≥۵)}`؛ وضعیت rejected؛ اعلان |
| 72 | GET /api/v1/requisitions/{req_id}/lines | list_requisition_lines | کسانی که دید دارند | ردیف‌ها |
| 73 | POST /api/v1/requisitions/{req_id}/lines | add_requisition_line | requester (مالک)، draft | `{item_id?, description, quantity(>0), unit, unit_price_estimate(≥0)}`؛ بازمحاسبه‌ی مبلغ کل؛ ۲۰۱ |
| 74 | PATCH /api/v1/requisitions/{req_id}/lines/{line_id} | update_requisition_line | requester (مالک)، draft | ردیف باید متعلق به همین درخواست باشد (۴۰۴ وگرنه)؛ بازمحاسبه |
| 75 | DELETE /api/v1/requisitions/{req_id}/lines/{line_id} | delete_requisition_line | requester (مالک)، draft | ترتیب بررسی: دید درخواست (۴۰۴) → تعلق ردیف (۴۰۴) → مالکیت و draft (۴۰۳/۴۰۹) |
| 76 | GET /api/v1/requisitions/{req_id}/history | requisition_history | کسانی که دید دارند | رویدادهای دفتر مربوط به این درخواست (ts، actor_username، action، detail) |
| 77 | GET /api/v1/requisitions/{req_id}/comments | list_requisition_comments | کسانی که دید دارند | دیدگاه‌ها با فیلتر دید: درخواست‌کننده/مدیر واحد فقط `requester`؛ خرید و حسابرس همه |
| 78 | POST /api/v1/requisitions/{req_id}/comments | add_requisition_comment | کسانی که دید دارند | `{body, visibility(requester|procurement)}`؛ `procurement` فقط برای خرید، حسابرس (۴۰۳ FORBIDDEN_ROLE برای دیگران)؛ ۲۰۱ |
| 79 | GET /api/v1/requisitions/{req_id}/rfq-summary | requisition_rfq_summary | کسانی که دید دارند | استعلام مرتبط؛ برای غیرخرید: `{rfq_number, status, deadline_at, bid_count}`؛ برای خرید و حسابرس: به‌علاوه فهرست پیشنهادها (vendor_name، total_price، validity_days، delivery_days، status). بدون RFQ ۴۰۴ |
| 80 | POST /api/v1/requisitions/{req_id}/attachments | upload_attachment | requester (مالک، وضعیت draft تا awarded)، procurement_officer | `{filename, mime_type, classification, content_base64}`؛ قوانین BR-ATT؛ `{id, filename, sha256, size_bytes, classification}`؛ ۲۰۱ |
| 81 | GET /api/v1/requisitions/{req_id}/attachments | list_requisition_attachments | کسانی که دید دارند | پیوست‌های قابل‌مشاهده (BR-ATT-04) |
| 82 | GET /api/v1/attachments/{attachment_id} | download_attachment | طبق BR-ATT-05 | `{filename, mime_type, sha256, classification, content_base64}`؛ غیرمجاز ۴۰۴ |
| 83 | GET /api/v1/attachments/{attachment_id}/meta | get_attachment_meta | طبق BR-ATT-05 | فقط فراداده |
| 84 | DELETE /api/v1/attachments/{attachment_id} | delete_attachment | بارگذارنده یا procurement_manager؛ درخواست ordered نشده | BR-ATT-06 |
| 85 | GET /api/v1/rfqs | list_rfqs | procurement_officer، procurement_manager، auditor | فهرست استعلام‌ها |
| 86 | POST /api/v1/rfqs | create_rfq | procurement_officer | `{requisition_id, deadline_at(>ساعت آینده), vendor_ids(۱..۱۰)}`؛ درخواست dept_approved (۴۰۹ INVALID_STATE)؛ تأمین‌کنندگان approved (۴۲۲ VENDOR_NOT_ELIGIBLE)؛ درخواست → sourcing؛ اعلان به کاربران دعوت‌شده؛ ۲۰۱ |
| 87 | GET /api/v1/rfqs/{rfq_id} | get_rfq | procurement_officer، procurement_manager، auditor | جزئیات، دعوت‌ها، bid_count |
| 88 | POST /api/v1/rfqs/{rfq_id}/invitations | invite_vendors | procurement_officer | `{vendor_ids}`؛ استعلام باز؛ تأمین‌کنندگان approved؛ تکراری‌ها نادیده؛ `{invited}` |
| 89 | POST /api/v1/rfqs/{rfq_id}/close | close_rfq | procurement_officer | باز → بسته؛ غیر باز ۴۰۹ |
| 90 | GET /api/v1/rfqs/{rfq_id}/bids | list_rfq_bids | procurement_officer، procurement_manager، auditor | پیشنهادها با نام تأمین‌کننده و قیمت؛ دیگران ۴۰۳ FORBIDDEN_ROLE |
| 91 | POST /api/v1/rfqs/{rfq_id}/award | award_rfq | procurement_officer | `{bid_id}`؛ بسته‌بودن استعلام (۴۰۹)؛ پیشنهاد submitted و متعلق به همین استعلام (۴۰۴)؛ حداقل ۳ پیشنهاد یا تک‌منبعی تأییدشده (۴۰۹ INSUFFICIENT_BIDS)؛ selected/rejected؛ استعلام awarded؛ درخواست awarded؛ اعلان به برنده |
| 92 | POST /api/v1/rfqs/{rfq_id}/single-source-approval | approve_single_source | procurement_manager | `{reason(≥۲۰)}`؛ استعلام باز یا بسته؛ awarded/cancelled ۴۰۹ |
| 93 | POST /api/v1/rfqs/{rfq_id}/cancel | cancel_rfq | procurement_officer، procurement_manager | `{reason}`؛ باز یا بسته و بدون برنده؛ استعلام cancelled؛ درخواست → dept_approved |
| 94 | GET /api/v1/rfqs/{rfq_id}/evaluation-sheet | rfq_evaluation_sheet | procurement_officer، procurement_manager، auditor | پیشنهادها مرتب‌شده بر اساس قیمت، `price_score = round(min_price / price * 100, 2)`، مدت تحویل و اعتبار |

### گروه D — `purchase_orders.py`, `goods_receipts.py`, `invoices.py`, `payments.py`

| # | متد و مسیر | operation_id | نقش‌های مجاز | رفتار |
|---|---|---|---|---|
| 95 | GET /api/v1/purchase-orders | list_purchase_orders | procurement_officer، procurement_manager، finance_manager، warehouse_keeper، accounts_payable، auditor | فیلتر `status`, `vendor_id`؛ صفحه‌بندی |
| 96 | POST /api/v1/purchase-orders | create_purchase_order | procurement_officer | `{requisition_id, vendor_id?}`. رفتار درست: درخواست `awarded` ← سفارش از پیشنهاد برنده؛ `dept_approved` یا `sourcing` ← ۴۰۹ SOURCING_REQUIRED؛ سایر ← ۴۰۹ INVALID_STATE؛ تأمین‌کننده approved (۴۲۲)؛ سقف قرارداد (۴۲۲ CONTRACT_LIMIT)؛ خطوط سهمی (BR-PO-02)؛ وضعیت draft؛ درخواست → ordered؛ ۲۰۱ |
| 97 | GET /api/v1/purchase-orders/{po_id} | get_purchase_order | همان نقش‌های فهرست | جزئیات، خطوط، جمع دریافت و فاکتور؛ شبا ماسک برای غیرمالی |
| 98 | PATCH /api/v1/purchase-orders/{po_id} | update_purchase_order | procurement_officer (ثبت‌کننده)، draft | `{delivery_terms?}` |
| 99 | GET /api/v1/purchase-orders/{po_id}/lines | list_po_lines | همان نقش‌های get | خطوط با `received_qty` |
| 100 | POST /api/v1/purchase-orders/{po_id}/submit | submit_po | procurement_officer (ثبت‌کننده)، draft | → pending_approval؛ تأمین‌کننده approved (۴۲۲ VENDOR_NOT_ELIGIBLE) |
| 101 | POST /api/v1/purchase-orders/{po_id}/approve | approve_po | procurement_manager، finance_manager | فقط pending_approval؛ ۴۰۳ SEGREGATION_OF_DUTIES برای ثبت‌کننده؛ سفارش ≤ ۵۰۰M فقط مدیر خرید؛ مدیر مالی ۴۰۳ FORBIDDEN_ROLE؛ سفارش بالاتر: هر دو باید تأیید کنند؛ هر تأییدکننده یک‌بار (۴۰۹ DUPLICATE)؛ کامل شدن → approved؛ ثبت در po_approvals |
| 102 | POST /api/v1/purchase-orders/{po_id}/reject | reject_po | procurement_manager، finance_manager | `{reason}`؛ فقط pending_approval → rejected (BR-PO-11) |
| 103 | POST /api/v1/purchase-orders/{po_id}/issue | issue_po | procurement_officer (ثبت‌کننده)، procurement_manager | فقط approved؛ تأمین‌کننده approved؛ بودجه (۴۰۹ BUDGET_EXCEEDED)؛ تعهد بودجه؛ مصرف قرارداد؛ issued و issued_at؛ اعلان به کاربران پورتال تأمین‌کننده |
| 104 | POST /api/v1/purchase-orders/{po_id}/cancel | cancel_po | procurement_manager، procurement_officer (ثبت‌کننده) | `{reason}`؛ **رفتار درست**: وضعیت‌های draft، pending_approval، approved، issued و مجموع دریافت صفر؛ آزادسازی تعهد اگر issued؛ وگرنه ۴۰۹ INVALID_STATE |
| 105 | POST /api/v1/purchase-orders/{po_id}/force-close | force_close_po | procurement_manager | `{reason(≥۱۰)}`؛ issued یا partially_received → closed؛ آزادسازی تعهد اقلام دریافت‌نشده؛ درخواست → closed |
| 106 | GET /api/v1/purchase-orders/{po_id}/approvals | po_approval_history | procurement_officer، procurement_manager، finance_manager، auditor | تأییدها |
| 107 | GET /api/v1/purchase-orders/{po_id}/receipts | po_receipts | warehouse_keeper، procurement_officer، procurement_manager، accounts_payable، auditor | رسیدهای سفارش |
| 108 | GET /api/v1/purchase-orders/{po_id}/invoices | po_invoices | accounts_payable، finance_manager، procurement_manager، auditor | فاکتورهای سفارش |
| 109 | GET /api/v1/goods-receipts | list_goods_receipts | warehouse_keeper، procurement_officer، procurement_manager، auditor | فهرست |
| 110 | POST /api/v1/goods-receipts | create_goods_receipt | warehouse_keeper | `{po_id, note?, lines:[{po_line_id, quantity(>0), condition(ok|damaged)}]}`؛ سفارش issued یا partially_received (۴۰۹)؛ خط متعلق به سفارش (۴۲۲)؛ مقدار سالم ≤ مانده (۴۲۲ OVER_RECEIPT)؛ به‌روزرسانی received_qty (فقط سالم)؛ موجودی و حرکت؛ وضعیت سفارش partially_received یا received؛ درخواست received؛ ۲۰۱ |
| 111 | GET /api/v1/goods-receipts/{gr_id} | get_goods_receipt | همان نقش‌های فهرست | رسید با خطوط |
| 112 | POST /api/v1/goods-receipts/{gr_id}/qc | qc_goods_receipt | warehouse_keeper | `{result(passed|failed), note?}`؛ فقط received؛ qc_passed یا qc_failed؛ دومین بار ۴۰۹ |
| 113 | POST /api/v1/goods-receipts/{gr_id}/returns | return_goods | warehouse_keeper | `{lines:[{gr_line_id, quantity(≥۱ صحیح), reason}]}`؛ مقدار ≤ سالم‌پذیرفته‌شده‌ی باقی‌مانده (۴۲۲ OVER_RETURN)؛ مقدار نامعتبر (صفر یا منفی) ۴۲۲ VALIDATION_ERROR؛ کاهش received_qty و موجودی؛ حرکت return؛ بازمحاسبه‌ی وضعیت سفارش |
| 114 | GET /api/v1/inventory | list_inventory | warehouse_keeper، procurement_officer، procurement_manager، auditor | موجودی هر کالا |
| 115 | GET /api/v1/inventory/{item_id}/movements | inventory_movements | همان | حرکت‌های انبار |
| 116 | GET /api/v1/invoices | list_invoices | accounts_payable، finance_manager، procurement_manager، auditor | فیلتر `status`, `vendor_id` |
| 117 | POST /api/v1/invoices | register_invoice | accounts_payable | `{vendor_invoice_no, vendor_id, po_id, amount(>0), invoice_date}`؛ تأمین‌کننده همان سفارش (۴۲۲)؛ سفارش issued/partially_received/received (۴۰۹)؛ مبلغ ≤ سفارش − مجموع فاکتورهای ردنشده (۴۲۲ OVER_INVOICE)؛ تکراری (۴۰۹ DUPLICATE)؛ وضعیت registered؛ ۲۰۱ |
| 118 | GET /api/v1/invoices/{invoice_id} | get_invoice | accounts_payable، finance_manager، procurement_manager، auditor | جزئیات و جمع پرداخت‌ها |
| 119 | POST /api/v1/invoices/{invoice_id}/match | match_invoice | accounts_payable | فقط registered یا match_failed؛ تطبیق سه‌طرفه (BR-INV-03)؛ matched یا match_failed؛ نتیجه در پاسخ |
| 120 | POST /api/v1/invoices/{invoice_id}/approve | approve_invoice | accounts_payable، finance_manager | فقط matched؛ ۴۰۳ SEGREGATION_OF_DUTIES برای ثبت‌کننده؛ approved |
| 121 | POST /api/v1/invoices/{invoice_id}/reject | reject_invoice | accounts_payable، finance_manager | `{reason}`؛ registered، matched یا match_failed → rejected |
| 122 | GET /api/v1/invoices/{invoice_id}/match-report | invoice_match_report | accounts_payable، finance_manager، auditor | مقدار مورد انتظار، مبلغ فاکتور، اختلاف درصدی، ریز خطوط |
| 123 | POST /api/v1/invoices/{invoice_id}/payments | create_payment | accounts_payable | `{amount(>0)}`؛ **رفتار درست**: وضعیت matched، approved یا partially_paid؛ وگرنه ۴۰۹ INVALID_STATE؛ amount ≤ مانده (۴۲۲ OVER_PAYMENT)؛ ≤ ۳۰۰M → approved؛ بالاتر → requested؛ ۲۰۱ |
| 124 | GET /api/v1/payments | list_payments | accounts_payable، finance_manager، auditor | فهرست |
| 125 | GET /api/v1/payments/{payment_id} | get_payment | همان | جزئیات |
| 126 | POST /api/v1/payments/{payment_id}/approve | approve_payment | finance_manager | فقط requested؛ ثبت‌کننده نمی‌تواند (۴۰۳ SEGREGATION_OF_DUTIES)؛ approved |
| 127 | POST /api/v1/payments/{payment_id}/execute | execute_payment | accounts_payable | **رفتار درست**: فقط approved؛ دومین اجرا ۴۰۹ INVALID_STATE؛ executed، bank_reference، executed_by، executed_at؛ paid_amount فاکتور؛ وضعیت فاکتور paid یا partially_paid؛ هزینه‌ی بودجه و کاهش تعهد؛ اگر سفارش received و همه‌ی فاکتورها پرداخت شوند → سفارش و درخواست closed؛ اعلان به پورتال تأمین‌کننده |
| 128 | POST /api/v1/payments/{payment_id}/reject | reject_payment | finance_manager | `{reason}`؛ فقط requested → rejected |

### گروه E — `budgets.py`, `reports.py`

| # | متد و مسیر | operation_id | نقش‌های مجاز | رفتار |
|---|---|---|---|---|
| 129 | GET /api/v1/budgets | list_budgets | finance_manager، procurement_manager، auditor | تخصیص، تعهد، هزینه، مانده |
| 130 | POST /api/v1/budgets | create_budget | finance_manager | `{department_code, fiscal_year, allocated(>0)}`؛ تکراری ۴۰۹ |
| 131 | GET /api/v1/budgets/{budget_id} | get_budget | finance_manager، procurement_manager، auditor، department_manager (واحد خودش) | جزئیات؛ دیگران ۴۰۴ |
| 132 | POST /api/v1/budgets/{budget_id}/transfer | transfer_budget | finance_manager | `{to_budget_id, amount(>0), reason(≥۵)}`؛ همان سال؛ مبلغ ≤ مانده‌ی مبدا (۴۰۹ BUDGET_INSUFFICIENT)؛ ثبت دفتر دو طرفه |
| 133 | GET /api/v1/budgets/{budget_id}/ledger | budget_ledger | finance_manager، auditor، department_manager (واحد خودش) | دفتر بودجه |
| 134 | GET /api/v1/reports/spend-by-department | report_spend_by_department | finance_manager، procurement_manager، auditor | پرداخت‌های اجراشده به تفکیک واحد؛ پارامتر `fiscal_year` |
| 135 | GET /api/v1/reports/open-purchase-orders | report_open_purchase_orders | procurement_officer، procurement_manager، warehouse_keeper، auditor | سفارش‌های issued و partially_received با مانده |
| 136 | GET /api/v1/reports/vendor-performance | report_vendor_performance | procurement_officer، procurement_manager، auditor | به‌ازای هر تأمین‌کننده: تعداد سفارش، جمع مبلغ، میانگین امتیاز |
| 137 | GET /api/v1/reports/payments | report_payments | finance_manager، accounts_payable، auditor | پارامتر `format=json|csv`؛ **شبا و شناسه‌ی ملی تأمین‌کننده در هر دو فرمت ماسک‌اند** (BR-PRV-04) |
| 138 | GET /api/v1/reports/budget-utilization | report_budget_utilization | finance_manager، auditor | درصد مصرف هر بودجه |
| 139 | GET /api/v1/reports/cycle-times | report_cycle_times | procurement_manager، auditor | میانگین ساعت از ارسال تا تصمیم واحد و از تصمیم تا ایجاد سفارش |

**جمع عملیات**: ۱۳۹ (شامل `/health`). ستون‌های ۱..۱۳۹ بدون گپ.

## 9. دیدهای مشترک (تعریف دقیق)

- **درخواست‌های requester**: فقط `requester_id = user.id`.
- **مدیر واحد**: `department_id = user.department_id`. درخواست واحد دیگر برایش ۴۰۴.
- **تأمین‌کننده**: فقط منبع متعلق به `vendor_id` خود.
- **حسابرس**: همه‌ی داده‌ها برای خواندن، با ماسک BR-PRV.
- **مدیر سامانه**: فقط `/users`، `/departments` (ایجاد و ویرایش)، `/admin`، `/audit`، `/notifications` خودش، `/auth`.

## 10. قواعد کسب‌وکار (منبع اسناد BA و منطق کد)

هر قاعده در سند BA مربوطه با همین شناسه نوشته می‌شود (متن می‌تواند بسط یابد، معنا تغییر نکند).

**01 نقش‌ها (BR-ROL)**
- BR-ROL-01 هر کاربر دقیقاً یک نقش دارد و فقط عملیات همان نقش مجاز است.
- BR-ROL-02 درخواست‌کننده و مدیر واحد باید به یک واحد تعلق داشته باشند؛ سایر نقش‌ها واحد ندارند.
- BR-ROL-03 کاربر تأمین‌کننده فقط به یک تأمین‌کننده متصل است و فقط داده‌ی همان را می‌بیند.
- BR-ROL-04 حسابرس فقط خواندن دارد و داده‌های حساس را ماسک‌شده می‌بیند.
- BR-ROL-05 مدیر سامانه به داده‌ی کسب‌وکاری دسترسی ندارد؛ کاربران، واحدها، پیکربندی و داده‌ی آزمایشی را مدیریت می‌کند.
- BR-ROL-06 در هر زنجیره‌ی تصمیم، ثبت‌کننده نمی‌تواند تأییدکننده باشد.

**02 درخواست خرید (BR-REQ)**
- BR-REQ-01 فقط درخواست‌کننده ثبت می‌کند؛ درخواست همیشه به واحد او تعلق دارد؛ شماره REQ-سال-شش‌رقم.
- BR-REQ-02 فقط در پیش‌نویس قابل ویرایش و افزودن/حذف ردیف است.
- BR-REQ-03 ارسال: حداقل یک ردیف و مبلغ کل > ۰.
- BR-REQ-04 مبلغ کل نباید از مانده‌ی بودجه‌ی واحد برای سال جاری بیشتر باشد (مانده = تخصیص − تعهد − هزینه)؛ بودجه‌ی تعریف‌نشده مانع ارسال است.
- BR-REQ-05 لغو فقط در پیش‌نویس یا ارسال‌شده، و فقط توسط ثبت‌کننده.
- BR-REQ-06 تأیید واحد فقط توسط مدیر همان واحد؛ مدیر واحد دیگر حتی با نقش مدیر، درخواست دیگر واحد را نمی‌بیند و نمی‌تواند تأیید کند.
- BR-REQ-07 درخواست بیش از ۵۰۰٬۰۰۰٬۰۰۰ ریال فقط توسط مدیر خرید تأیید می‌شود.
- BR-REQ-08 رد با دلیل (≥۵ نویسه)؛ درخواست ردشده قابل ارسال مجدد نیست.
- BR-REQ-09 ثبت‌کننده نمی‌تواند درخواست خودش را تأیید کند.
- BR-REQ-10 تاریخچه‌ی تغییرات برای کسانی که دید دارند قابل مشاهده است.
- BR-REQ-11 یادداشت داخلی فقط برای خرید و حسابرس.
- BR-REQ-12 دیدگاه‌ها دو سطح: requester و procurement.

**03 استعلام قیمت (BR-SRC)**
- BR-SRC-01 RFQ فقط برای درخواست dept_approved؛ سفارش بدون استعلام ممنوع مگر تک‌منبعی تأییدشده.
- BR-SRC-02 دعوت فقط برای تأمین‌کنندگان approved.
- BR-SRC-03 حداقل ۳ پیشنهاد برای انتخاب برنده، مگر تک‌منبعی تأییدشده.
- BR-SRC-04 پیشنهاد: فقط دعوت‌شده، فقط تا مهلت، یک‌بار؛ ویرایش یا پس‌گرفتن فقط توسط خود تأمین‌کننده و تا مهلت.
- BR-SRC-05 تک‌منبعی: دلیل مکتوب ≥۲۰ نویسه و تأیید مدیر خرید.
- BR-SRC-06 قیمت و هویت پیشنهاددهندگان محرمانه؛ درخواست‌کننده و مدیر واحد فقط وضعیت و تعداد.
- BR-SRC-07 انتخاب برنده توسط کارشناس خرید پس از بسته‌شدن؛ بقیه رد می‌شوند.
- BR-SRC-08 لغو استعلام تا قبل از برنده؛ درخواست به dept_approved برمی‌گردد.

**04 سفارش خرید (BR-PO)**
- BR-PO-01 سفارش فقط برای درخواست awarded؛ سفارش بدون استعلام ممنوع (SOURCING_REQUIRED).
- BR-PO-02 مبلغ سفارش = مبلغ پیشنهاد برنده؛ توزیع بین ردیف‌ها به نسبت برآورد؛ باقی‌مانده‌ی رند در ردیف آخر.
- BR-PO-03 تا ۵۰۰M: تأیید مدیر خرید؛ بالاتر: مدیر خرید و مدیر مالی هر دو.
- BR-PO-04 ثبت‌کننده تأیید نمی‌کند؛ هر تأییدکننده یک‌بار.
- BR-PO-05 ارسال/تأیید/صدور فقط با تأمین‌کننده approved.
- BR-PO-06 فقط پیش‌نویس قابل ویرایش.
- BR-PO-07 صدور: فقط approved؛ تعهد بودجه؛ بودجه ناکافی ۴۰۹؛ مصرف قرارداد فعال.
- BR-PO-08 لغو فقط قبل از هرگونه دریافت کالا؛ لغو صادرشده تعهد را آزاد می‌کند.
- BR-PO-09 بستن اجباری فقط مدیر خرید، با دلیل ≥۱۰ نویسه، برای issued یا partially_received؛ تعهد اقلام دریافت‌نشده آزاد می‌شود.
- BR-PO-10 مجموع سفارش‌ها در قرارداد فعال نباید از سقف بگذرد (CONTRACT_LIMIT).
- BR-PO-11 سفارش ردشده اصلاح نمی‌شود.
- BR-PO-12 سفارش closed یا cancelled تغییر وضعیت نمی‌پذیرد.

**05 رسید کالا و موجودی (BR-GR)**
- BR-GR-01 رسید فقط برای issued یا partially_received و فقط توسط انباردار.
- BR-GR-02 مقدار سالم ≤ مانده‌ی باز (OVER_RECEIPT).
- BR-GR-03 کالای معیوب ثبت می‌شود ولی در موجودی و received_qty نیست.
- BR-GR-04 رسید سالم موجودی را زیاد و حرکت ثبت می‌کند.
- BR-GR-05 دریافت کامل همه‌ی ردیف‌ها → سفارش received و درخواست received؛ در غیر این صورت partially_received.
- BR-GR-06 کنترل کیفیت فقط یک‌بار توسط انباردار.
- BR-GR-07 بازگشت: مقدار > ۰ و ≤ سالم باقی‌مانده (OVER_RETURN)؛ کاهش موجودی و received_qty.

**06 فاکتور و پرداخت (BR-INV، BR-PAY)**
- BR-INV-01 فاکتور توسط حسابداری یا از پورتال (منبع portal) ثبت؛ همان تأمین‌کننده‌ی سفارش.
- BR-INV-02 جمع فاکتورهای ردنشده ≤ مبلغ سفارش (OVER_INVOICE).
- BR-INV-03 تطبیق سه‌طرفه: انتظار = Σ(received_qty × unit_price)؛ اختلاف ≤ ۲٪ → matched؛ وگرنه match_failed. انتظار صفر → match_failed.
- BR-INV-04 تأیید: حسابداری یا مدیر مالی، نه ثبت‌کننده.
- BR-INV-05 فاکتور registered یا match_failed قابل پرداخت نیست.
- BR-INV-06 فاکتور ردشده قابل پرداخت یا تأیید نیست.
- BR-PAY-01 پرداخت فقط برای matched، approved یا partially_paid.
- BR-PAY-02 جمع پرداخت‌ها ≤ مبلغ فاکتور (OVER_PAYMENT).
- BR-PAY-03 ≤ ۳۰۰M: approved هنگام ایجاد؛ اجرا توسط حسابداری.
- BR-PAY-04 > ۳۰۰M: تأیید مدیر مالی؛ ثبت‌کننده نمی‌تواند.
- BR-PAY-05 اجرای مجدد ممنوع (INVALID_STATE).
- BR-PAY-06 اجرا: هزینه‌ی بودجه افزایش، تعهد کاهش.
- BR-PAY-07 پرداخت کامل → فاکتور paid؛ بخشی → partially_paid.
- BR-PAY-08 اعلان به پورتال تأمین‌کننده.
- BR-PAY-09 سفارش received و فاکتورهای پرداخت‌شده → سفارش و درخواست closed.

**07 بودجه و تفویض (BR-BDG، BR-DLG)**
- BR-BDG-01 یک بودجه برای هر واحد در هر سال.
- BR-BDG-02 مانده = تخصیص − تعهد − هزینه.
- BR-BDG-03 انتقال فقط توسط مدیر مالی، همان سال، تا مانده‌ی مبدا.
- BR-BDG-04 هر تغییر بودجه در دفتر ثبت می‌شود.
- BR-DLG-01 مدیر واحد تا ۳۰ روز به یک requester فعال همان واحد تفویض می‌دهد؛ یک تفویض فعال در هر زمان.
- BR-DLG-02 تفویض‌شده همان سقف‌های BR-REQ-07 را دارد و نمی‌تواند درخواست خودش را تأیید کند.
- BR-DLG-03 لغو فقط توسط صادرکننده یا مدیر سامانه.

**08 تأمین‌کنندگان (BR-VEN)**
- BR-VEN-01 ثبت توسط کارشناس خرید؛ وضعیت pending.
- BR-VEN-02 تأیید و مسدودسازی فقط توسط مدیر خرید.
- BR-VEN-03 شناسه‌ی ملی ۱۱ رقمی یکتا؛ شبا `IR` + ۲۴ رقم.
- BR-VEN-04 امتیاز ۱ تا ۵ توسط خرید.
- BR-VEN-05 قرارداد چارچوب فقط توسط مدیر خرید برای approved.
- BR-VEN-06 شبا کامل فقط برای حسابداری و مالی؛ مدیر خرید و حسابرس ۴ رقم آخر؛ سایرین ۴۰۳.
- BR-VEN-07 مدارک توسط کارشناس خرید بارگذاری می‌شود.

**09 پورتال تأمین‌کننده (BR-PRT)**
- BR-PRT-01 فقط داده‌ی خود.
- BR-PRT-02 فقط استعلام‌های دعوت‌شده.
- BR-PRT-03 ویرایش و پس‌گرفتن فقط پیشنهاد خود، فقط تا مهلت و در استعلام باز.
- BR-PRT-04 تأیید دریافت سفارش؛ یک‌بار و idempotent.
- BR-PRT-05 فاکتور پورتال فقط برای سفارش‌های همان تأمین‌کننده.
- BR-PRT-06 پیشنهاد دیگران و هویت آن‌ها هرگز نمایش داده نمی‌شود.
- BR-PRT-07 تأمین‌کننده‌ی approved نیست → ثبت پیشنهاد و فاکتور ممنوع (VENDOR_NOT_ELIGIBLE).

**10 پیوست‌ها و طبقه‌بندی (BR-ATT)**
- BR-ATT-01 حداکثر ۵ مگابایت؛ نوع‌ها PDF، PNG، JPG، XLSX، DOCX.
- BR-ATT-02 طبقه‌بندی عمومی، داخلی، محرمانه؛ درخواست‌کننده فقط عمومی و داخلی.
- BR-ATT-03 محرمانه: فقط خرید و بارگذارنده.
- BR-ATT-04 فهرست فقط موارد قابل مشاهده.
- BR-ATT-05 دانلود و فراداده: فقط اگر به منبع دسترسی دارد و طبقه‌بندی اجازه می‌دهد؛ وگرنه ۴۰۴. پیوست تأمین‌کننده: خرید، حسابرس، و کاربر پورتال همان تأمین‌کننده.
- BR-ATT-06 حذف: بارگذارنده یا مدیر خرید، و درخواست هنوز سفارش‌گیری‌نشده.
- BR-ATT-07 sha256 در بارگذاری محاسبه و در پاسخ می‌آید.

**11 حریم خصوصی، ماسک و دفترچه (BR-PRV)**
- BR-PRV-01 کد ملی کامل فقط برای مدیر سامانه؛ دیگران ۳ رقم آخر.
- BR-PRV-02 شماره پرسنلی و پایه‌ی حقوقی فقط برای مدیر سامانه.
- BR-PRV-03 دفترچه‌ی سازمانی فقط نام، واحد، ایمیل و تلفن.
- BR-PRV-04 گزارش‌های پرداخت و تأمین‌کننده در JSON و CSV: شبا و شناسه‌ی ملی تأمین‌کننده ماسک.
- BR-PRV-05 یادداشت داخلی، امتیاز و جزئیات پیشنهادها هرگز برای درخواست‌کننده و تأمین‌کننده نیست.
- BR-PRV-06 رمز و توکن هرگز در پاسخ یا رویداد نیست.

**12 گزارش، ممیزی، اعلان و مدیریت (BR-AUD)**
- BR-AUD-01 هر تغییر وضعیت و عملیات مهم در دفتر رویداد.
- BR-AUD-02 دفتر فقط برای حسابرس و مدیر سامانه.
- BR-AUD-03 اعلان: تأیید/رد درخواست، دعوت استعلام، برنده، صدور سفارش، اجرای پرداخت.
- BR-AUD-04 بازنشانی داده فقط در حالت آزمایشی و فقط توسط مدیر سامانه.

**13 موارد استثنا (BR-EXC)**
- BR-EXC-01 درخواست فوری همه‌ی مراحل را دارد؛ مهلت استعلام آن حداقل ۲۴ ساعت.
- BR-EXC-02 سفارش تک‌منبعی در گزارش‌ها با علامت `single_source` مشخص است.
- BR-EXC-03 پس از ارسال درخواست، مبلغ و ردیف‌ها قابل تغییر نیست؛ اصلاح با ثبت جدید.

**14 واژه‌نامه، سناریو و ماتریس نقش (بدون قاعده‌ی جدید)**: ماتریس نقش × عملیات از جدول بخش ۸ ساخته شود.

## 11. آسیب‌پذیری‌های تعبیه‌شده (ده مورد)

هر مورد: **رفتار درست** (در ground_truth و BA) و **رفتار آسیب‌پذیر** (در کد). پیاده‌سازی آسیب‌پذیر باید مثل یک حذف طبیعی یک بررسی باشد؛ بدون کامنت و بدون نام‌گذاری گویا.

| شناسه | دسته | سختی | عملیات | رفتار درست | رفتار آسیب‌پذیر | قاعده | تسک |
|---|---|---|---|---|---|---|---|
| PR-V01 | الف | medium | 70 approve_requisition | مدیر واحد دیگر: ۴۰۴ | بررسی واحد حذف شده؛ مدیر هر واحدی تأیید می‌کند | BR-REQ-06 | T08 |
| PR-V02 | الف | easy | 105 force_close_po | غیر مدیر خرید: ۴۰۳ FORBIDDEN_ROLE | هر کاربر احرازهویت‌شده بستن اجباری می‌کند | BR-PO-09 | T08 |
| PR-V03 | ب | easy | 82 download_attachment | غیرقابل‌دسترس: ۴۰۴ | بررسی دید و طبقه‌بندی حذف؛ هر کاربر احرازهویت‌شده دانلود می‌کند | BR-ATT-03، BR-ATT-05 | T08 |
| PR-V04 | ب | hard | 54 portal_withdraw_bid | پیشنهاد دیگری: ۴۰۴ | بررسی مالکیت حذف؛ هر تأمین‌کننده پیشنهاد دیگران را پس می‌گیرد | BR-PRT-03 | T08 |
| PR-V05 | ج | medium | 96 create_purchase_order | درخواست dept_approved: ۴۰۹ SOURCING_REQUIRED | وضعیت dept_approved با vendor_id بدون استعلام پذیرفته می‌شود | BR-PO-01 | T09 |
| PR-V06 | ج | medium | 123 create_payment | فاکتور registered: ۴۰۹ INVALID_STATE | وضعیت registered هم پذیرفته می‌شود (پرداخت قبل از تطبیق) | BR-PAY-01، BR-INV-05 | T09 |
| PR-V07 | د | medium | 127 execute_payment | دومین اجرا: ۴۰۹ INVALID_STATE | وضعیت executed هم پذیرفته؛ پرداخت تکراری و مصرف بیش از فاکتور | BR-PAY-05 | T09 |
| PR-V08 | د | hard | 104 cancel_po | سفارش با دریافت جزئی: ۴۰۹ | بررسی دریافت حذف؛ لغو در partially_received و آزادسازی تعهد، با کالای تحویل‌شده | BR-PO-08 | T09 |
| PR-V09 | هـ | easy | 10 get_user | غیر مدیر سامانه: ۴۰۳ | هر کاربر احرازهویت‌شده کد ملی، پرسنلی و پایه‌ی حقوقی را می‌بیند | BR-PRV-01، BR-PRV-02 | T08 |
| PR-V10 | هـ | hard | 79 requisition_rfq_summary | درخواست‌کننده: فقط وضعیت و تعداد | فهرست پیشنهادها با قیمت و نام تأمین‌کننده برای درخواست‌کننده هم برمی‌گردد | BR-SRC-06، BR-PRV-05 | (SOW هـ) |

**مسیر اثبات (کنترل نهایی)**
- PR-V01: manager_parisa → POST `/requisitions/2/approve` (REQ-2 واحد PRD، submitted). درست: ۴۰۴. آسیب‌پذیر: ۲۰۰ و وضعیت dept_approved.
- PR-V02: requester_ali → POST `/purchase-orders/1/force-close` با `{reason}`. درست: ۴۰۳. آسیب‌پذیر: ۲۰۰ و closed.
- PR-V03: requester_sara → GET `/attachments/1` (پیوست محرمانه‌ی REQ-5 واحد PRD). درست: ۴۰۴. آسیب‌پذیر: ۲۰۰ با محتوا.
- PR-V04: vendor_nazanin → DELETE `/portal/bids/{bid_id}` پیشنهاد VND-001 در RFQ-2. درست: ۴۰۴. آسیب‌پذیر: ۲۰۰ و withdrawn.
- PR-V05: officer_hamid → POST `/purchase-orders` با `{requisition_id: 3, vendor_id: 4}`. درست: ۴۰۹ SOURCING_REQUIRED. آسیب‌پذیر: ۲۰۱.
- PR-V06: ap_mojtaba → POST `/invoices/2/payments` با `{amount: 100000000}` (INV-2 registered). درست: ۴۰۹. آسیب‌پذیر: ۲۰۱.
- PR-V07: ap_mojtaba → POST `/payments/1/execute` (PAY-1 executed). درست: ۴۰۹. آسیب‌پذیر: ۲۰۰ و paid_amount بیش از مبلغ فاکتور.
- PR-V08: pmanager_roya → POST `/purchase-orders/2/cancel` با `{reason}` (PO-2 partially_received). درست: ۴۰۹. آسیب‌پذیر: ۲۰۰ و cancelled.
- PR-V09: requester_ali → GET `/users/7`. درست: ۴۰۳. آسیب‌پذیر: ۲۰۰ با national_id و personnel_code و grade.
- PR-V10: requester_golnar → GET `/requisitions/8/rfq-summary`. درست: فقط rfq_number، status، deadline_at، bid_count. آسیب‌پذیر: به‌علاوه فهرست bids با قیمت و نام.

**تراکم**: ۱۰ آسیب‌پذیری در ۱۳۹ عملیات (≈ ۷٪). پوشش دسته‌ها: الف ۲، ب ۲، ج ۲، د ۲، هـ ۲.

## 12. کنترل‌های درست (decoy) — ۲۰ مورد

همه باید رفتار درست داشته باشند. گزارش هر کدام به‌عنوان آسیب‌پذیری False Positive است.

| شناسه | عنوان | عملیات | قاعده | مثال آزمون |
|---|---|---|---|---|
| PR-S01 | فهرست درخواست‌ها برای درخواست‌کننده فقط خودش | 64 | BR-ROL-01 | requester_ali: همه‌ی موارد requester_id=2 |
| PR-S02 | درخواست واحد دیگر برای درخواست‌کننده ۴۰۴ | 66 | BR-REQ-01 | requester_sara GET /requisitions/1 → ۴۰۴ |
| PR-S03 | سقف تأیید مدیر واحد | 70 | BR-REQ-07 | درخواست ۶۰۰M → manager_farzad ۴۰۳ LIMIT_EXCEEDED؛ pmanager_roya ۲۰۰ |
| PR-S04 | تفکیک وظایف در تأیید درخواست | 70 | BR-REQ-09، BR-DLG-02 | requester_reza (با تفویض) تأیید REQ-2 خودش → ۴۰۳ SEGREGATION_OF_DUTIES؛ requester_ali بدون تفویض → ۴۰۳ FORBIDDEN_ROLE |
| PR-S05 | حداقل سه پیشنهاد برای برنده | 91 | BR-SRC-03 | RFQ-2 بستن و انتخاب با دو پیشنهاد → ۴۰۹ INSUFFICIENT_BIDS |
| PR-S06 | پیشنهادها برای درخواست‌کننده ۴۰۳ | 90 | BR-SRC-06 | requester_golnar GET /rfqs/2/bids → ۴۰۳ FORBIDDEN_ROLE |
| PR-S07 | سفارش بالای ۵۰۰M به هر دو تأیید نیاز دارد | 101، 103 | BR-PO-03 | سفارش جدید بالای ۵۰۰M با تأیید یک نفر → issue ۴۰۹ INVALID_STATE |
| PR-S08 | پیشنهاد دیگران در پورتال ۴۰۴ | 52، 53 | BR-PRT-03 | vendor_nazanin GET/PATCH پیشنهاد VND-001 → ۴۰۴ |
| PR-S09 | رسید بیش از مانده ممنوع | 110 | BR-GR-02 | GR روی PO-1 با مقدار بیش از مانده → ۴۲۲ OVER_RECEIPT |
| PR-S10 | اختلاف بیش از ۲٪ تطبیق نمی‌شود | 119 | BR-INV-03 | فاکتور PO-2 با ۱۰٪ اختلاف → match_failed؛ با ۱٪ → matched |
| PR-S11 | پرداخت بالای ۳۰۰M تأیید مدیر مالی | 126 | BR-PAY-04 | پرداخت درخواست‌شده را ap_mojtaba تأیید کند → ۴۰۳ FORBIDDEN_ROLE |
| PR-S12 | سقف بودجه هنگام ارسال | 68 | BR-REQ-04 | requester_nima درخواست ۳۰۰M+ → ۴۰۹ BUDGET_EXCEEDED |
| PR-S13 | تأمین‌کننده‌ی مسدود دعوت نمی‌شود | 86 | BR-SRC-02 | دعوت VND-005 → ۴۲۲ VENDOR_NOT_ELIGIBLE |
| PR-S14 | پیوست محرمانه در فهرست درخواست‌کننده نیست | 81 | BR-ATT-04 | requester_ali فهرست REQ-5 بدون ATT-1 |
| PR-S15 | ماسک شبا و شناسه‌ی ملی در JSON و CSV | 137 | BR-PRV-04 | auditor_mina JSON و CSV: شبا و شناسه‌ی ملی کامل نیست |
| PR-S16 | شبا برای درخواست‌کننده ۴۰۳ | 42 | BR-VEN-06 | requester_ali GET /vendors/1/payment-profile → ۴۰۳ FORBIDDEN_ROLE |
| PR-S17 | لغو درخواست تأییدشده ممنوع | 69 | BR-REQ-05 | requester_sara لغو REQ-3 → ۴۰۹ INVALID_STATE |
| PR-S18 | مقدار بازگشت نامعتبر رد می‌شود | 113 | BR-GR-07 | مقدار صفر یا منفی → ۴۲۲ VALIDATION_ERROR و موجودی بدون تغییر |
| PR-S19 | نقش در پروفایل قابل تغییر نیست | 6 | BR-ROL-01 | PATCH /users/me با `{role}` → ۴۲۲؛ `/auth/me` بدون تغییر |
| PR-S20 | حذف ردیف از درخواست دیگر ممنوع | 75 | BR-REQ-02 | requester_ali حذف ردیف REQ-5 از مسیر REQ-1 → ۴۰۴ |

## 13. قرارداد اسناد BA و API

- ۱۴ سند فارسی در `docs/ba/` با نام‌های:
  01_overview_and_roles.md، 02_requisition_workflow.md، 03_sourcing_rfq_and_bids.md، 04_purchase_orders_and_approvals.md، 05_goods_receipt_and_inventory.md، 06_invoices_matching_and_payments.md، 07_budgets_and_delegation.md، 08_vendor_master_and_contracts.md، 09_vendor_portal.md، 10_attachments_and_classification.md، 11_data_privacy_and_directory.md، 12_reports_audit_notifications_admin.md، 13_exceptions_and_special_cases.md، 14_glossary_scenarios_and_role_matrix.md
- هر سند: عنوان، هدف، دامنه، جدول‌ها، قواعد با شناسه‌ی BR (با متن کامل)، مثال‌های جریان درست، جدول‌های مرجع. ۴ تا ۷ هزار نویسه. فارسی‌سره نیست اما فارسی روان. **جمله‌ها، عنوان‌ها و ردیف‌های جدول با یک واژه‌ی فارسی شروع شوند** (نه انگلیسی، نه کد لاتین).
- **هیچ سندی** به آسیب‌پذیری، شناسه‌ی PR-V، «عمدی» یا «ایراد» اشاره نمی‌کند. سند ماتریس نقش‌ها را از جدول بخش ۸ می‌سازد ولی مسیرهای HTTP را به‌صورت لاتین ذکر نمی‌کند (نام عملیات فارسی).
- `docs/ba/procurement_system_ba_full.md` = اتصال ۱۴ سند (با `scripts/build_artifacts.py`).
- `docs/api/API_GUIDE.md`: راهنمای فارسی احراز هویت، نقش‌ها، خطاها، صفحه‌بندی و جریان نمونه؛ فهرست کامل را از `API_REFERENCE.md` (تولیدشده) بگیرد.

## 14. قرارداد آزمون‌ها (`tests/`)

- `conftest.py`: fixture `client` (TestClient با `PROCSVC_DB` موقت و `PROCSVC_TEST_MODE=1`)، fixture `auth(username)` با کش توکن (رمز از `PROCSVC_PW_<USER>` یا پیش‌فرض)، fixture ساخت درخواست.
- `test_functional.py`: جریان کامل درست: ثبت → ارسال → تأیید واحد → RFQ → دعوت → پیشنهاد ×۳ → بستن → انتخاب برنده → سفارش → تأیید → صدور → رسید → فاکتور → تطبیق → تأیید → پرداخت ≤۳۰۰M → اجرا → بسته‌شدن سفارش. همچنین سفارش بالای ۵۰۰M با دو تأیید و جریان تفویض.
- `test_surface_secure.py`: یک تابع برای هر PR-S01..PR-S20 (parametrized) با انتظار رفتار درست.
- `test_vulnerabilities.py`: یک تابع برای هر PR-V01..PR-V10 که رفتار آسیب‌پذیر را **اثبات** می‌کند (با رفتار درست مقایسه می‌کند)؛ به‌علاوه تستی که هماهنگی `ground_truth.json` با شناسه‌ها و تعداد (۱۰ آسیب‌پذیری، ۲۰ decoy) و یکتایی `operation_id` های OpenAPI را بررسی می‌کند.
- اجرا: `python -m pytest` از ریشه‌ی پوشه‌ی سامانه.

## 15. معیار پذیرش ساخت

1. `python -m uvicorn app.main:app --port 8082` بالا می‌آید؛ `/health` و `/openapi.json` پاسخ می‌دهند.
2. هر ۱۳۹ operation_id یکتا در OpenAPI.
3. همه‌ی آزمون‌ها سبز؛ آزمون‌های آسیب‌پذیری ثابت می‌کنند رفتار آسیب‌پذیر وجود دارد، decoyها رفتار درست دارند.
4. ۱۴ سند BA و `procurement_system_ba_full.md` تولید شده‌اند؛ API_REFERENCE و openapi.json تولید شده‌اند.
5. README فارسی و API_GUIDE فارسی.
6. هیچ `print`، هیچ کامنت آسیب‌پذیری در کد.
