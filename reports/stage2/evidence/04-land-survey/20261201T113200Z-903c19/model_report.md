# گزارش استخراج مدل کسبوکار (مرحلهی ۲)

- شناسهی اجرا: `20261201T113200Z-903c19`
- هش سند: `sha256:6a4cadce01bf5c7fe6db7f5439ba6ecdc0a618e775e69ec29f49afc9cd2c1b05`
- مدل زبانی: `gemini-3.5-flash-lite` (نسخهی `gemini-3.5-flash-lite`)

## خلاصهی شمارشها

| شاخص | تعداد |
|---|---:|
| موجودیتها | 4 |
| نقشهای کسبوکار | 3 |
| فیلدهای کسبوکار | 5 |
| کل کارتهای قاعده | 10 |
| کارتهای سقف عددی | 0 |
| کارتهای فقطمتنی | 4 |
| اصلهای صریح | 0 |
| بندهای دارای قاعده یا پشتیبان | 10 |
| بندهای زمینهای | 9 |
| بندهای غیرامنیتی (در انتظار بازبینی مرحلهی ۴) | 0 |
| بندهای حلنشده | 0 |
| موارد حلنشده (یادداشتها) | 2 |
| خطاهای استخراج و اعتبارسنجی | 2 |

## تفکیک کارتها بر اساس نوع

- نوع `data_scope_permission`: 1 کارت
- نوع `operation_constraint`: 4 کارت
- نوع `role_permission`: 4 کارت
- نوع `workflow_transition`: 1 کارت

## نقشهای کسبوکار

نگاشت نقشهای کسبوکار به حسابهای تست در مرحلهی ۶ انجام میشود؛ همهی نقشهای استخراجشده از سند در زیر آمدهاند:

- نقش نقشه‌بردار (`s01_p01_role_01`): Surveyor role responsible for recording and submitting field measurements.
- نقش بازبین شهرداری (`s01_p01_role_02`): Municipality inspector role responsible for viewing records and approving submitted measurements.
- نقش مالک زمین (`s01_p01_role_03`): Landowner role entitled to receive the public status of their own parcel.

## سقفهای عددی

- سقف عددیای ثبت نشد.

## اصلهای صریح

- اصل صریحی ثبت نشد.

## موارد حلنشده و خطاها

- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-01-09`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-02-02`
- خطای اعتبارسنجی: `pass 2: entity_merges: s01_p01_r1_entity_01 and s01_p01_entity_01 share a batch`
- خطای اعتبارسنجی: `vocabulary entity: entity_merges: s01_p01_r1_entity_01 and s01_p01_entity_01 share a batch`
