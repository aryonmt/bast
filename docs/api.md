# سرویس REST

## چرا

سرویس از طریق REST قابل فراخوانی است تا Pipeline یا هر ابزار CI دیگر بتواند تست را شروع کند، وضعیت را بپرسد و کد خروج را بخواند. سرویس روی یک worker اجرا می‌شود و یک اجرای فعال دارد (تصمیم ۱۳ در `decisions.md`). سرویس را فقط داخل شبکه‌ی داخلی Pipeline در دسترس بگذارید.

## راه‌اندازی

دستور زیر را از ریشه‌ی ریپو اجرا کنید. مقدار `BAST_SERVICE_TOKEN` باید در `.env` باشد؛ اگر خالی باشد سرویس بالا نمی‌آید.

```powershell
uv run uvicorn src.entrypoints.api.app:create_app --factory --host 127.0.0.1 --port 8000 --workers 1
```

## متغیرهای محیطی

| نام | معنی |
|---|---|
| متغیر `BAST_SERVICE_TOKEN` | توکن تأیید هویت؛ خالی یعنی سرویس بالا نمی‌آید |
| متغیر `BAST_TARGET_ALLOWLIST` | فهرست جداشده با کاما از سامانه‌های مجاز به شکل `host:port` (فقط https) یا `http://host:port`؛ خالی یعنی هیچ هدفی پذیرفته نمی‌شود |
| متغیر `BAST_PASSWORD_ENV_PREFIX` | پیشوند اجباری نام متغیرهای رمز حساب‌های تست؛ پیش‌فرض `BAST_PW_` |
| متغیر `BAST_MAX_DOCUMENT_BYTES` | بیشینه‌ی حجم سند بر حسب بایت UTF-8 |

## مسیرها

همه‌ی مسیرهای `/v1` نیاز به سربرگ `Authorization: Bearer <token>` دارند. مسیر `GET /healthz` بدون توکن است.

| کار | مسیر | پاسخ موفق | خطاها |
|---|---|---|---|
| شروع اجرا | `POST /v1/runs` | `202` با `run_id` و وضعیت `QUEUED` | `401`، `403`، `409`، `422` |
| وضعیت اجرا | `GET /v1/runs/{run_id}` | `200` با وضعیت، مرحله‌ی فعلی، نتیجه‌ی مرحله‌ها و ورودی‌های اجرا (`target`، `document`، `build`) | `401`، `404` |
| گزارش | `GET /v1/runs/{run_id}/report` | `200` با `summary.json` | `401`، `404`، `409` با `REPORT_NOT_READY` |
| لغو | `POST /v1/runs/{run_id}/cancel` | `202` با وضعیت فعلی | `401`، `404`، `409` با `RUN_ALREADY_FINISHED` |

خطاها همیشه این شکل را دارند: `{"code": "...", "message": "..."}`.

## بدنه‌ی شروع اجرا

```json
{
  "target": {"base_url": "https://orders-qa.internal:8443"},
  "accounts": [
    {"role": "customer", "username": "alice", "password_env": "BAST_PW_ALICE"},
    {"role": "manager", "username": "mina", "password_env": "BAST_PW_MINA"}
  ],
  "api_docs": {"openapi_url": "https://orders-qa.internal:8443/openapi.json"},
  "build": {"build_id": "20261124.3", "version": "1.8.0", "environment": "qa"},
  "document": {"doc_id": "orders-ba", "version": "7", "markdown": "..."},
  "run_level": "qa",
  "gate": {"fail_on_severity": "medium", "potential_policy": "warn", "inconclusive_policy": "fail"},
  "hints": null,
  "rules_override": null
}
```

## قواعد اعتبارسنجی

- آدرس هدف باید در `BAST_TARGET_ALLOWLIST` باشد؛ در غیر این صورت `403` با کد `TARGET_NOT_ALLOWED`.
- آدرس OpenAPI باید همان طرح، میزبان و پورت هدف را داشته باشد. سرویس این آدرس را واکشی نمی‌کند.
- فیلد `target.token_env` اختیاری است. اگر داده شود، باید با پیشوند `BAST_TARGET_TOKEN_` شروع شود (پیشوند با `BAST_TARGET_TOKEN_ENV_PREFIX` قابل تغییر است) و متغیر باید در محیط سرویس تنظیم شده باشد؛ در غیر این صورت `422`، با کد `VALIDATION_ERROR` یا `TARGET_TOKEN_MISSING`. توکن سرویس یا هر متغیر دیگری پذیرفته نمی‌شود.
- حساب‌ها باید حداقل دو نقش متفاوت داشته باشند. نام متغیر رمز باید با پیشوند مجاز شروع شود و در محیط سرویس وجود داشته باشد؛ در غیر این صورت `422` با کد `ACCOUNT_SECRET_MISSING` و فقط نام متغیر.
- رمز هرگز در بدنه‌ی درخواست، پاسخ، لاگ یا پوشه‌ی اجرا نمی‌آید.
- سند باید UTF-8 و غیرخالی باشد و از `BAST_MAX_DOCUMENT_BYTES` بیشتر نباشد.
- فیلدهای ناشناخته پذیرفته نمی‌شوند (`422`).

## وضعیت اجرا

پاسخ وضعیت فیلدهای `target` (با `base_url`)، `document` (با `doc_id` و `version`) و `build` (با `build_id`، `version` و `environment`) را دارد که از ورودی همان اجرا گرفته می‌شوند. اگر فایل‌های متناظر در پوشه‌ی اجرا نباشند، مقدار این فیلدها `null` است.

وضعیت‌ها: `QUEUED`، `RUNNING`، `COMPLETED`، `CANCELLED`، `ABORTED` و `ERROR`. مسیر گزارش، `summary.json` مرحله‌ی ۱۰ را برمی‌گرداند؛ در کد فعلی این خلاصه شمار probeها را دارد و verdict آن `not_assessed` است، پس `COMPLETED` به معنای PASS نیست. اجرایی که با راه‌اندازی دوباره‌ی سرویس نیمه‌کاره مانده باشد `ABORTED` می‌شود و هرگز PASS نمی‌گیرد.

## پوشه‌ی اجرا

فایل‌هایی که REST API اضافه می‌کند در [run-folder.md](reference/run-folder.md) فهرست شده‌اند.
