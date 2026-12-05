# مستند فنی مرحله‌ی ۶: کاتالوگ API و نگاشت سامانه

این سند رفتار `s06_system_map` و قرارداد artifactهایش را مشخص می‌کند. نتایج اجرای `20261205T122228Z-d8ffc7` در [گزارش اصلی](report.md) آمده‌اند.

## ۱. مسئولیت و مرز مرحله

مرحله‌ی ۶ کاتالوگ OpenAPI را می‌سازد و عملیات کسب‌وکار، چرخه‌ی موجودیت‌ها، فیلدها، نقش‌ها/حساب‌ها و احراز هویت را به آن وصل می‌کند. پیش‌نویس مدل از اعتبارسنجی کد می‌گذرد. این مرحله درخواست API را اجرا نمی‌کند و از وجود operation به معنی پیاده‌سازی صحیح قاعده نتیجه نمی‌گیرد.

## ۲. جایگاه در لایه‌ها و فایل‌های کد

| مسئولیت | فایل |
|---|---|
| هماهنگی و جریان مرحله | `src/modules/scenario_gen/s06_system_map.py` |
| مدل‌های OpenAPI و system map | `src/domain/system_map.py` |
| ساخت catalog و حل `$ref` محلی | `src/modules/scenario_gen/openapi_catalog.py` |
| اعتبارسنجی draft و خلاصه | `src/modules/scenario_gen/system_map_validator.py` |
| دسترسی به مدل زبانی | `src/ports/llm_provider.py`، adapter در `src/adapters/llm/` |
| اتصال stage به runner | `src/modules/registry.py`، `default_stages.py` و `entrypoints/bootstrap.py` |

ماژول مرحله مستقیماً SDK مدل یا adapter HTTP را import نمی‌کند.

## ۳. جریان پردازش

### ۳-۱. بارگیری بسته‌ی مرحله‌ی ۵

`load_package` هویت اجرا، سند، snapshot و digest artifactهای فهرست‌شده در manifest را بررسی می‌کند. inventory کسب‌وکار از `model.json` و `matrix.json` ساخته می‌شود؛ عملیات ماتریس، حتی وقتی فقط به‌عنوان affected scope در نامزد یا خانواده آمده باشد، برای نگاشت جمع‌آوری می‌شود.

### ۳-۲. ساخت API catalog

کاتالوگ‌ساز سند parsed OpenAPI 3.x را می‌گیرد. نبودن `paths` خطاست. همه‌ی `$ref`ها پیش از resolve بررسی می‌شوند؛ ارجاع بیرونی پذیرفته نیست و ارجاع محلی با cycle guard حل می‌شود. عملیات به‌صورت مرتب و قطعی به `ApiOperation` و مشخصات پارامتر/فیلد تبدیل می‌شوند. هش از JSON canonical محاسبه می‌شود.

### ۳-۳. ساخت prompt و پیش‌نویس نگاشت

مدل خلاصه‌ی موجودیت، نقش، فیلد، زوج‌های عملیات ماتریس، کاتالوگ OpenAPI، حساب‌های ارائه‌شده و hintهای اختیاری را می‌گیرد. مدل `SystemMapDraft` می‌سازد. در بیش از ۳۵ عملیات، دسته‌های حداکثر ۳۵تایی ارسال و پیش‌نویس‌ها بر اساس کلید هر بخش ادغام می‌شوند.

### ۳-۴. اعتبارسنجی قطعی

validator operation id را در catalog، resource/action را در inventory، field id را زیر موجودیت درست و username را در فهرست حساب‌ها جست‌وجو می‌کند. موارد نامعتبر در `rejected_mappings` می‌مانند؛ مواردی که پاسخ ندارند به `unmapped` تبدیل می‌شوند. وضعیت operation/field یکی از `mapped`، `partial` و `unmapped` و وضعیت نقش یکی از `mapped`، `unmapped` و `ambiguous` است.

### ۳-۵. ترمیم محدود و حالت skipped

اگر نگاشت ردشده وجود داشته باشد، یک prompt اصلاح از روی ارجاع‌های ردشده ساخته می‌شود. نتیجه فقط وقتی انتخاب می‌شود که تعداد ردها کمتر یا مساوی نگه داشته شود. در نبود target، stage می‌تواند با دلیل `no_target` skip شود؛ اگر OpenAPI برای target الزامی باشد اما موجود نباشد، خطای دامنه‌ای ایجاد می‌شود.

## ۴. قرارداد خروجی‌ها

| فایل | قرارداد |
|---|---|
| فایل `api_catalog.json`| OpenAPI version/hash/title و فهرست operationهای نرمال‌شده |
| فایل `system_map.json`| run/document/snapshot/openapi identity، auth، mappingها، rejectedها و summary |
| فایل `console/llm_progress.json`| وضعیت درخواست‌های مدل و شناسه‌ی هر فراخوانی |
| فایل `console/status.json`| `stage_outcomes` و وضعیت نهایی run |
| فایل `console/trace.jsonl`| `stage.started`، `stage.completed` و رخدادهای دیگر runner |

در `SystemMap` مقدار `catalog_operation_count` باید برابر تعداد عملیات catalog باشد. خروجی نگه‌داری‌شده در run نسخه‌ی schema `1.0` دارد.

## ۵. نمونه‌ی artifactهای اجرا

در اجرای مورد بررسی، عنوان catalog برابر `Procurement Service`، نسخه‌ی OpenAPI برابر `3.1.0` و تعداد operationها ۱۳۹ بود. `system_map.json` شامل ۱۳۳ operation mapping، ۴۱ چرخه‌ی موجودیت، ۶۷ field mapping و ۱۰ role mapping است. هش‌های سند، snapshot و OpenAPI در همان artifact آمده‌اند. همه‌ی فایل‌های منتخب در [پوشه‌ی شواهد](../evidence/runs/20261205T122228Z-d8ffc7/) هستند.

## ۶. آزمون‌های مرتبط

| آزمون | رفتار |
|---|---|
| فایل `tests/integration/test_s06_system_map.py`| ساخت map روی OpenAPI آزمایشی و حالت نبود target/OpenAPI |
| فایل `tests/unit/modules/test_openapi_catalog.py`| OpenAPI خالی، `$ref` بیرونی/محلی، چرخه و عملیات |
| فایل `tests/unit/modules/test_system_map_validator.py`| ارجاع ساختگی، وضعیت‌های map و اولویت hint |
| فایل `tests/integration/test_analysis_package.py`| بسته‌ی مرحله‌ی ۵ که stage6 مصرف می‌کند |

این فهرست شاهد وجود آزمون‌های قراردادی است؛ اجرای مجدد آزمون‌ها در این گزارش ادعا نشده است.

## ۷. راهنمای تفسیر نتیجه

ابتدا `api_catalog.json` و هش OpenAPI را بررسی کنید، سپس run/document/snapshot hashهای `system_map.json` را تطبیق دهید. شمارش summary را با فهرست mappingها کنترل کنید. `partial` یا `unmapped` باید در مصرف‌کننده حفظ شود. صفر بودن `rejected_mappings` به معنی نبود شکاف نگاشت نیست.

## ۸. محدودیت‌های این ارزیابی

- نمونه‌ی ارزیابی یک OpenAPI و سند تدارکات است.
- ۴۳ operation و ۶۲ field نگاشت نشده‌اند و سه operation mapping جزئی‌اند.
- مدل یک draft پیشنهاد می‌کند؛ validator ارجاع را می‌سنجد نه هم‌ارزی کامل رفتار endpoint و قاعده‌ی کسب‌وکار.
- نام‌های کاربری حساب‌ها از request می‌آیند؛ نقش واقعی حساب بیرون از این artifact اثبات نمی‌شود.
- این مرحله API را اجرا نمی‌کند و حکم امنیتی نمی‌دهد.

## ۹. پیوند به شواهد مشترک

فهرست artifactهای مرحله در [evidence/README.md](evidence/README.md) قرار دارد. نسخه‌ی اصلی و مشترک همه‌ی artifactهای لازم در [پوشه‌ی اجرای مورد بررسی](../evidence/runs/20261205T122228Z-d8ffc7/) است.
