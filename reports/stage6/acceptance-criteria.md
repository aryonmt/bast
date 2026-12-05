# معیارهای پذیرش مرحله‌ی ۶

این سند قرارداد نگاشت سامانه را با اجرای `20261205T122228Z-d8ffc7` مقایسه می‌کند. جزئیات فنی در [documentation.md](documentation.md) و نتیجه‌ی کمّی در [report.md](report.md) آمده‌اند.

## ۱. معیارهای منبع

معیارهای این مرحله از قرارداد `s06_system_map` و نیازهای نگاشت OpenAPI و حساب‌ها در تسک‌های Epic 3/Epic 4 استخراج شده‌اند. این ارزیابی، اجرای سناریوهای T12 را ادعا نمی‌کند.

| شناسه | معیار |
|---|---|
| معیار S6-A1 | بسته‌ی stage5 و شناسه‌های run/document/snapshot پیش از مصرف تأیید شوند. |
| معیار S6-A2 | OpenAPI به کاتالوگ قطعی با version و hash تبدیل شود؛ `$ref` بیرونی پذیرفته نشود. |
| معیار S6-A3 | operation/resource/action و field/entity ارجاع‌های معتبر داشته باشند. |
| معیار S6-A4 | نقش به حساب ارائه‌شده وصل شود و نام کاربری ناشناخته رد شود. |
| معیار S6-A5 | نگاشت ناقص/ناموجود و rejected mapping از یکدیگر قابل تشخیص باشند. |
| معیار S6-A6 | خروجی به سند، snapshot و OpenAPI متصل باشد و stage حکم امنیتی نسازد. |

## ۲. نتیجه‌ی معیارها در این ارزیابی

| شناسه | نتیجه | مدرک |
|---|---|---|
| معیار S6-A1 | برآورده در run | هویت مشترک در manifest، catalog و system map |
| معیار S6-A2 | برآورده در run | OpenAPI `3.1.0`، ۱۳۹ operation و hash؛ صفر رد در خروجی |
| معیار S6-A3 | جزئی از نظر پوشش | ۸۷ mapped، ۳ partial و ۴۳ unmapped؛ ۵ از ۶۷ field mapped |
| معیار S6-A4 | ارجاع‌ها معتبرند | هر ۱۰ نقش mapped به حساب‌های درخواست؛ این شمارش واقعیت نقش حساب را اثبات نمی‌کند |
| معیار S6-A5 | برآورده | وضعیت‌های تفکیک‌شده و صفر rejected نهایی |
| معیار S6-A6 | برآورده | run/document/snapshot/openapi hash ثبت شد؛ verdict `not_assessed` |

## ۳. خلاصه‌ی اجرای مورد بررسی

| سامانه | شناسه‌ی اجرا | OpenAPI | نتیجه‌ی نگاشت |
|---|---|---|---|
| سامانه‌ی تدارکات | `20261205T122228Z-d8ffc7` | ۱۳۹ عملیات، نسخه‌ی `3.1.0` | ۸۷ mapped، سه partial، ۴۳ unmapped؛ ۱۰ نقش mapped |

## ۴. مدارک اجرا

| مدرک | مسیر |
|---|---|
| کاتالوگ OpenAPI catalog| [api_catalog.json](../evidence/runs/20261205T122228Z-d8ffc7/api_catalog.json) |
| نقشه‌ی اعتبارسنجی‌شده | [system_map.json](../evidence/runs/20261205T122228Z-d8ffc7/system_map.json) |
| بسته‌ی ورودی مرحله‌ی ۵ | [analysis_manifest.json](../evidence/runs/20261205T122228Z-d8ffc7/analysis_manifest.json)، [matrix.json](../evidence/runs/20261205T122228Z-d8ffc7/matrix.json) |
| وضعیت و رخدادها | [status.json](../evidence/runs/20261205T122228Z-d8ffc7/console/status.json)، [trace.jsonl](../evidence/runs/20261205T122228Z-d8ffc7/console/trace.jsonl) |

### جمع‌بندی پذیرش

ساخت catalog و اجرای validator در این run موفق بودند. معیار پوشش کامل نگاشت‌ها برآورده نشد: ۴۳ operation و ۶۲ field نگاشت ندارند و سه operation mapping جزئی است. این نتیجه آماده‌بودن همه‌ی قواعد برای آزمون را تأیید نمی‌کند.
