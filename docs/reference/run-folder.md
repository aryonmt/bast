# پوشه‌ی اجرا

هر اجرا یک پوشه‌ی جدا دارد: `runs/<run_id>/` (ریشه با `BAST_RUNS_ROOT` یا `--runs-root` عوض می‌شود). پایگاه داده نیست؛ هر اجرا را فقط از پوشه‌اش می‌شود بازبینی کرد. پوشه در git نیست و ممکن است متن سند مشتری داشته باشد.

- شناسه‌ی اجرا: `<زمان UTC>-<6 hex>`، مثل `20261125T101500Z-ab12cd`.
- نام artifact: مسیر نسبی POSIX (مثل `evidence/x.json`)؛ خروج از پوشه ممکن نیست.
- نوشتن همه‌ی فایل‌ها اتمیک است؛ خواننده فایل نیمه‌نوشته نمی‌بیند.

## فایل‌های موجود

| فایل | تولیدکننده | محتوا |
|---|---|---|
| فایل `manifest.json` | `PipelineRunner` | نسخه‌ی کد، تنظیمات عمومی (بدون `runs_root`)، فهرست مرحله‌ها |
| فایل `request.json` | `PipelineRunner` | `doc_id`، `version` و `document_hash` (`sha256:<hex>`) |
| فایل `document.md` | `PipelineRunner` | متن سند با رمزهای شناخته‌شده‌ی پاک‌شده |
| فایل `status.json` | `PipelineRunner` | `state`، `stage`، `stage_outcomes`، `error_code` |
| فایل `trace.jsonl` | `PipelineRunner` از طریق `Tracer` | رویدادهای اجرا ([tracing.md](../tracing.md)) |
| فایل `target.json` | REST API | آدرس هدف تأییدشده‌ی اجرا: طرح، میزبان و پورت (بدون اطلاعات ورود) |
| فایل `accounts.json` | REST API | نقش، نام کاربری و نام متغیر محیطی رمز هر حساب؛ هرگز مقدار رمز |
| فایل `run_config.json` | REST API | `build`، `gate`، `run_level`، `api_docs` و شناسه‌ی `document` (شناسه و نسخه) درخواست |
| فایل `hints.json` و `rules_override.json` | REST API | فقط وقتی در درخواست آمده باشند |
| فایل `blocks.json` | مرحله‌ی 1 `s01_ingest` | بندهای شماره‌دار سند با بازه‌های بایتی و زمینه؛ شرح در [ingest.md](../ingest.md) |

## فایل‌های آینده

با پیاده‌سازی هر مرحله، فایل‌هایش به این فهرست اضافه می‌شوند. نام‌ها اینجا ثبت می‌شوند تا در کد و آزمون یکی بمانند:

- فایل `model.raw.json`، فایل `model.json` و فایل `model_report.md` (مرحله‌ی 2، خروجی استخراج)
- فایل `structural_model.json` و فایل `structural_report.md` (مرحله‌ی 3، خروجی اعتبارسنجی ساختاری؛ فایل‌های مرحله‌ی 2 دست‌نخورده می‌مانند)
- فایل `semantic_model.json` (مرحله‌ی 4، پیش‌بینی‌شده)
- فایل `matrix.json` (مرحله‌ی 5)، فایل `system_map.json` (مرحله‌ی 6)، فایل `objectives.json` (مرحله‌ی 7)
- مسیر `evidence/` (مرحله‌ی 8)
- فایل `report.md` و فایل `summary.json` (مرحله‌ی 10)

وضعیت `state` یکی از `QUEUED`، `RUNNING`، `COMPLETED`، `CANCELLED`، `ABORTED` یا `ERROR` است. `QUEUED` را فقط REST API می‌نویسد؛ `ABORTED` یعنی اجرا با راه‌اندازی دوباره‌ی سرویس نیمه‌کاره مانده و هرگز PASS نیست.
