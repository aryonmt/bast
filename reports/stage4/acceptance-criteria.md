# معیارهای پذیرش مرحله‌ی ۴

این سند معیارهای داوری معنایی و ثبت عدم‌قطعیت را به اجرای `20261205T122228Z-d8ffc7` پیوند می‌دهد. شرح فنی در [documentation.md](documentation.md) و نتیجه در [report.md](report.md) آمده است.

## ۱. معیارهای منبع

| شناسه | معیار |
|---|---|
| معیار S4-A1 | همه‌ی پنجره‌های متن منبع مستقل از نامزدهای مرحله‌ی ۲ بررسی شوند. |
| معیار S4-A2 | هر ارزیابی نامزد، شاهد و status قابل‌ردیابی داشته باشد. |
| معیار S4-A3 | snapshot ادعاها به هویت سند، اجرا و شاهدها متصل باشد. |
| معیار S4-A4 | پاسخ نامعتبر و ابهام به‌صورت حل‌نشده/نامطمئن حفظ شوند. |
| معیار S4-A5 | اصلاح فقط با اعتبارسنجی نسخه و بازبینی لازم پذیرفته شود. |
| معیار S4-A6 | اجرای مرحله با `semantic_complete` یا verdict امنیتی اشتباه نشود. |

## ۲. نتیجه‌ی معیارها در این ارزیابی

| شناسه | نتیجه | مدرک |
|---|---|---|
| معیار S4-A1 | پوشش کامل در این run | ۶۷۸ از ۶۷۸ پنجره و `coverage_complete=true` |
| معیار S4-A2 | ثبت شد | ۱۱۱۲ ارزیابی در `semantic_review.json` |
| معیار S4-A3 | ثبت شد | snapshot id مشترک در model، review، matrix و manifest |
| معیار S4-A4 | برآورده؛ نقص آشکار ماند | ۷ پاسخ نامعتبر، ۱۴۴ نامطمئن و ۳۰۷ unresolved |
| معیار S4-A5 | ترمیم انجام شد؛ patch پذیرفته نشد | یک دور `no_patch`؛ یک ایراد باز |
| معیار S4-A6 | برآورده | `semantic_complete=false` و verdict `not_assessed` |

## ۳. خلاصه‌ی اجرای مورد بررسی

| اجرا | شناسه | نامزدهای ارزیابی‌شده | وضعیت تکمیل معنا |
|---|---|---:|---|
| سامانه‌ی تدارکات | `20261205T122228Z-d8ffc7` | ۱۱۱۲ (۱۱۰۵ ارزیابی، ۷ پاسخ نامعتبر) | ناقص؛ ۳۰۷ مورد unresolved |

## ۴. مدارک اجرا

| مدرک | مسیر |
|---|---|
| مرور پنجره‌های منبع | [source_review.json](../evidence/runs/20261205T122228Z-d8ffc7/source_review.json) |
| تطبیق و بازبینی | [reconciliation.json](../evidence/runs/20261205T122228Z-d8ffc7/reconciliation.json)، [semantic_review.json](../evidence/runs/20261205T122228Z-d8ffc7/semantic_review.json) |
| شناسه‌ی snapshot معنا| [semantic_model.json](../evidence/runs/20261205T122228Z-d8ffc7/semantic_model.json) |
| گزارش مرحله | [semantic_report.md](../evidence/runs/20261205T122228Z-d8ffc7/semantic_report.md) |
| وضعیت و trace | [status.json](../evidence/runs/20261205T122228Z-d8ffc7/console/status.json)، [trace.jsonl](../evidence/runs/20261205T122228Z-d8ffc7/console/trace.jsonl) |

### جمع‌بندی پذیرش

شواهد نشان می‌دهند روند مرور و ثبت مرحله‌ی ۴ اجرا شد و ابهام‌ها پنهان نشدند. به‌دلیل `semantic_complete=false`، معیار تکمیل معنایی برای این سند برآورده نشده است.
