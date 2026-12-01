# گزارش استخراج مدل کسبوکار (مرحلهی ۲)

- شناسهی اجرا: `20261201T112709Z-918e55`
- هش سند: `sha256:a269d5b5e90c54b1eeffbab38d4405df4c0e97ce45efe1e3b7ef985ddd4a20b4`
- مدل زبانی: `gemini-3.5-flash-lite` (نسخهی `gemini-3.5-flash-lite`)

## خلاصهی شمارشها

| شاخص | تعداد |
|---|---:|
| موجودیتها | 41 |
| نقشهای کسبوکار | 13 |
| فیلدهای کسبوکار | 63 |
| کل کارتهای قاعده | 235 |
| کارتهای سقف عددی | 15 |
| کارتهای فقطمتنی | 47 |
| اصلهای صریح | 5 |
| بندهای دارای قاعده یا پشتیبان | 205 |
| بندهای زمینهای | 426 |
| بندهای غیرامنیتی (در انتظار بازبینی مرحلهی ۴) | 45 |
| بندهای حلنشده | 2 |
| موارد حلنشده (یادداشتها) | 53 |
| خطاهای استخراج و اعتبارسنجی | 8 |

## تفکیک کارتها بر اساس نوع

- نوع `data_scope_permission`: 42 کارت
- نوع `numeric_limit`: 15 کارت
- نوع `operation_constraint`: 45 کارت
- نوع `ownership`: 1 کارت
- نوع `role_permission`: 104 کارت
- نوع `workflow_transition`: 28 کارت

## نقشهای کسبوکار

نگاشت نقشهای کسبوکار به حسابهای تست در مرحلهی ۶ انجام میشود؛ همهی نقشهای استخراجشده از سند در زیر آمدهاند:

- نقش درخواست‌کننده (`s01_p01_role_01`): ثبت‌کننده درخواست خرید
- نقش مدیر واحد (`s01_p01_role_02`): مدیر واحد سازمانی برای تأیید درخواست‌ها
- نقش کارشناس خرید (`s01_p01_role_03`): کارشناس مسئول ایجاد استعلام و انتخاب برنده
- نقش مدیر خرید (`s01_p01_role_04`): مدیر واحد خرید برای تأیید یا رد درخواست
- نقش انباردار (`s01_p01_role_05`): مسئول ثبت رسید کالا در انبار
- نقش کارشناس حسابداری (`s01_p01_role_06`): مسئول ثبت فاکتور و تطبیق
- نقش مدیر مالی (`s01_p01_role_07`): مدیر امور مالی سامانه
- نقش کاربر تأمین‌کننده (`s01_p01_role_08`): کاربر مربوط به پورتال تأمین‌کننده
- نقش حسابرس (`s01_p01_role_09`): مشاهده‌کننده دفتر رویداد
- نقش مدیر سامانه (`s01_p01_role_10`): مدیریت کاربران و واحدها
- نقش تأمین‌کننده (`s04_p02_role_04`): فروشنده یا تأمین‌کننده‌ای که سفارش برای او صادر می‌شود.
- نقش ثبت‌کننده (`s12_p01_r1_role_08`): ثبت‌کننده‌ی درخواست
- نقش مدیران (`s13_p01_role_04`): مدیران سازمان با دسترسی به گزارش‌های سفارش‌های باز

## سقفهای عددی

- کارت `s02_p02_rule_10`: عملگر `lte`، مقدار `500000000` ریال، تجمیع `per_request`، بندهای منبع: `B-02-34`
- کارت `s04_p01_rule_03`: عملگر `lte`، مقدار `500000000` ریال، تجمیع `per_request`، بندهای منبع: `B-04-16`
- کارت `s04_p01_rule_04`: عملگر `gt`، مقدار `500000000` ریال، تجمیع `per_request`، بندهای منبع: `B-04-17`
- کارت `s04_p02_rule_10`: عملگر `lte`، مقدار `500000000` ریال، تجمیع `per_request`، بندهای منبع: `B-04-38`
- کارت `s06_p01_rule_09`: عملگر `lte`، مقدار `2` درصد اختلاف، تجمیع `per_request`، بندهای منبع: `B-06-22`
- کارت `s07_p02_rule_04`: عملگر `lte`، مقدار `5`، تجمیع `per_request`، بندهای منبع: `B-07-29`
- کارت `s07_p02_rule_07`: عملگر `lte`، مقدار `1`، تجمیع `per_actor`، بندهای منبع: `B-07-32`
- کارت `s08_p01_rule_06`: عملگر `gte`، مقدار `1`، تجمیع `per_request`، بندهای منبع: `B-08-25`
- کارت `s08_p01_rule_07`: عملگر `lte`، مقدار `5`، تجمیع `per_request`، بندهای منبع: `B-08-25`
- کارت `s08_p02_rule_02`: عملگر `gt`، مقدار `0`، تجمیع `per_request`، بندهای منبع: `B-08-26`
- کارت `s10_p01_rule_10`: عملگر `lte`، مقدار `5242880` بایت، تجمیع `per_request`، بندهای منبع: `B-10-21, B-10-25`
- کارت `s13_p01_rule_01`: عملگر `gte`، مقدار `24` ساعت، تجمیع `per_request`، بندهای منبع: `B-13-20`
- کارت `s13_p01_rule_02`: عملگر `lte`، مقدار `500000000` ریال، تجمیع `per_request`، بندهای منبع: `B-13-20`
- کارت `s14_p01_rule_02`: عملگر `lte`، مقدار `30` روز، تجمیع `per_period`، بندهای منبع: `B-14-11`
- کارت `s14_p02_rule_08`: عملگر `gte`، مقدار `3`، تجمیع `per_request`، بندهای منبع: `B-14-40`

## اصلهای صریح

- اصل `s06_p02_principle_01` (SEGREGATION_OF_DUTIES): `کسی که فاکتور را ثبت کرده نمی‌تواند آن را تأیید کند` — بندها: `B-06-29`
- اصل `s06_p02_principle_02` (SEGREGATION_OF_DUTIES): `کسی که پرداخت را ثبت کرده نمی‌تواند آن را تأیید کند` — بندها: `B-06-36`
- اصل `s10_p01_principle_01` (ownership_rule): `مالک پیوست یا یک درخواست خرید است یا یک تأمین‌کننده.` — بندها: `B-10-05`
- اصل `s11_p01_principle_01` (data_masking_immutability): `هر مقدار ماسک‌شده نباید در هیچ مسیر دیگری به‌صورت کامل بازگردد` — بندها: `B-11-03`
- اصل `s11_p02_principle_01` (privacy): `رمز عبور و توکن دسترسی هرگز در هیچ پاسخی و هیچ رویدادی در دفتر رویداد نمی‌آید.` — بندها: `B-11-29`

## موارد حلنشده و خطاها

- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-07`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-08`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-09`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-10`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-11`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-12`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-13`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-14`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-33`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-34`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-35`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-36`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-37`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-38`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-46`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-47`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-03`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-05`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-07`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-08`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-09`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-10`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-11`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-12`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-13`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-08`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-15`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-06-16`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-10-09`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-10-10`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-05`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-06`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-07`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-08`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-09`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-11`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-12`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-22`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-12-13`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-13-28`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-13-33`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-08`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-09`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-12`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-13`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-14`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-16`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-17`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-19`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-20`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-21`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-22`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-14-25`
- خطای اعتبارسنجی: `pass 2: entity_merges: id s12_p01_entity_02 skipped for s12_p01_entity_02`
- خطای اعتبارسنجی: `vocabulary field: field_merges: skipped s08_p01_field_02 -> s01_p02_field_01 (different entities)`
- خطای اعتبارسنجی: `vocabulary field: field_merges: skipped s08_p02_field_02 -> s01_p02_field_01 (different entities)`
- خطای اعتبارسنجی: `card links: card_links: dropped invalid target(s) from s02_p02_rule_10`
- خطای اعتبارسنجی: `card links: card_links: dropped invalid target(s) from s08_p01_rule_06`
- خطای اعتبارسنجی: `card links: card_links: dropped invalid target(s) from s08_p01_rule_07`
- خطای اعتبارسنجی: `card links: card_links: dropped invalid target(s) from s14_p01_rule_02`
- خطای اعتبارسنجی: `card links: card_links: dropped invalid target(s) from s14_p02_rule_08`
