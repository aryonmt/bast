# مستند فنی مرحله‌ی ۶: کاتالوگ API و نگاشت سامانه

این سند رفتار `s06_system_map` و قرارداد artifactهایش را مشخص می‌کند. نتیجه‌های اجرا در [گزارش اصلی](report.md) آمده‌اند.

## ۱. مسئولیت و مرز مرحله

مرحله‌ی ۶ از توصیف OpenAPI یک کاتالوگ قطعی و هش‌دار می‌سازد و کارهای سند، موجودیت‌ها، فیلدها، نقش‌ها و احراز هویت را به آن کاتالوگ وصل می‌کند. ورودی کسب‌وکار از بسته‌ی منتشرشده‌ی مرحله‌ی ۵ می‌آید؛ توصیف OpenAPI را لایه‌ی `entrypoints` پیش از اجرای خط لوله واکشی کرده است.

مرز مرحله سه‌گانه است. اول، مرحله هیچ درخواستی به سامانه‌ی تحت آزمون نمی‌فرستد. دوم، ماژول آن به SDK یا آداپتور مدل زبانی وابسته نیست و فقط پورت `LlmProvider` را می‌شناسد؛ این قاعده را `lint-imports` می‌سنجد. سوم، اعتبارسنج فقط ارجاع‌ها و شکل داده را کنترل می‌کند و از وجود عملیات نتیجه نمی‌گیرد که رفتار سامانه درست است. حکم امنیتی در این مرحله تولید نمی‌شود.

## ۲. فایل‌های کد و مسئولیت هرکدام

| فایل | مسئولیت در مرحله | میزان بررسی |
|---|---|---|
| فایل [s06_system_map.py](../../src/modules/scenario_gen/s06_system_map.py) | هماهنگی بسته، دسته‌بندی، فراخوانی مدل، ترمیم و نوشتن خروجی | کامل |
| فایل [openapi_catalog.py](../../src/modules/scenario_gen/openapi_catalog.py) | استخراج عملیات، حل `$ref` محلی و هش متعارف | کامل |
| فایل [system_map_validator.py](../../src/modules/scenario_gen/system_map_validator.py) | اعتبارسنجی نگاشت و ساخت خلاصه | کامل |
| فایل [system_map_lifecycles.py](../../src/modules/scenario_gen/system_map_lifecycles.py) | اعتبارسنجی عملیات چرخه‌ی موجودیت و ناظر | کامل |
| فایل [system_map_rules.py](../../src/modules/scenario_gen/system_map_rules.py) | سازگاری کنش و روش، فیلد تمایز و شمارش بی‌نگاشت | کامل |
| فایل [system_map_s2_prompts.py](../../src/modules/scenario_gen/system_map_s2_prompts.py) | پرامپت سیستمی، داده‌ی فشرده و پرامپت ترمیم | کامل |
| فایل [matrix_roles.py](../../src/modules/scenario_gen/matrix_roles.py) | شاخص نقش ماتریس؛ در مرحله‌ی ۶ فقط `claim_role_hint` مصرف نمی‌شود | کامل |
| فایل [system_map.py](../../src/domain/system_map.py) | مدل‌های کاتالوگ، پیش‌نویس، نگاشت، ردها و خلاصه | کامل |
| فایل [default_stages.py](../../src/modules/default_stages.py) | سیم‌کشی مرحله با `TargetInputs` | بخش‌های مرتبط |
| فایل [target_inputs.py](../../src/entrypoints/target_inputs.py) | ساخت `TargetInputs` و واکشی OpenAPI | کامل |
| فایل [openapi_fetch.py](../../src/entrypoints/api/openapi_fetch.py) | واکشی محدود با مهلت و لغو | کامل |
| فایل [analysis_package.py](../../src/modules/doc_analysis/analysis_package.py) | بارگذاری و تأیید بسته‌ی مرحله‌ی ۵ | کامل |
| فایل [call_progress.py](../../src/modules/doc_analysis/call_progress.py) | ثبت فراخوانی‌ها در `llm_progress.json` | کامل |
| فایل [llm_provider.py](../../src/ports/llm_provider.py) | قرارداد مدل زبانی و خطاهای آن | کامل |
| فایل [stage.py](../../src/modules/stage.py) | پروتکل مرحله و `StageContext` | کامل |
| فایل [run.py](../../src/domain/run.py) | `StageResult`، `StageOutcome` و وضعیت اجرا | بخش‌های مرتبط |
| فایل [errors.py](../../src/kernel/errors.py) | خطاهای OpenAPI و بسته‌ی مرحله‌ی ۵ | بخش‌های مرتبط |
| فایل [pipeline.py](../../src/modules/pipeline.py) | ترتیب اجرا، `stage.completed` و وضعیت `ok` | بخش‌های مرتبط |
| فایل [registry.py](../../src/modules/registry.py) | ثبت `s06_system_map` | بخش مرتبط |
| فایل [targets.py](../../src/entrypoints/debug/targets.py) | خواندن حساب‌های آزمایشی برای کنسول دیباگ | بخش مرتبط |
| فایل [run_manager.py](../../src/entrypoints/api/run_manager.py) و [run_metadata.py](../../src/entrypoints/api/run_metadata.py) | اجرای کارگر و نوشتن `accounts.json` و `hints.json` | بخش‌های مرتبط |
| فایل [s07_objectives.py](../../src/modules/scenario_gen/s07_objectives.py) | مصرف‌کننده‌ی نقشه و `system_map_hash` | بخش‌های مرتبط |
| فایل [s08_runner.py](../../src/modules/execution/s08_runner.py) | مصرف‌کننده‌ی کاتالوگ و نقشه | بخش‌های مرتبط |

فایل `scenario_actor.py` در این مرحله import نمی‌شود؛ این موضوع از فهرست importهای `s06_system_map.py` معلوم است و محتوای آن خوانده نشده است. فایل‌های آداپتور مدل زبانی هم بررسی نشده‌اند، چون مرحله فقط به پورت وابسته است.

## ۳. جریان نگاشت

### ۳-۱. بارگذاری بسته و فهرست کسب‌وکار

تابع `load_package` در [analysis_package.py](../../src/modules/doc_analysis/analysis_package.py) فهرست فایل‌ها، نسخه‌ی طرح‌واره‌ی هر فایل، هویت اجرا، هش سند، شناسه‌ی snapshot و هش هر فایل را می‌سنجد. پرچم `complete` در همین تابع خوانده نمی‌شود. مرحله سپس از `model.json` موجودیت‌ها (با `local_id`، `name`، `aliases` و `description` تا ۱۶۰ نویسه در پرامپت)، نقش‌ها (`business_roles`) و فیلدها (`business_fields` با کلید `entity_ref` و `local_id`) را می‌خواند.

کارها از سه جای `matrix.json` جمع می‌شوند: `claims[].scope`، `rule_candidates[].affected_scope` و `rule_candidates[].policy.scope`، و `family_readiness`. هر زوج `(resource_id، action)` یک کار است. اگر موجودیتی در ماتریس باشد ولی در `model.json` نباشد، همان شناسه به‌عنوان موجودیت با نام خودش اضافه می‌شود.

### ۳-۲. ساخت کاتالوگ

تابع `build_api_catalog` در [openapi_catalog.py](../../src/modules/scenario_gen/openapi_catalog.py) این مراحل را انجام می‌دهد:

- اگر `paths` نباشد یا خالی باشد، `OpenApiMissingError` می‌دهد. اگر هیچ عملیات HTTP پیدا نشود، همین خطا را می‌دهد.
- کل سند با `reject_external_refs` بررسی می‌شود؛ هر `$ref` که با `#/` شروع نشود `OpenApiExternalRefError` می‌دهد.
- هش برابر `sha256:` و هش UTF-8 از JSON با کلیدهای مرتب، `ensure_ascii=False` و جداکننده‌ی فشرده است.
- مسیرها به ترتیب الفبایی و روش‌ها به ترتیب الفبایی بررسی می‌شوند؛ فقط کلیدهای `get`، `post`، `put`، `patch`، `delete`، `head` و `options` پذیرفته می‌شوند.
- `$ref` در مسیر، عملیات، پارامتر، بدنه، پاسخ و اسکیمای JSON با `_resolve_if_ref` و نشانگر JSON حل می‌شود؛ بازگشت به یک ارجاع قبلی با مجموعه‌ی `visited` شکسته می‌شود.
- شناسه‌ی عملیات همان `operationId` است؛ در نبود آن، `روش_اسلاگ‌مسیر` ساخته می‌شود (مثلاً `get_api_v1_items`). شناسه‌ی تکراری با `_2`، `_3` و غیره یکتا می‌شود، به ترتیب سند.
- پارامترهای سطح مسیر و پارامترهای عملیات ادغام می‌شوند و بر اساس `(location, name)` یکتا می‌شوند؛ مکان‌های مجاز `path`، `query`، `header` و `cookie` هستند.
- فیلدهای بدنه از `requestBody` و فیلدهای پاسخ از اولین کد `200` تا `204` می‌آیند. رسانه‌ی JSON به ترتیب `application/json`، سپس `application/problem+json`، سپس اولین رسانه‌ای که نامش `json` دارد انتخاب می‌شود.
- آرایه با `items` به عنصرش باز می‌شود؛ `allOf` ادغام می‌شود؛ شیء با `properties` فیلدهای مرتب دارد؛ `additionalProperties: true` یا شیء بدون خصوصیت به `response_schema_untyped` می‌رسد.
- نوع فیلد از `type` خوانده می‌شود؛ اگر فهرست باشد `null` حذف می‌شود؛ در غیر این صورت از `anyOf` یا `oneOf` اولین غیر-`null` استفاده می‌شود؛ در نهایت `object` یا `any`.
- `requires_auth` از `security` عملیات، یا در نبود آن از `security` سراسری، یا از سرآیند `Authorization` و `x-api-key` می‌آید.
- `is_destructive` فقط برای `DELETE` درست است.

### ۳-۳. ساخت پرامپت

پرامپت سیستمی در [system_map_s2_prompts.py](../../src/modules/scenario_gen/system_map_s2_prompts.py) با نسخه‌ی `2.0` است. داده‌ها در بلوک‌هایی با برچسب `name` و `fence` آمده‌اند؛ `fence` شش‌دهدهی ۱۲ نویسه‌ی اول هش بدنه‌ی JSON است. بخش‌های پرامپت کاربر این‌ها هستند: `business_inventory`، `api_catalog` (فقط عنوان و عملیات فشرده)، `test_accounts` (فقط `role`، `username` و `purpose`) و در صورت وجود `hints`. فشرده‌سازی هر عملیات شامل `operation_id`، `method`، `path`، برچسب‌ها، خلاصه تا ۱۸۰ نویسه، نام پارامترهای مسیر و پرسوجو، فیلدهای بدنه (با `*` برای الزامی)، فیلدهای پاسخ، و علامت‌های `resp_untyped` و `destructive` است.

### ۳-۴. دسته‌بندی و گذرها

- ثابت‌ها: `_MAX_OPS_PER_MAP_BATCH = 25`، `_MAX_FIELDS_PER_MAP_BATCH = 15`، `_MAX_INVALID_RETRIES = 1` (یعنی برای خروجی نامعتبر تا دو تلاش). هر فراخوانی با `temperature=0.0`، `purpose="build_system_map"` و `response_schema=SystemMapDraft` ارسال می‌شود.
- اگر تعداد کارها ۲۵ یا کمتر باشد، یک فراخوانی با کل ورودی داده می‌شود و گذر فیلد یا گذر تکمیلی اجرا نمی‌شود.
- اگر بیش از ۲۵ کار باشد، کارها در دسته‌ها ارسال می‌شوند و نقش‌ها و حساب‌ها فقط در دسته‌ی نخست. اگر فیلد باشد، گذر فیلدها (دسته‌های ۱۵تایی) اجرا می‌شود.
- گذر تکمیلی (`map_remaining`) فقط برای عملیات‌های کاتالوگ بی‌نگاشت اجرا می‌شود که روش آن‌ها `POST`، `PUT`، `PATCH` یا `DELETE` است یا مسیرشان واژه‌ای مثل `download`، `attachment`، `summary`، `report`، `export`، `user`، `audit` یا `profile` دارد، و در نام یا مسیرشان `login`، `logout`، `health`، `ready`، `metrics` یا `openapi` نیست.
- شناسه‌ی فراخوانی‌ها در `llm_progress.json` به شکل `s06-NNN:برچسب` ثبت می‌شود (برچسب‌ها: `map_N`، `map_fields`، `map_fields_N`، `map_remaining`، `repair`).
- ادغام: عملیات بر کلید `(resource_id، action)`؛ شناسه‌ها با حفظ ترتیب یکتا می‌شوند و اولین نگاشت غیرخالی حفظ می‌شود. چرخه بر `resource_id` و فیلد بر `(resource_id، field_id)` با اولویت نگاشت دارای مقدار. نقش بر `role_id` و نام‌های کاربری با اجتماع یکتا.

### ۳-۵. اعتبارسنجی

تابع `validate_system_map` در [system_map_validator.py](../../src/modules/scenario_gen/system_map_validator.py) به این ترتیب اجرا می‌شود:

۱. نرمال‌سازی ناظرها (`_normalize_observer_roles`): نام ناظر با تطبیق بی‌حساسیت به حروف با نام نقش یا شناسه‌ی نقش، یا با نام کاربری حساب به نقش حساب، یا با پسوند `_<نام>` اگر یک نتیجه باشد، اصلاح می‌شود.
۲. احراز هویت (`_validate_auth`): شناسه‌ی عملیات از hint یا پیش‌نویس؛ اگر در کاتالوگ نیست، رد با `operation_id_not_in_openapi`. فیلدهای نام کاربری و رمز باید در بدنه‌ی عملیات باشند؛ وگرنه رد با `field_not_in_auth_request_body`.
۳. عملیات کار (`_validate_operations`): برای هر کلید از اجتماع ورودی و پیش‌نویس؛ شناسه‌ها از override یا پیش‌نویس؛ رد با `operation_id_not_in_openapi` یا `action_method_mismatch` (مگر در حالت override)؛ اگر عملیات `DELETE` در نگاشت بماند، یادداشت افزوده می‌شود؛ وضعیت با `_resolve_op_status` تعیین می‌شود؛ سپس `_with_discriminators` فیلد تمایز را برای عملیات مشترک میان چند کار یک موجودیت ثبت می‌کند.
۴. چرخه‌ی موجودیت (`validate_lifecycles`): برای هر موجودیت از اجتماع مدل و پیش‌نویس. عملیات ایجاد غیر `GET` و بدون تعلق به موجودیت دیگر؛ عملیات خواندن `GET` و بدون تعلق به موجودیت دیگر مگر با پیشوند مسیر مشترک؛ فهرست فقط وجود شناسه. ناظر باید نقش مجاز یا حساب باشد؛ رد با `observer_role_unknown`. رد عملیات با `lifecycle_op_not_for_entity` یا `operation_id_not_in_openapi`.
۵. فیلدها (`_validate_fields`): override از `field_overrides` یا پیش‌نویس. اگر نام API در فیلدهای شناخته‌شده‌ی عملیات‌های نگاشت‌شده‌ی همان موجودیت نیست: اگر پاسخ بی‌ساختار است، یادداشت «Unverified in OpenAPI (untyped response schema)»، وگرنه رد با `api_field_not_in_openapi` و حذف نام API. فیلدهای شناخته‌شده شامل بدنه، پاسخ، پارامترهای مسیر و پرسوجو و بخش‌های مسیر است.
۶. نقش‌ها (`_validate_roles`): نام کاربری باید در حساب‌های ورودی باشد؛ رد با `account_username_not_provided`. وضعیت `unmapped` اگر حسابی نماند، و در غیر این صورت `mapped` یا وضعیت پیش‌نویس (از جمله `ambiguous`).
۷. خلاصه (`_build_summary`) و `catalog_operations_unmapped` (در [system_map_rules.py](../../src/modules/scenario_gen/system_map_rules.py)).

### ۳-۶. ترمیم و انتخاب نسخه

اگر `rejected_mappings` خالی نباشد، یک پرامپت ترمیم ساخته می‌شود که پرامپت اصلی کامل را با فهرست ردها و `valid_operation_ids` دارد. نسخه‌ی ترمیم‌شده فقط وقتی انتخاب می‌شود که تعداد ردها بیشتر نشده باشد و `_mapped_count` کم نشده باشد؛ `_mapped_count` برابر است با جمع `operations_mapped`، `operations_partial`، `fields_mapped` و `roles_mapped`. خطای `LlmError` در ترمیم خطای مرحله نیست؛ ترمیم فقط لغو می‌شود.

### ۳-۷. حالت‌های skipped و خطا

- OpenAPI برابر `None` باشد: خروجی `{"skipped": "no_target"}` در `system_map.json`؛ `api_catalog.json` نوشته نمی‌شود.
- OpenAPI برابر `{}` باشد: `{"skipped": "no_openapi"}`.
- اگر `require_openapi` درست باشد و OpenAPI خالی باشد: `OpenApiMissingError` (فقط در آزمون‌ها فعال است).
- اگر OpenAPI ناتهی اما نامعتبر باشد (بی‌`paths` یا با `$ref` بیرونی): خطا از مرحله بیرون می‌آید و اجرا با خطا تمام می‌شود.

## ۴. قرارداد api_catalog.json و system_map.json

### ۴-۱. api_catalog.json

| نام فیلد | معنی |
|---|---|
| فیلد `schema_version` | نسخه‌ی طرح‌واره؛ مقدار `1.0` |
| فیلد `openapi_version` | مقدار `openapi` یا `swagger` سند |
| فیلد `openapi_hash` | `sha256:` هش JSON متعارف کل سند |
| فیلد `title` | مقدار `info.title` |
| فیلد `operations` | فهرست مرتب عملیات (شرح زیر) |

هر عملیات شامل `operation_id`، `method` (یکی از `GET`، `POST`، `PUT`، `PATCH`، `DELETE`، `HEAD`، `OPTIONS`)، `path`، `tags`، `summary`، `description`، `path_params` و `query_params` (هر کدام با `name`، `location`، `required`، `schema_type`)، `request_body_fields` و `response_fields` (هر کدام با `name`، `schema_type`، `required`)، `response_schema_untyped`، `is_destructive` و `requires_auth` است.

### ۴-۲. system_map.json

| نام فیلد | معنی |
|---|---|
| فیلد `schema_version` | نسخه‌ی طرح‌واره؛ مقدار `1.0` |
| فیلد `run_id`، `document_hash`، `snapshot_id` | هویت بسته‌ی مرحله‌ی ۵ که نگاشت از آن ساخته شده |
| فیلد `openapi_hash` | هش کاتالوگ؛ همان مقدار `openapi_hash` در `api_catalog.json` |
| فیلد `catalog_operation_count` | تعداد عملیات کاتالوگ؛ در اجرای مقایسه‌ای `86` |
| فیلد `auth` | `operation_id`، `username_field`، `credential_field`، `auth_response_field`، `status`، `notes` |
| فیلد `operation_mappings` | هر مورد: `resource_id`، `action`، `operation_ids`، `status` (`mapped`، `partial`، `unmapped`)، `notes`، `discriminator_field` |
| فیلد `entity_lifecycles` | هر موجودیت: `resource_id`، `create_op`، `read_op`، `list_search_ops`، `observer_role`، `notes` |
| فیلد `field_mappings` | هر فیلد: `resource_id`، `field_id`، `api_field`، `field_role` (`id`، `owner`، `state`، `amount`، `counter`، `private`، `other`)، `status`، `notes` |
| فیلد `role_mappings` | هر نقش: `role_id`، `role_name`، `account_usernames`، `status` (`mapped`، `unmapped`، `ambiguous`)، `notes` |
| فیلد `rejected_mappings` | هر رد: `section`، `target`، `invalid_ref`، `reason` |
| فیلد `summary` | `operations_mapped`، `operations_partial`، `operations_unmapped`، `catalog_operations_unmapped`، `fields_mapped`، `fields_unmapped`، `roles_mapped`، `roles_unmapped`، `roles_ambiguous`، `rejected_mappings` |

علت‌های رد: `operation_id_not_in_openapi`، `action_method_mismatch`، `field_not_in_auth_request_body`، `api_field_not_in_openapi`، `account_username_not_provided`، `lifecycle_op_not_for_entity`، `observer_role_unknown`.

## ۵. قواعد اعتبارسنجی نگاشت

| قاعده | نتیجه | آزمون یا شاهد |
|---|---|---|
| شناسه‌ی عملیات ناشناخته | رد با `operation_id_not_in_openapi` | `test_quarantines_hallucinated_refs_and_preserves_unmapped_items` |
| روش HTTP ناسازگار با کنش خواندن یا ایجاد | رد با `action_method_mismatch` | `test_read_cannot_map_to_a_post_operation` |
| به‌روزرسانی روی ایجاد مجموعه (POST) | رد | `test_update_cannot_map_to_a_collection_create_operation` |
| به‌روزرسانی روی زیرمسیر عمل | پذیرفته | `test_update_may_use_an_action_sub_path_of_the_entity` |
| کنش‌های بدون قاعده (مثل تأیید یا رد) | هر روشی پذیرفته می‌شود | بدون آزمون اختصاصی (شاخه‌ی `return True`) |
| عملیات مشترک میان چند کار | فیلد تمایز `discriminator_field` | `test_shared_operation_records_the_discriminating_body_field` |
| عملیات `DELETE` در نگاشت | پذیرفته با یادداشت | `test_quarantines_hallucinated_refs_and_preserves_unmapped_items` (یادداشت) |
| فیلد بدنه‌ی احراز هویت ناموجود | رد با `field_not_in_auth_request_body` | `test_quarantines_hallucinated_refs_and_preserves_unmapped_items` |
| فیلد API خارج از عملیات موجودیت | رد با `api_field_not_in_openapi` | `test_quarantines_hallucinated_refs_and_preserves_unmapped_items`؛ مسیر یادداشت پاسخ بی‌ساختار آزمون ندارد |
| فیلد API به بخش مسیر عملیات | پذیرفته | `test_field_can_map_to_a_literal_path_segment_of_a_mapped_operation` |
| عملیات ایجاد با روش GET یا متعلق به موجودیت دیگر | رد با `lifecycle_op_not_for_entity` | `test_lifecycle_operations_must_not_belong_to_another_entity` |
| عملیات خواندن غیر GET در چرخه | رد با `lifecycle_op_not_for_entity` | بدون آزمون مستقیم |
| عملیات فهرست یا جست‌وجو در چرخه | فقط وجود شناسه بررسی می‌شود | بدون آزمون؛ روش HTTP کنترل نمی‌شود |
| ناظر ناشناخته | رد با `observer_role_unknown` | `test_quarantines_hallucinated_refs_and_preserves_unmapped_items` |
| نام کاربری حساب ناشناخته | رد با `account_username_not_provided` | `test_quarantines_hallucinated_refs_and_preserves_unmapped_items` |
| نقش بدون حساب معتبر | وضعیت `unmapped` | `test_quarantines_hallucinated_refs_and_preserves_unmapped_items` (`role_02`) |
| hint دستی عملیات | جای خروجی مدل را می‌گیرد و بررسی کنش و روش را معاف می‌شود (شناسه‌ی عملیات همچنان باید در کاتالوگ باشد) | `test_hints_override_model_guesses` |
| بیش از ۲۵ کار | ارسال دسته‌ای | بدون آزمون |
| ترمیم | جایگزینی فقط با شرط تعداد ردها و نگاشت‌های معتبر | `test_stage6_repair_never_replaces_map_with_a_worse_one` |

## ۶. بازتولید اجرا

دستورهای زیر را از ریشه‌ی مخزن در PowerShell اجرا کنید:

```powershell
uv run pytest tests/integration/test_s06_system_map.py tests/unit/modules/test_openapi_catalog.py tests/unit/modules/test_system_map_validator.py tests/unit/modules/test_system_map_rules.py tests/unit/modules/test_matrix_role_hint.py -q
uv run pytest tests/integration/test_analysis_package.py tests/unit/entrypoints/test_openapi_fetch.py -q
uv run lint-imports
```

برای خواندن ارقام شواهد باید فایل‌های `outputs/18-api_catalog.json`، `outputs/19-system_map.json` و `console/trace.jsonl` پوشه‌ی `reports/evidence/runs/20261206T200016Z-269a83` را با مفسر `.venv` و با پرچم `-I` بخوانید و شمارش کنید. اجرای زنده‌ی مرحله‌ی ۶ به یک سامانه‌ی آزمایشی در حال اجرا و تنظیم حساب‌ها نیاز دارد؛ این گزارش آن را اجرا نکرد و از فایل `.env` هم چیزی نخواند.

## ۷. آزمون‌های مرتبط

| فایل آزمون | تعداد | نتیجه | پوشش |
|---|---:|---|---|
| فایل [test_s06_system_map.py](../../tests/integration/test_s06_system_map.py) | ۴ | گذشت | مسیر کامل با OpenAPI املاک، حالت `no_target`، خطای بدون هدف با `require_openapi`، ترمیم که نسخه‌ی بدتر را نمی‌گیرد |
| فایل [test_openapi_catalog.py](../../tests/unit/modules/test_openapi_catalog.py) | ۱۲ | گذشت | هم‌ارزی هش در چهار سامانه‌ی آزمایشی، رد `$ref` بیرونی، حل `$ref` محلی، چرخه، عملیات مخرب، تکرار شناسه |
| فایل [test_system_map_validator.py](../../tests/unit/modules/test_system_map_validator.py) | ۲ | گذشت | ارجاع ساختگی، `unmapped` حفظ‌شده، اولویت hint |
| فایل [test_system_map_rules.py](../../tests/unit/modules/test_system_map_rules.py) | ۹ | گذشت | سازگاری روش و کنش، زیرمسیر، چرخه، فیلد تمایز، شمارش بی‌نگاشت، فیلد زیرمسیر |
| فایل [test_matrix_role_hint.py](../../tests/unit/modules/test_matrix_role_hint.py) | ۴ | گذشت | `claim_role_hint` (مرحله‌ی ۷) |
| فایل‌های [test_analysis_package.py](../../tests/integration/test_analysis_package.py) و [test_openapi_fetch.py](../../tests/unit/entrypoints/test_openapi_fetch.py) | ۱۰ | گذشت | بسته‌ی مرحله‌ی ۵ و واکشی OpenAPI |

جمع آزمون‌های هسته ۳۱ و با دو فایل مرتبط ۴۱ است؛ همه با `uv run pytest` گذشتند. آزمون‌های `index_matrix_roles` فقط به‌طور غیرمستقیم از آزمون‌های مرحله‌ی ۷ پوشش دارند که در این گزارش اجرا نشدند.

## ۸. محدودیت‌های شناخته‌شده

- کارها، فیلدها و نقش‌های خارج از ورودی مرحله‌ی ۵ در خروجی می‌مانند؛ اعتبارسنج مجموعه‌ی ورودی و پیش‌نویس را جمع می‌کند.
- عملیات فهرست و جست‌وجو در چرخه‌ی موجودیت فقط از نظر وجود شناسه بررسی می‌شوند.
- کنش‌های بدون قاعده‌ی تطبیق، از جمله تأیید، هر روشی از جمله `GET` را می‌پذیرند.
- عملیات `DELETE` پذیرفته می‌شود و فقط یادداشت می‌گیرد.
- حساب‌ها و hintهای REST API به مرحله نمی‌رسند؛ `require_openapi` در سیم‌کشی پیش‌فرض `false` است.
- توصیف OpenAPI ناتهی اما بی‌`paths` یا با `$ref` بیرونی باعث شکست اجرا می‌شود، نه `skipped`.
- پرچم `complete` بسته‌ی مرحله‌ی ۵ خوانده نمی‌شود.
- نسخه‌ی ترمیم‌شده در خروجی ردپا ندارد و اندازه‌ی پرامپت ترمیم اندازه‌گیری نشده است.
- در مرحله‌ی ۷ مقدار `system_map_hash` هش OpenAPI است.
- وضعیت مرحله‌ی ۶ برای خروجی `skipped` برابر `ok` ثبت می‌شود.
- گذر فیلد و گذر تکمیلی فقط وقتی اجرا می‌شوند که کارها بیش از ۲۵ باشد؛ در غیر این صورت فیلدها در همان فراخوانی اصلی می‌آیند.
- در ادغام دسته‌ها، ترتیب شناسه‌های عملیات از ترتیب ادغام پیروی می‌کند و مشخص نیست آیا این ترتیب با اجرای دوباره همیشه یکسان است.
