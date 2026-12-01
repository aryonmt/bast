# راهنمای استفاده از API سامانه‌ی تسهیلات بانکی

مرجع کامل مسیرها در `API_REFERENCE.md` (تولیدشده) و `openapi.json` است؛ این سند مفاهیم مشترک و ترتیب فراخوانی‌ها را شرح می‌دهد. نسخه‌ی تعاملی روی `/docs` است.

## ۱. قواعد عمومی

- پایه‌ی مسیر: `/api/v1`. قالب بدنه و پاسخ: JSON (به‌جز خروجی CSV گزارش).
- احراز هویت: `POST /api/v1/auth/login` با `{"username","password"}` توکن Bearer می‌دهد و باید در هدر `Authorization: Bearer <token>` بیاید. توکن ۸ ساعت اعتبار دارد. مسیرهای عمومی: `login`، `GET /products`، `GET /branches`، `GET /branches/{id}` و `/health`.
- هویت و نقش از روی توکن خوانده می‌شود؛ نقش‌ها در سند BA ۰۱ آمده‌اند. نقش کاربر در `GET /auth/me` هم هست.
- شناسه‌ها عدد صحیح خودافزایش‌اند. مبلغ‌ها عدد صحیح تومان‌اند. زمان‌ها ISO-8601 UTC‌اند.
- صفحه‌بندی: `page` (از ۱) و `page_size` (حداکثر ۱۰۰) در فهرست پرونده‌ها؛ بقیه‌ی فهرست‌ها `limit` یا بدون صفحه‌بندی‌اند.

## ۲. قالب خطا

```json
{"detail": "پیام فارسی", "code": "WORKFLOW_STATE"}
```

| وضعیت HTTP | معنی رایج | نمونه‌ی `code` |
|---|---|---|
| 401 | توکن نیست یا نامعتبر است | `UNAUTHENTICATED`، `BAD_CREDENTIALS` |
| 403 | نقش مجاز نیست یا قاعده‌ی کسب‌وکار اجازه نمی‌دهد | `FORBIDDEN_ROLE`، `NOT_OWNER`، `AUTHORITY_LIMIT`، `SEGREGATION_OF_DUTIES`، `WAIVER_LIMIT` |
| 404 | منبع وجود ندارد یا برای شما قابل دیدن نیست | `NOT_FOUND` |
| 409 | وضعیت جاری اجازه‌ی این عملیات را نمی‌دهد | `WORKFLOW_STATE`، `ALREADY_PAID`، `OUT_OF_ORDER`، `MAX_GUARANTORS`، `PENDING_EXISTS` |
| 422 | داده‌ی ورودی یا قاعده‌ی مبلغ نامعتبر است | `CEILING_EXCEEDED`، `NOT_ELIGIBLE`، `AMOUNT_MISMATCH`، `DAILY_LIMIT`، `INSUFFICIENT_FUNDS` |

خطای اعتبارسنجی ساختار بدنه توسط FastAPI با قالب استاندارد `detail: [ ... ]` برمی‌گردد.

## ۳. گروه‌های API

| tag | کاربرد |
|---|---|
| auth | ورود، خروج، تغییر رمز، نشست‌ها |
| users | ویرایش اطلاعات تماس خود کاربر |
| catalog | محصولات و نرخ‌ها |
| credit | خلاصه‌ی اعتبار مشتری و گزارش اعتباری کارکنان |
| applications | ثبت، ویرایش، ارسال، انصراف، ضامن، وثیقه، قرارداد |
| workflow | بررسی اعتباری، تأیید، رد، امضا، واریز تکی و گروهی |
| repayment | اقساط، پرداخت، تخفیف تسویه، تسویه‌ی کامل |
| servicing | تاریخچه، یادداشت، پرداخت‌ها، صورت‌حساب، جریمه، بخشودگی، بازساخت |
| queues | صف کاری هر نقش |
| accounts | حساب، تراکنش، انتقال، مسدودسازی |
| customers | پروفایل و جست‌وجوی مشتریان |
| documents | مدارک KYC |
| notifications | اعلان‌ها |
| support | تیکت و پیام |
| branches | شعبه‌ها و آمار |
| reports | گزارش تسهیلات و پرتفوی |
| audit | دفتر ممیزی |
| admin | کاربران، پیکربندی و بازنشانی داده‌ی آزمایشی |

## ۴. ترتیب فراخوانی‌های رایج

**چرخه‌ی کامل یک وام** (نقش‌ها در پرانتز):

1. `login` (همه) → `GET /customers/me/credit-summary` (مشتری) برای دیدن ظرفیت.
2. `POST /applications` (مشتری) → وضعیت `draft`؛ اختیاری: `add_guarantor`، `add_collateral`، `upload_document`.
3. `POST /applications/{id}/submit` (مشتری) → `submitted`.
4. `GET /queues/credit-review` و `POST /applications/{id}/credit-review` (کارشناس) → `credit_reviewed`.
5. برای مبلغ بالای ۳۰۰ میلیون: `GET /queues/collateral` و `POST /collaterals/{id}/decision` (ارزیاب).
6. `GET /queues/approval` و `POST /applications/{id}/approve` (مدیر) → `approved`.
7. `POST /applications/{id}/sign-contract` (مشتری) → `contract_signed`؛ قرارداد با `GET /applications/{id}/contract`.
8. `GET /queues/disbursement` و `POST /applications/{id}/disburse` (خزانه) → `disbursed` و اقساط ساخته می‌شوند.
9. `GET /applications/{id}/installments` و `POST /installments/{id}/pay` (مشتری).
10. پایان: پرداخت آخرین قسط یا `request_early_settlement` + `settle_loan` → `closed`.

**ثبت به نیابت:** کارشناس یا مدیر شعبه `POST /applications` را با `customer_id` می‌فرستد؛ `GET /customers?q=` برای یافتن مشتری.

**خدمات بعد از واریز:** `get_loan_statement`، `get_penalties`، `grant_penalty_waiver`، `create_restructure_request` و `decide_restructure_request`.

**پشتیبانی:** `create_ticket` → `post_ticket_message` (کارکنان) → `close_ticket`.

## ۵. محدودیت‌ها

- بدون عملیات DELETE؛ حذف با تغییر وضعیت انجام می‌شود.
- واریز گروهی حداکثر ۲۰ پرونده در هر درخواست دارد.
- بازنشانی داده‌ی آزمایشی همه‌ی توکن‌ها را باطل می‌کند.
- ترتیب ثبت نمونه‌ی داده: پرونده‌های ۱ تا ۵، حساب‌های ۱ تا ۸، مدارک ۱ تا ۴، تیکت‌های ۱ و ۲.
