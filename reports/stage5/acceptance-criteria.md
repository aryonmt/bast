# معیارهای پذیرش مرحله‌ی ۵

این سند رفتار `s05_matrix` را با شواهد اجرای `20261205T122228Z-d8ffc7` و آزمون‌های مرتبط می‌سنجد. قرارداد فنی در [مستند فنی](documentation.md) و تحلیل در [گزارش](report.md) آمده است.

## ۱. منبع معیارها

منبع اصلی بخش «مرحله‌ی ۵» در [architecture.md](../../docs/architecture/architecture.md) است. شناسه‌های `S5-01` تا `S5-11` در این گزارش برای ارجاع ساخته شده‌اند و در متن معماری وجود ندارند.

| شناسه | معیار | نتیجه | مدرک |
|---|---|---|---|
| S5-01 | هویت run، سند، snapshot و digest ورودی‌ها پیش از ساخت ماتریس بررسی شود و ناسازگاری متوقف کند. | برآورده | آزمون‌های [test_analysis_inputs.py](../../tests/integration/test_analysis_inputs.py) و [test_analysis_package.py](../../tests/integration/test_analysis_package.py)؛ در اجرا هر هفت digest با بایت فایل‌ها برابر بود. |
| S5-02 | هر ادعای معنایی یک disposition داشته باشد. | برآورده | آزمون `test_projection_classifies_every_claim_and_marks_unfinished_source_global` در [test_policy_projection.py](../../tests/unit/modules/test_policy_projection.py)؛ در اجرا ۱۰۱۲ disposition برابر ۱۰۱۲ ادعای معنایی بود. |
| S5-03 | ادعای ساخت‌یافته‌ی `provisional` وارد ماتریس شود. | برآورده | آزمون `test_provisional_structured_claim_still_enters_the_matrix` در [test_policy_projection_scope.py](../../tests/unit/modules/test_policy_projection_scope.py). |
| S5-04 | ابهام با دلیل و دامنه‌ی اثر ثبت شود و پیش‌فرض مجاز یا منع نسازد. | برآورده | در اجرا ۱۵۸ ابهام ثبت شد که ۱۰۹ مورد دامنه داشت؛ آزمون `test_unresolved_scope_blocks_only_related_family` در [test_permission_policy.py](../../tests/unit/modules/test_permission_policy.py). |
| S5-05 | منع یا اجازه‌ی محدود فقط در دامنه‌ی پشتیبانی‌شده ساخته شود. | بخشی | آزمون‌های [test_policy_projection.py](../../tests/unit/modules/test_policy_projection.py)؛ اجرا ۵۰ منع و ۷ `allow_only` دارد اما این گزارش هیچ‌کدام را دستی نسنجیده است. |
| S5-06 | آمادگی نگاشت جدا از آمادگی تصمیم قطعی باشد. | بخشی | در اجرا ۱۱۳ خانواده `mapping_ready` و همه `definitive_ready=false` بودند؛ اما کد فعلی این فیلدها را نمی‌نویسد. |
| S5-07 | نشانگر وضعیت کامل را صریح ثبت کند و حکم امنیتی نسازد. | برآورده | آزمون‌های `test_complete_marker_cannot_be_published_without_complete_review_and_matrix` و `test_source_coverage_incomplete_blocks_a_complete_marker`؛ در اجرا `complete=false` بود. |
| S5-08 | مصرف‌کننده بایت هر فایل را با digest تطبیق دهد و بسته‌ی مختلط یا خراب پذیرفته نشود. | برآورده | آزمون‌های `test_published_manifest_validates_bytes_and_identity`، `test_publisher_rejects_mixed_run_and_leaves_no_commit_marker` و `test_current_manifest_covers_exact_source_review_bytes`. |
| S5-09 | کامپایل دوباره‌ی یک snapshot همان ماتریس مرتب را بسازد. | برآورده‌نشده | هیچ آزمونی آن را نمی‌سنجد. این یعنی تأیید نشده، نه اینکه رد شده باشد. |
| S5-10 | (T06) خروجی ساختاریافته برای مرحله‌ی تولید سناریو قابل مصرف باشد. | بخشی | مرحله‌های ۶ و ۷ `load_package` را صدا می‌زنند؛ استفاده‌ی واقعی مرحله‌ی ۷ از ماتریس در این گزارش بررسی نشده است. |
| S5-11 | (T06) قواعد استخراج‌شده قابل بررسی و اصلاح باشند. | بخشی | ماتریس شاهد و متن ادعا را نگه می‌دارد؛ اصلاح پیش از مرحله‌ی ۵ با `rules_override.json` انجام می‌شود. |

## ۲. جمع‌بندی پذیرش

از یازده معیار، شش معیار (S5-01، S5-02، S5-03، S5-04، S5-07 و S5-08) برآورده‌اند. چهار معیار (S5-05، S5-06، S5-10 و S5-11) بخشی‌اند. یک معیار (S5-09) برآورده‌نشده است چون هیچ آزمونی آن را نمی‌سنجد.

آنچه ثابت شده: هویت و digest ورودی‌ها و نشانگر کنترل می‌شوند، هر ادعا disposition دارد، ابهام‌ها با دامنه ثبت می‌شوند و بسته‌ی ناقص به‌درستی ناقص علامت می‌خورد. آنچه ثابت نشده: پایداری بازکامپایل، رفتار مرحله‌ی ۷ با ماتریس، و درستی هر منع یا اجازه‌ی محدود در اجرای واقعی.
