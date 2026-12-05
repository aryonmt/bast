# گزارش چک ساختاری و پوشش مدل کسب‌وکار (مرحله‌ی ۳)

- شناسه‌ی اجرا: `20261205T122228Z-d8ffc7`
- هش سند: `sha256:a269d5b5e90c54b1eeffbab38d4405df4c0e97ce45efe1e3b7ef985ddd4a20b4`
- وضعیت کلی پوشش: **ناقص (دارای بند حل‌نشده)** (`incomplete`)

## خلاصه‌ی اعتبارسنجی ساختاری

| بخش | کل | معتبر | فقط‌متنی | غیرفعال | ردشده |
|---|---:|---:|---:|---:|---:|
| موجودیت‌ها | 41 | 41 | 0 | 0 | 0 |
| نقش‌های کسب‌وکار | 10 | 10 | 0 | 0 | 0 |
| فیلدهای کسب‌وکار | 67 | 67 | 0 | 0 | 0 |
| کارت‌های قاعده | 252 | 193 | 58 | 0 | 1 |
| اصل‌های صریح | 4 | 4 | 0 | 0 | 0 |

## خلاصه‌ی پوشش بندهای سند

| وضعیت پوشش | تعداد بند |
|---|---:|
| کل بندهای سند (`blocks.json`) | 678 |
| دارای قاعده (`has_rules`) | 205 |
| پشتیبان (`supporting_only`) | 10 |
| زمینه‌ای (`context_only`) | 357 |
| غیرامنیتی در انتظار مرحله‌ی ۴ (`non_security`) | 40 |
| حل‌نشده (`unresolved`) | 66 |
| پرشده‌ی خودکار (بند ساختاری جاافتاده) | 0 |
| جاافتاده‌ی غیرساختاری (`MISSING_FROM_EXTRACTION`) | 0 |
| تنزل‌یافته به‌دلیل رد همه‌ی کارت‌ها (`ALL_CARDS_REJECTED`) | 1 |

## تفکیک کارت‌ها بر اساس نوع

- نوع `data\_scope\_permission`: 26 کارت
- نوع `numeric\_limit`: 30 کارت
- نوع `operation\_constraint`: 57 کارت
- نوع `ownership`: 2 کارت
- نوع `role\_permission`: 103 کارت
- نوع `sensitive\_operation`: 4 کارت
- نوع `workflow\_transition`: 30 کارت

## موارد ردشده در چک ساختاری

- کارت `s11\_p01\_rule\_06` (بندها: `B\-11\-22`): خطاها `INVALID\_SEVERITY`

## نتیجه‌ی اعمال اصلاحات دستی (rules_override)

- هیچ فایل اصلاح دستی (`rules_override.json`) برای این اجرا ثبت نشده است.

## بندهای حل‌نشده و هشدارهای ساختاری

- بند `B-02-11` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-02-12` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-04-03` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-04-05` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-04-07` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-04-08` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-04-09` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-04-10` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-04-11` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-04-12` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-04-13` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-04-30` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-04-31` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-04-32` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-04-33` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-06-15` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-06-16` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-06-17` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-06-39` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-06-40` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-06-43` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-06-44` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-06-45` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-06-46` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-06-47` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-06-48` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-06-49` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-07-28` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-07-33` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-07-36` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-07-37` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-07-38` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-07-39` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-07-40` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-07-43` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-07-44` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-07-45` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-07-46` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-07-47` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-11-05` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-11-06` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-11-07` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-11-08` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-11-09` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-11-11` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-11-12` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-11-14` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-11-17` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-11-18` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-11-19` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-11-22` (`ALL_CARDS_REJECTED`): همه‌ی کارت‌های متصل به این بند در چک ساختاری رد یا غیرفعال شدند\.
- بند `B-12-20` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-12-22` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-12-24` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-14-10` (`EXTRACTION_FAILED`): Rule dropped: its references did not resolve; retry it as text\_only\.
- بند `B-14-15` (`EXTRACTION_FAILED`): Rule dropped: its references did not resolve; retry it as text\_only\.
- بند `B-14-18` (`EXTRACTION_FAILED`): Rule dropped: its references did not resolve; retry it as text\_only\.
- بند `B-14-23` (`EXTRACTION_FAILED`): Rule dropped: its references did not resolve; retry it as text\_only\.
- بند `B-14-24` (`EXTRACTION_FAILED`): Rule dropped: its references did not resolve; retry it as text\_only\.
- بند `B-14-82` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-14-83` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-14-84` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-14-85` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-14-87` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-14-88` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
- بند `B-14-89` (`INSUFFICIENT_CONTEXT`): Marked supporting but cited by no rule; kept as context\.
