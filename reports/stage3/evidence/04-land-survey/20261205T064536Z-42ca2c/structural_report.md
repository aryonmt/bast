# گزارش چک ساختاری و پوشش مدل کسب‌وکار (مرحله‌ی ۳)

- شناسه‌ی اجرا: `20261205T064536Z-42ca2c`
- هش سند: `sha256:6a4cadce01bf5c7fe6db7f5439ba6ecdc0a618e775e69ec29f49afc9cd2c1b05`
- وضعیت کلی پوشش: **ناقص (دارای بند حل‌نشده)** (`incomplete`)

## خلاصه‌ی اعتبارسنجی ساختاری

| بخش | کل | معتبر | فقط‌متنی | غیرفعال | ردشده |
|---|---:|---:|---:|---:|---:|
| موجودیت‌ها | 3 | 3 | 0 | 0 | 0 |
| نقش‌های کسب‌وکار | 3 | 3 | 0 | 0 | 0 |
| فیلدهای کسب‌وکار | 6 | 6 | 0 | 0 | 0 |
| کارت‌های قاعده | 8 | 7 | 1 | 0 | 0 |
| اصل‌های صریح | 0 | 0 | 0 | 0 | 0 |

## خلاصه‌ی پوشش بندهای سند

| وضعیت پوشش | تعداد بند |
|---|---:|
| کل بندهای سند (`blocks.json`) | 19 |
| دارای قاعده (`has_rules`) | 8 |
| پشتیبان (`supporting_only`) | 0 |
| زمینه‌ای (`context_only`) | 7 |
| غیرامنیتی در انتظار مرحله‌ی ۴ (`non_security`) | 1 |
| حل‌نشده (`unresolved`) | 3 |
| پرشده‌ی خودکار (بند ساختاری جاافتاده) | 0 |
| جاافتاده‌ی غیرساختاری (`MISSING_FROM_EXTRACTION`) | 0 |
| تنزل‌یافته به‌دلیل رد همه‌ی کارت‌ها (`ALL_CARDS_REJECTED`) | 0 |

## تفکیک کارت‌ها بر اساس نوع

- نوع `data\_scope\_permission`: 2 کارت
- نوع `operation\_constraint`: 1 کارت
- نوع `role\_permission`: 4 کارت
- نوع `workflow\_transition`: 1 کارت

## موارد ردشده در چک ساختاری

- هیچ موردی در چک ساختاری رد نشد.

## نتیجه‌ی اعمال اصلاحات دستی (rules_override)

- هیچ فایل اصلاح دستی (`rules_override.json`) برای این اجرا ثبت نشده است.

## بندهای حل‌نشده و هشدارهای ساختاری

- بند `B-01-02` (`EXTRACTION_FAILED`): Rule dropped: its references did not resolve; retry it as text\_only\.
- بند `B-01-09` (`EXTRACTION_FAILED`): Rule dropped: its references did not resolve; retry it as text\_only\.
- بند `B-01-11` (`EXTRACTION_FAILED`): Rule dropped: its references did not resolve; retry it as text\_only\.
