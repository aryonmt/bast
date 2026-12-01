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
| فایل `model.raw.json` | مرحله‌ی 2 `s02_extract` | ثبت فراخوانی‌ها، شناسه‌ی بندها، هش پرامپت، خروجی خام، تلاش‌ها، خطاهای اعتبارسنجی و متادیتای هر batch |
| فایل `model.json` | مرحله‌ی 2 `s02_extract` | مدل کسب‌وکار نهایی استخراج‌شده، پوشش بندها، موارد حل‌نشده و متادیتای مدل/پرامپت |
| فایل `model_report.md` | مرحله‌ی 2 `s02_extract` | خلاصه‌ی فارسی استخراج و خطاهای مرحله‌ی 2 |
| فایل `model.raw.partial.json` | مرحله‌ی 2 `s02_extract` | فقط هنگام توقف زودهنگام ناشی از سقف خطا یا در دسترس نبودن مدل؛ پاسخ‌های دریافت‌شده تا آن لحظه |
| فایل `structural_model.json` | مرحله‌ی 3 `s03_structural_check` | نسخه‌ی اعتبارسنجی‌شده‌ی مدل، خطاهای ساختاری، اصلاح‌های دستی و خلاصه‌ی پوشش؛ فایل‌های مرحله‌ی 2 را بازنویسی نمی‌کند |
| فایل `structural_report.md` | مرحله‌ی 3 `s03_structural_check` | گزارش فارسی اعتبار ساختاری و پوشش |
| فایل `probes.json` | مرحله‌ی 8 `s08_agent_loop` | درخواست‌های probe و پاسخ/خطا؛ در نبود هدف، artifact با `skipped: no_target` هم نوشته می‌شود |
| فایل `summary.json` | مرحله‌ی 10 `s10_report` | شمارش probeها و verdict؛ تا اجرای داوری مرحله‌ی 9، verdict برابر `not_assessed` است |

## فایل‌های اختیاری و هنوز پیش‌بینی‌شده

این فایل‌ها فقط در بعضی اجراها نوشته می‌شوند یا مرحله‌ی تولیدکننده‌شان هنوز پیاده نشده است:

- فایل `target.json`، `accounts.json` و `run_config.json` و نیز `hints.json` و `rules_override.json` (فقط وقتی REST API و درخواست مربوط آن‌ها را بسازند)
- فایل `semantic_model.json` (مرحله‌ی 4، هنوز پیاده‌نشده)
- فایل `matrix.json` (مرحله‌ی 5)، فایل `system_map.json` (مرحله‌ی 6)، فایل `objectives.json` (مرحله‌ی 7)
- مسیر `evidence/` و گزارش امنیتی نهایی `report.md` (مرحله‌های 8 و 10 در طراحی پیش‌بینی شده‌اند؛ در کد فعلی مرحله‌ی 8 فقط `probes.json` و مرحله‌ی 10 فقط `summary.json` می‌نویسد)

کنسول دیباگ شناسه‌ی سند را فعلاً همیشه `debug` می‌گذارد؛ بنابراین این مقدار نام سامانه یا سند نیست. برای تشخیص سند اجرا، عنوان و محتوای `document.md` را ببینید و هویت محتوا را با `document_hash` در `request.json` و artifactهای مراحل 1 تا 3 تطبیق دهید.

وضعیت `state` یکی از `QUEUED`، `RUNNING`، `COMPLETED`، `CANCELLED`، `ABORTED` یا `ERROR` است. `QUEUED` را فقط REST API می‌نویسد؛ `ABORTED` یعنی اجرا با راه‌اندازی دوباره‌ی سرویس نیمه‌کاره مانده و هرگز PASS نیست.
