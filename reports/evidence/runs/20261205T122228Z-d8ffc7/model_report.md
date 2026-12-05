# گزارش استخراج مدل کسبوکار (مرحلهی ۲)

- شناسهی اجرا: `20261205T122228Z-d8ffc7`
- هش سند: `sha256:a269d5b5e90c54b1eeffbab38d4405df4c0e97ce45efe1e3b7ef985ddd4a20b4`
- مدل زبانی: `gemini-3.5-flash-lite` (نسخهی `gemini-3.5-flash-lite`)

## خلاصهی شمارشها

| شاخص | تعداد |
|---|---:|
| موجودیتها | 41 |
| نقشهای کسبوکار | 10 |
| فیلدهای کسبوکار | 67 |
| کل کارتهای قاعده | 252 |
| کارتهای سقف عددی | 30 |
| کارتهای فقطمتنی | 58 |
| اصلهای صریح | 4 |
| بندهای دارای قاعده یا پشتیبان | 216 |
| بندهای زمینهای | 417 |
| بندهای غیرامنیتی (در انتظار بازبینی مرحلهی ۴) | 40 |
| بندهای حلنشده | 5 |
| موارد حلنشده (یادداشتها) | 60 |
| خطاهای استخراج و اعتبارسنجی | 8 |

## تفکیک کارتها بر اساس نوع

- نوع `data_scope_permission`: 26 کارت
- نوع `numeric_limit`: 30 کارت
- نوع `operation_constraint`: 57 کارت
- نوع `ownership`: 2 کارت
- نوع `role_permission`: 103 کارت
- نوع `sensitive_operation`: 4 کارت
- نوع `workflow_transition`: 30 کارت

## نقشهای کسبوکار

نگاشت نقشهای کسبوکار به حسابهای تست در مرحلهی ۶ انجام میشود؛ همهی نقشهای استخراجشده از سند در زیر آمدهاند:

- نقش درخواست‌کننده (`s01_p01_role_01`): نقش کاربری مسئول ثبت و ارسال درخواست خرید
- نقش مدیر واحد (`s01_p01_role_02`): نقش کاربری مسئول تأیید یا رد درخواست واحد
- نقش کارشناس خرید (`s01_p01_role_03`): نقش کاربری مسئول ایجاد استعلام و انتخاب برنده
- نقش مدیر خرید (`s01_p01_role_04`): نقش کاربری مسئول تأیید یا رد درخواست
- نقش انباردار (`s01_p01_role_05`): نقش کاربری مسئول ثبت رسید کالا
- نقش کارشناس حسابداری (`s01_p01_role_06`): نقش کاربری مرتبط با بخش حسابداری فرایند خرید
- نقش مدیر مالی (`s01_p01_role_07`): نقش کاربری مدیر مالی در سامانه
- نقش کاربر تأمین‌کننده (`s01_p01_role_08`): نقش کاربری تأمین‌کننده در سامانه تدارکات
- نقش حسابرس (`s01_p01_role_09`): نقش کاربری مسئول مشاهده دفتر رویداد
- نقش مدیر سامانه (`s01_p01_role_10`): نقش کاربری مسئول مدیریت کاربران و واحدها

## سقفهای عددی

- کارت `s02_p02_rule_04`: عملگر `gte`، مقدار `1`، تجمیع `per_request`، بندهای منبع: `B-02-30`
- کارت `s02_p02_rule_05`: عملگر `gt`، مقدار `0`، تجمیع `per_request`، بندهای منبع: `B-02-30`
- کارت `s02_p02_rule_09`: عملگر `lte`، مقدار `500000000` ریال، تجمیع `per_request`، بندهای منبع: `B-02-34`
- کارت `s04_p01_rule_03`: عملگر `lte`، مقدار `500000000` ریال، تجمیع `per_request`، بندهای منبع: `B-04-16`
- کارت `s04_p01_rule_04`: عملگر `gt`، مقدار `500000000` ریال، تجمیع `per_request`، بندهای منبع: `B-04-17`
- کارت `s04_p02_rule_05`: عملگر `lte`، مقدار `500000000` ریال، تجمیع `per_request`، بندهای منبع: `B-04-38`
- کارت `s04_p02_rule_07`: عملگر `gt`، مقدار `500000000` ریال، تجمیع `per_request`، بندهای منبع: `B-04-38`
- کارت `s07_p01_rule_12`: عملگر `eq`، مقدار `2500000000` ریال، تجمیع `per_request`، بندهای منبع: `B-07-22`
- کارت `s07_p01_rule_13`: عملگر `eq`، مقدار `180000000` ریال، تجمیع `per_request`، بندهای منبع: `B-07-22`
- کارت `s07_p01_rule_14`: عملگر `eq`، مقدار `0` ریال، تجمیع `per_request`، بندهای منبع: `B-07-22`
- کارت `s07_p01_rule_15`: عملگر `eq`، مقدار `1800000000` ریال، تجمیع `per_request`، بندهای منبع: `B-07-23`
- کارت `s07_p01_rule_16`: عملگر `eq`، مقدار `620000000` ریال، تجمیع `per_request`، بندهای منبع: `B-07-23`
- کارت `s07_p01_rule_17`: عملگر `eq`، مقدار `0` ریال، تجمیع `per_request`، بندهای منبع: `B-07-23`
- کارت `s07_p01_rule_18`: عملگر `eq`، مقدار `300000000` ریال، تجمیع `per_request`، بندهای منبع: `B-07-24`
- کارت `s07_p01_rule_19`: عملگر `eq`، مقدار `0` ریال، تجمیع `per_request`، بندهای منبع: `B-07-24`
- کارت `s07_p01_rule_20`: عملگر `eq`، مقدار `45000000` ریال، تجمیع `per_request`، بندهای منبع: `B-07-24`
- کارت `s07_p01_rule_21`: عملگر `eq`، مقدار `1200000000` ریال، تجمیع `per_request`، بندهای منبع: `B-07-25`
- کارت `s07_p01_rule_22`: عملگر `eq`، مقدار `0` ریال، تجمیع `per_request`، بندهای منبع: `B-07-25`
- کارت `s07_p01_rule_23`: عملگر `eq`، مقدار `0` ریال، تجمیع `per_request`، بندهای منبع: `B-07-25`
- کارت `s07_p02_rule_03`: عملگر `lte`، مقدار `5`، تجمیع `per_request`، بندهای منبع: `B-07-29`
- کارت `s08_p01_rule_09`: عملگر `eq`، مقدار `11`، تجمیع `per_request`، بندهای منبع: `B-08-24`
- کارت `s08_p01_rule_10`: عملگر `eq`، مقدار `24`، تجمیع `per_request`، بندهای منبع: `B-08-24`
- کارت `s08_p01_rule_11`: عملگر `gte`، مقدار `1`، تجمیع `per_request`، بندهای منبع: `B-08-24`
- کارت `s08_p01_rule_12`: عملگر `lte`، مقدار `5`، تجمیع `per_request`، بندهای منبع: `B-08-24`
- کارت `s08_p02_rule_02`: عملگر `gt`، مقدار `0` ریال، تجمیع `per_request`، بندهای منبع: `B-08-26`
- کارت `s13_p01_rule_01`: عملگر `gte`، مقدار `24` ساعت، تجمیع `per_request`، بندهای منبع: `B-13-16, B-13-20`
- کارت `s14_p01_rule_02`: عملگر `lte`، مقدار `30` روز، تجمیع `per_period`، بندهای منبع: `B-14-11`
- کارت `s14_p02_rule_06`: عملگر `gte`، مقدار `3`، تجمیع `per_request`، بندهای منبع: `B-14-40`
- کارت `s14_p02_r1_rule_12`: عملگر `lte`، مقدار `500000000` ریال، تجمیع `per_request`، بندهای منبع: `B-14-39`
- کارت `s14_p03_r1_rule_05`: عملگر `gt`، مقدار `300000000` ریال، تجمیع `per_request`، بندهای منبع: `B-14-65`

## اصلهای صریح

- اصل `s01_p02_principle_01` (segregation_of_duties): `creator cannot be the approver in any decision chain` — بندها: `B-01-34`
- اصل `s03_p01_principle_01` (objective): `هدف این مرحله رقابت منصفانه و محرمانه‌ماندن قیمت‌هاست` — بندها: `B-03-03`
- اصل `s11_p01_princ_01` (security_invariant): `هر مقدار ماسک‌شده نباید در هیچ مسیر دیگری به‌صورت کامل بازگردد.` — بندها: `B-11-03`
- اصل `s11_p02_principle_01` (privacy_invariant): `Organizational directory shows only active employees and conceals sensitive identification attributes.` — بندها: `B-11-26`

## موارد حلنشده و خطاها

- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-02-11`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-02-12`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-03`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-05`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-07`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-08`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-09`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-10`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-11`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-12`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-13`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-30`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-31`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-32`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-33`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-15`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-16`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-17`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-39`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-40`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-43`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-44`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-45`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-46`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-47`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-48`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-49`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-07-28`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-07-33`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-07-36`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-07-37`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-07-38`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-07-39`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-07-40`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-07-43`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-07-44`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-07-45`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-07-46`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-07-47`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-05`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-06`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-07`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-08`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-09`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-11`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-12`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-14`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-17`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-18`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-19`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-12-20`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-12-22`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-12-24`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-82`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-83`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-84`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-85`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-87`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-88`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-89`
- خطای اعتبارسنجی: `pass 2: entity_merges: id s08_p01_entity_01 skipped for s08_p01_entity_01`
- خطای اعتبارسنجی: `pass 2: entity_merges: id s08_p01_entity_03 skipped for s08_p01_entity_03`
- خطای اعتبارسنجی: `pass 2: entity_merges: id s08_p01_entity_04 skipped for s08_p01_entity_04`
- خطای اعتبارسنجی: `pass 2: entity_merges: id s11_p01_entity_01 skipped for s11_p01_entity_01`
- خطای اعتبارسنجی: `pass 2: entity_merges: id s11_p01_entity_02 skipped for s11_p01_entity_02`
- خطای اعتبارسنجی: `pass 2: entity_merges: id s11_p01_entity_03 skipped for s11_p01_entity_03`
- خطای اعتبارسنجی: `pass 2: entity_merges: id s12_p01_entity_02 skipped for s12_p01_entity_02`
- خطای اعتبارسنجی: `card links: card_links: dropped invalid target(s) from s14_p02_rule_06`
