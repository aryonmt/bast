# معیارهای پذیرش مرحله‌ی ۵

این سند رفتار `s05_matrix` را با artifactهای اجرای `20261205T122228Z-d8ffc7` می‌سنجد. قرارداد فنی در [documentation.md](documentation.md) و تحلیل در [report.md](report.md) است.

## ۱. معیارهای منبع

| شناسه | معیار |
|---|---|
| معیار S5-A1 | هویت run، سند، snapshot و digest بسته پیش از انتشار کنترل شوند. |
| معیار S5-A2 | ادعاها، شاهدها و نامزدهای قاعده در ماتریس قابل‌ردیابی باشند. |
| معیار S5-A3 | هر ادعا disposition داشته باشد و موارد unresolved از بین نروند. |
| معیار S5-A4 | uncertainty دامنه‌ی اثر و دلیل خود را نگه دارد. |
| معیار S5-A5 | آمادگی نگاشت از آمادگی تصمیم قطعی جدا باشد. |
| معیار S5-A6 | manifest وضعیت بسته را صریح ثبت کند و حکم امنیتی نسازد. |

## ۲. نتیجه‌ی معیارها در این ارزیابی

| شناسه | نتیجه | مدرک |
|---|---|---|
| معیار S5-A1 | هویت ثبت شد؛ بسته ناقص | manifest نسخه‌ی `1.1`، run و snapshot مشترک، `complete=false` |
| معیار S5-A2 | برآورده در خروجی | ۳۰۴ claim و ۶۳۷ نامزد قاعده |
| معیار S5-A3 | برآورده؛ نقص حفظ شد | ۱۰۱۲ disposition از جمله ۱۵۸ unresolved |
| معیار S5-A4 | برآورده | ۱۵۸ uncertainty در `matrix.json` |
| معیار S5-A5 | برآورده | ۱۱۳ خانواده‌ی آماده‌ی نگاشت و صفر آماده‌ی تصمیم |
| معیار S5-A6 | برآورده | `global_incomplete=true` و verdict نهایی `not_assessed` |

## ۳. خلاصه‌ی اجرای مورد بررسی

| سامانه | شناسه | ماتریس | وضعیت بسته |
|---|---|---:|---|
| سامانه‌ی تدارکات | `20261205T122228Z-d8ffc7` | ۳۰۴ claim؛ ۱۰۱۲ disposition | ناقص؛ ۱۵۸ uncertainty |

## ۴. مدارک اجرا

| مدرک | مسیر |
|---|---|
| ماتریس | [matrix.json](../evidence/runs/20261205T122228Z-d8ffc7/matrix.json) |
| فایل manifest| [analysis_manifest.json](../evidence/runs/20261205T122228Z-d8ffc7/analysis_manifest.json) |
| ورودی معنا | [semantic_model.json](../evidence/runs/20261205T122228Z-d8ffc7/semantic_model.json)، [semantic_review.json](../evidence/runs/20261205T122228Z-d8ffc7/semantic_review.json) |
| وضعیت و trace | [status.json](../evidence/runs/20261205T122228Z-d8ffc7/console/status.json)، [trace.jsonl](../evidence/runs/20261205T122228Z-d8ffc7/console/trace.jsonl) |

### جمع‌بندی پذیرش

رفتار ساخت ماتریس و ثبت عدم‌قطعیت در این run مشاهده شد. وضعیت انتشار به‌درستی ناقص ماند؛ بنابراین معیار «بسته‌ی قطعی» برآورده نیست و هیچ نتیجه‌ی امنیتی از ماتریس استنتاج نمی‌شود.
