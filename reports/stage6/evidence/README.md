# فهرست شواهد مرحله‌ی ۶

این فهرست شواهد اجرای اصلی `20261206T215003Z-13270a` و اجرای مقایسه‌ای `20261206T200016Z-269a83` را پوشش می‌دهد. اجرای `20261205T122228Z-d8ffc7` فقط برای مقایسه‌ی ارقام گزارش پیشین آمده است.

## اجرای اصلی `20261206T215003Z-13270a`

- وضعیت اجرا و وضعیت مراحل: [status.json](../../evidence/runs/20261206T215003Z-13270a/console/status.json)؛ مرحله‌ی ۶ با `ok` ثبت شده است.
- رخدادها: [trace.jsonl](../../evidence/runs/20261206T215003Z-13270a/console/trace.jsonl)؛ زمان و خلاصه‌ی `stage.completed` مرحله‌ی ۶ را نشان می‌دهد.
- فراخوانی‌های مدل: [llm_progress.json](../../evidence/runs/20261206T215003Z-13270a/console/llm_progress.json)؛ هیچ فراخوانی برای مرحله‌ی ۶ ندارد.
- خروجی مرحله‌ی ۶: [18-system_map.json](../../evidence/runs/20261206T215003Z-13270a/outputs/18-system_map.json)؛ فقط `skipped` با دلیل `no_target`.
- درخواست اجرا: [2-request.json](../../evidence/runs/20261206T215003Z-13270a/outputs/2-request.json)؛ شناسه‌ی سند و هش آن را نشان می‌دهد.
- سند ورودی: [3-document.md](../../evidence/runs/20261206T215003Z-13270a/outputs/3-document.md)؛ سند بسیار کوتاه ۱۹۱ نویسه.
- بسته‌ی مرحله‌ی ۵: [17-analysis_manifest.json](../../evidence/runs/20261206T215003Z-13270a/outputs/17-analysis_manifest.json)؛ پرچم `complete` برابر `true` است.
- ماتریس مرحله‌ی ۵: [16-matrix.json](../../evidence/runs/20261206T215003Z-13270a/outputs/16-matrix.json)؛ ورودی مرحله‌ی ۶ در این اجرا.
- مصرف‌کننده‌ی بعدی: [19-objectives.json](../../evidence/runs/20261206T215003Z-13270a/outputs/19-objectives.json)؛ ۵ سناریو و `system_map_hash` تهی.

## اجرای مقایسه‌ای `20261206T200016Z-269a83`

این پوشه با کپی فایل‌های مورد استناد ساخته شده است؛ فایل‌های اصلی در `runs/20261206T200016Z-269a83` هستند.

- کاتالوگ OpenAPI: [18-api_catalog.json](../../evidence/runs/20261206T200016Z-269a83/outputs/18-api_catalog.json)؛ ۸۶ عملیات، نسخه‌ی `3.1.0`.
- نگاشت اعتبارسنجی‌شده: [19-system_map.json](../../evidence/runs/20261206T200016Z-269a83/outputs/19-system_map.json)؛ ۷۶ زوج کار، فیلدها، نقش‌ها، ردها و خلاصه.
- ماتریس ورودی: [16-matrix.json](../../evidence/runs/20261206T200016Z-269a83/outputs/16-matrix.json)؛ منبع ۷۲ زوج کار مرجع.
- مدل ورودی: [6-model.json](../../evidence/runs/20261206T200016Z-269a83/outputs/6-model.json)؛ موجودیت‌ها، نقش‌ها و فیلدهای مرجع.
- درخواست اجرا: [2-request.json](../../evidence/runs/20261206T200016Z-269a83/outputs/2-request.json)؛ شناسه‌ی سند و هش آن.
- مصرف‌کننده‌ی بعدی: [20-objectives.json](../../evidence/runs/20261206T200016Z-269a83/outputs/20-objectives.json)؛ ۵۸ سناریو، `system_map_hash` برابر هش OpenAPI.
- وضعیت اجرا: [status.json](../../evidence/runs/20261206T200016Z-269a83/console/status.json)؛ مرحله‌ی ۶ با `ok` و خلاصه‌ی ۸۶ عملیات.
- رخدادها: [trace.jsonl](../../evidence/runs/20261206T200016Z-269a83/console/trace.jsonl)؛ زمان حدود ۶۹ ثانیه.
- فراخوانی‌های مدل: [llm_progress.json](../../evidence/runs/20261206T200016Z-269a83/console/llm_progress.json)؛ هفت فراخوانی مرحله‌ی ۶ با وضعیت `ok`.

## اجرای قبلی برای مقایسه (`20261205T122228Z-d8ffc7`)

- کاتالوگ: [api_catalog.json](../../evidence/runs/20261205T122228Z-d8ffc7/api_catalog.json)؛ ۱۳۹ عملیات سامانه‌ی تدارکات.
- نگاشت: [system_map.json](../../evidence/runs/20261205T122228Z-d8ffc7/system_map.json)؛ ارقام گزارش پیشین با این فایل تطبیق داده شد.
