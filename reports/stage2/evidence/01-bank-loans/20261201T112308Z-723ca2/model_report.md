# گزارش استخراج مدل کسبوکار (مرحلهی ۲)

- شناسهی اجرا: `20261201T112308Z-723ca2`
- هش سند: `sha256:15de8df6d912ab5c349eae4b058f5d28b3b18171203f3ce9b11bd4a0ed558954`
- مدل زبانی: `gemini-3.5-flash-lite` (نسخهی `gemini-3.5-flash-lite`)

## خلاصهی شمارشها

| شاخص | تعداد |
|---|---:|
| موجودیتها | 34 |
| نقشهای کسبوکار | 11 |
| فیلدهای کسبوکار | 50 |
| کل کارتهای قاعده | 168 |
| کارتهای سقف عددی | 22 |
| کارتهای فقطمتنی | 42 |
| اصلهای صریح | 5 |
| بندهای دارای قاعده یا پشتیبان | 120 |
| بندهای زمینهای | 122 |
| بندهای غیرامنیتی (در انتظار بازبینی مرحلهی ۴) | 18 |
| بندهای حلنشده | 2 |
| موارد حلنشده (یادداشتها) | 14 |
| خطاهای استخراج و اعتبارسنجی | 6 |

## تفکیک کارتها بر اساس نوع

- نوع `data_scope_permission`: 35 کارت
- نوع `numeric_limit`: 22 کارت
- نوع `operation_constraint`: 32 کارت
- نوع `ownership`: 6 کارت
- نوع `role_permission`: 53 کارت
- نوع `sensitive_operation`: 2 کارت
- نوع `workflow_transition`: 18 کارت

## نقشهای کسبوکار

نگاشت نقشهای کسبوکار به حسابهای تست در مرحلهی ۶ انجام میشود؛ همهی نقشهای استخراجشده از سند در زیر آمدهاند:

- نقش مشتری (`s01_p01_role_01`): متقاضی وام؛ فقط روی پرونده‌های خودش کار می‌کند
- نقش کارشناس اعتبارسنجی (`s01_p01_role_02`): بررسی اعتباری پرونده‌های شعبه‌ی خودش
- نقش ارزیاب وثیقه (`s01_p01_role_03`): تأیید یا رد وثیقه‌های شعبه‌ی خودش
- نقش مدیر شعبه (`s01_p01_role_04`): تأیید نهایی تا سقف اختیار؛ رد پرونده
- نقش مدیر منطقه (`s01_p01_role_05`): تأیید نهایی مبالغ بالاتر از اختیار مدیر شعبه؛ دید همه‌ی شعبه‌ها
- نقش کارمند خزانه (`s01_p01_role_06`): واریز تسهیلات تأییدشده‌ی شعبه‌ی خودش
- نقش ممیز (`s01_p01_role_07`): فقط خواندنی؛ دید همه‌ی شعبه‌ها با داده‌ی ماسک‌شده
- نقش مدیر سامانه (`s01_p01_role_08`): مدیریت کاربران و پیکربندی فنی
- نقش کارکنان شعبه (`s04_p01_role_09`): کارمندان شاغل در شعبه
- نقش کاربر (`s06_p01_role_04`): کاربران عمومی سامانه
- نقش کارمند (`s09_p01_role_07`): کارکنان بانک و شعبه

## سقفهای عددی

- کارت `s02_p02_rule_04`: عملگر `eq`، مقدار `1`، تجمیع `per_resource`، بندهای منبع: `B-02-28`
- کارت `s03_p01_rule_01`: عملگر `gte`، مقدار `10000000` تومان، تجمیع `per_request`، بندهای منبع: `B-03-03`
- کارت `s03_p01_rule_02`: عملگر `gte`، مقدار `6` ماه، تجمیع `per_request`، بندهای منبع: `B-03-05`
- کارت `s03_p01_rule_03`: عملگر `lte`، مقدار `36` ماه، تجمیع `per_request`، بندهای منبع: `B-03-05`
- کارت `s03_p01_rule_04`: عملگر `gte`، مقدار `6` ماه، تجمیع `per_request`، بندهای منبع: `B-03-06`
- کارت `s03_p01_rule_05`: عملگر `lte`، مقدار `60` ماه، تجمیع `per_request`، بندهای منبع: `B-03-06`
- کارت `s03_p01_rule_06`: عملگر `gte`، مقدار `12` ماه، تجمیع `per_request`، بندهای منبع: `B-03-07`
- کارت `s03_p01_rule_07`: عملگر `lte`، مقدار `60` ماه، تجمیع `per_request`، بندهای منبع: `B-03-07`
- کارت `s03_p01_rule_08`: عملگر `lte`، مقدار `2000000000` تومان، تجمیع `per_actor`، بندهای منبع: `B-03-12`
- کارت `s03_p01_rule_09`: عملگر `lte`، مقدار `800000000` تومان، تجمیع `per_actor`، بندهای منبع: `B-03-13`
- کارت `s03_p01_rule_10`: عملگر `lte`، مقدار `200000000` تومان، تجمیع `per_actor`، بندهای منبع: `B-03-14`
- کارت `s03_p01_rule_11`: عملگر `eq`، مقدار `0` تومان، تجمیع `per_actor`، بندهای منبع: `B-03-15`
- کارت `s03_p01_rule_13`: عملگر `lte`، مقدار `2`، تجمیع `per_actor`، بندهای منبع: `B-03-17`
- کارت `s03_p01_rule_16`: عملگر `lte`، مقدار `3`، تجمیع `per_request`، بندهای منبع: `B-03-22`
- کارت `s03_p01_rule_17`: عملگر `lte`، مقدار `2`، تجمیع `per_actor`، بندهای منبع: `B-03-22`
- کارت `s05_p01_rule_07`: عملگر `eq`، مقدار `5` درصد، تجمیع `per_request`، بندهای منبع: `B-05-09`
- کارت `s05_p01_rule_08`: عملگر `eq`، مقدار `1` بار، تجمیع `per_resource`، بندهای منبع: `B-05-09`
- کارت `s06_p01_rule_09`: عملگر `eq`، مقدار `8` ساعت، تجمیع `per_request`، بندهای منبع: `B-06-10`
- کارت `s07_p01_rule_03`: عملگر `lte`، مقدار `4`، تجمیع `per_actor`، بندهای منبع: `B-07-06`
- کارت `s12_p01_rule_01`: عملگر `lte`، مقدار `0`، تجمیع `per_request`، بندهای منبع: `B-12-05`
- کارت `s12_p01_rule_02`: عملگر `gte`، مقدار `120`، تجمیع `per_request`، بندهای منبع: `B-12-13`
- کارت `s12_p01_rule_03`: عملگر `lte`، مقدار `20`، تجمیع `per_request`، بندهای منبع: `B-12-16`

## اصلهای صریح

- اصل `s02_p01_principle_01` (terminal_states): `وضعیت‌های پایان‌یافته غیرقابل بازگشت هستند و پرونده به مرحله بعدی نمی‌رود` — بندها: `B-02-25`
- اصل `s04_p01_principle_01` (security_invariant): `سامانه برای پرونده‌ی غیرمجاز، وجود آن را تأیید نمی‌کند و پاسخ یافت نشد می‌دهد` — بندها: `B-04-03`
- اصل `s04_p01_principle_02` (security_invariant): `زیرمنبع از مالکیت پرونده والد تبعیت می‌کند و شناسه جایگزین کنترل مالکیت والد نمی‌شود` — بندها: `B-04-05`
- اصل `s06_p01_principle_01` (IMMUTABILITY): `تغییر یا حذف رویدادها در دفتر ممیزی ممکن نیست` — بندها: `B-06-06`
- اصل `s12_p01_principle_01` (separation_of_duties): `مدیر شعبه‌ی تأییدکننده نباید ثبت‌کننده‌ی درخواست باشد.` — بندها: `B-12-07, B-12-15`

## موارد حلنشده و خطاها

- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-01-11`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-01-12`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-01-13`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-01-15`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-03-08`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-04-11`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-05-03`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-05-12`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-09-07`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-11`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-12`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-13`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-18`
- مورد حلنشده (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\. — بندها: `B-11-20`
- خطای اعتبارسنجی: `pass 2: entity_merges: id s01_p02_entity_06 skipped for s01_p02_entity_02`
- خطای اعتبارسنجی: `pass 2: entity_merges: id s01_p02_entity_06 skipped for s01_p02_entity_04`
- خطای اعتبارسنجی: `pass 2: entity_merges: id s03_p01_entity_01 skipped for s01_p02_entity_04`
- خطای اعتبارسنجی: `pass 2: entity_merges: id s04_p01_entity_02 skipped for s04_p01_entity_02`
- خطای اعتبارسنجی: `pass 2: entity_merges: unknown or dropped id to keep: s06_p01_entity_01`
- خطای اعتبارسنجی: `pass 2: role_merges: id s03_p01_role_03 skipped for s01_p01_role_05`
