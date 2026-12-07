# مستند فنی مرحله‌ی ۵: تصویر ماتریسی و انتشار بسته

این سند قرارداد مرحله‌ی `s05_matrix` را توضیح می‌دهد. نتیجه‌ی اجرای واقعی در [گزارش](report.md) و شواهد آن در [فهرست شواهد](evidence/README.md) آمده است.

## ۱. مسئولیت و مرز مرحله

مرحله‌ی ۵ ادعاهای بازبینی‌شده‌ی مرحله‌ی ۴ را به تصویر تنک قواعد، فهرست ابهام‌ها و آمادگی خانواده‌ها تبدیل می‌کند و سپس بسته را با نشانگر `analysis_manifest.json` منتشر می‌کند. مرحله هیچ فراخوانی مدل زبانی ندارد و هیچ حکم امنیتی صادر نمی‌کند.

## ۲. فایل‌های کد و مسئولیت هرکدام

| فایل | مسئولیت | زنجیره |
|---|---|---|
| فایل [s05_matrix.py](../../src/modules/doc_analysis/s05_matrix.py) | نقطه‌ی ورود مرحله، کنترل ورودی‌ها، نوشتن `matrix.json` و آمادگی خانواده‌ها | بله |
| فایل [policy_projection.py](../../src/modules/doc_analysis/policy_projection.py) | تابع `compile_policy` و `field_inventory`؛ بررسی ریسک، طبقه‌بندی و ابهام | بله |
| فایل [policy_canonical.py](../../src/modules/doc_analysis/policy_canonical.py) | تابع `canonical_action` و نام‌های متعارف؛ حل شناسه‌ها برای مرحله‌ی ۴ | بله |
| فایل [policy_deduplication.py](../../src/modules/doc_analysis/policy_deduplication.py) | کلید هم‌ارزی و جایگزینی خلاصه‌ی جدولی | بله |
| فایل [source_snapshot.py](../../src/modules/doc_analysis/source_snapshot.py) | تابع `rule_body` (بخشی) | بله |
| فایل [analysis_package.py](../../src/modules/doc_analysis/analysis_package.py) | انتشار نشانگر، بررسی نسخه، هویت و digestها، و `load_package` | بله |
| فایل [analysis_inputs.py](../../src/modules/doc_analysis/analysis_inputs.py) | بارگذاری ورودی‌های ثابت‌شده و بازسازی ledger | بله |
| فایل [analysis_intake.py](../../src/modules/doc_analysis/analysis_intake.py) | ساخت ledger ورودی و کاندیدای هر بلوک | بله |
| فایل [s4_policy_drafting.py](../../src/modules/doc_analysis/s4_policy_drafting.py) | ساخت پیش‌نویس سیاست در مرحله‌ی ۴ | خیر؛ مصرف‌کننده‌ی `s04` |
| فایل [s4_policy_drafting_prompt.py](../../src/modules/doc_analysis/s4_policy_drafting_prompt.py) | متن پرامپت پیش‌نویس مرحله‌ی ۴ | خیر |
| فایل [s4_ownership_drafting.py](../../src/modules/doc_analysis/s4_ownership_drafting.py) | پیش‌نویس مالکیت و نمایش عمومی صریح در مرحله‌ی ۴ | خیر |
| فایل [policy_evaluation.py](../../src/modules/doc_analysis/policy_evaluation.py) | ارزیاب سه‌ارزشی `PermissionPolicy` | خیر؛ بدون مصرف‌کننده‌ی تولیدی |
| فایل [stage.py](../../src/modules/stage.py) | پروتکل `Stage` و `StageContext` | بله |
| فایل [pipeline.py](../../src/modules/pipeline.py) | حلقه‌ی اجرا (بخشی) | بله |
| فایل [default_stages.py](../../src/modules/default_stages.py) | ساخت `MatrixStage(redact)` | بله |
| فایل [registry.py](../../src/modules/registry.py) | ثبت `s05_matrix` (بخشی) | بله |
| فایل [policy.py](../../src/domain/policy.py) | مدل‌های `PolicyClaim`، `PolicyUncertainty`، `PolicyProjection` و پیش‌بین‌ها | بله |
| فایل [analysis_package.py (domain)](../../src/domain/analysis_package.py) | مدل `AnalysisManifest` با `extra="forbid"` | بله |
| فایل [evidence.py](../../src/domain/evidence.py) | مدل `EvidenceSpan` | بله |
| فایل [analysis_intake.py (domain)](../../src/domain/analysis_intake.py) | مدل‌های ورودی و کاندیدا | بله |
| فایل [semantic_model.py](../../src/domain/semantic_model.py) | مدل‌های `SemanticClaim`، `SemanticSnapshot` و `SourceReviewAudit` | بله |
| فایل [document_review.py](../../src/domain/document_review.py) | مدل‌های `SourceClaim` و `WindowAudit` | بله |
| فایل [claim_review.py](../../src/domain/claim_review.py) | مدل‌های پیش‌نویس و `PolicyDraftItem` | بله |
| فایل [blocks.py](../../src/domain/blocks.py) | مدل‌های `Block` و `DocumentBlocks` | بله |
| فایل [run.py](../../src/domain/run.py) | `ArtifactRef` و `StageResult` | بله |
| فایل [request.py](../../src/domain/request.py) | مدل ورودی اجرا | بله |
| فایل [s4_symbol_inventory.py (domain)](../../src/domain/s4_symbol_inventory.py) | مدل‌های نماد و عملیات | بله |
| فایل [business_model.py](../../src/domain/business_model.py) | مدل `BusinessField` و کلاس‌های هم‌جوار (بخشی) | بله |
| فایل [cards.py](../../src/domain/cards.py) | وابستگی نوع `RuleCard` (بخشی) | بله |
| فایل [card_hoist.py](../../src/domain/card_hoist.py) | تعدیل نقش‌ها پیش از اعتبارسنجی کارت | بله |
| فایل [card_literals.py](../../src/domain/card_literals.py) | نوع‌های لفظی کارت | بله |
| فایل [structural_model.py](../../src/domain/structural_model.py) | مدل‌های `OverrideOutcome` و خلاصه‌ی ساختاری | بله |
| فایل [run_store.py](../../src/ports/run_store.py) | پورت `RunStore` | بله |
| فایل [hashing.py](../../src/kernel/hashing.py) | `sha256_hex` و `dump_artifact_json` | بله |
| فایل [errors.py](../../src/kernel/errors.py) | `Stage3DocumentMismatchError` (بخشی) | بله |

فایل‌های [s3_stable_ids.py](../../src/modules/doc_analysis/s3_stable_ids.py) و [s4_symbol_inventory.py (module)](../../src/modules/doc_analysis/s4_symbol_inventory.py) خوانده نشده‌اند، چون بررسی زنجیره‌ی واردات نشان داد که مرحله‌ی ۵ به آن‌ها وابسته نیست.

## ۳. جریان تبدیل

کنترل ورودی: `load_analysis_inputs` دیجست `blocks.json` و `model.json` را با `analysis_intake.json` می‌سنجد و ledger را دوباره می‌سازد. سپس `MatrixStage.run` تطبیق `run_id`، `document_hash` و `snapshot_id` را انجام می‌دهد؛ ناسازگاری به `Stage3DocumentMismatchError` می‌انجامد.

کامپایل: `compile_policy` ادعاها را بر اساس `claim_id` مرتب می‌کند. `_grant_projection` ریسک را می‌سنجد و `_canonical_scope` کنش را نرمال می‌کند. اگر شرط‌های `_can_compile` برقرار باشند، ادعا `compiled` است و با `claim_key` هم‌ارزها ادغام می‌شود؛ در غیر این صورت `unsupported`، `not_applicable` یا `unresolved` با ابهام است.

پس از کامپایل، `superseded_table_grants` مجوزهای جدولی خلاصه را به `not_applicable` می‌برد. آنگاه `global_incomplete` برابر است با `not source_complete` یا وجود ابهامی که دامنه ندارد.

آمادگی: `_family_readiness` برای هر زوج `(resource_id, action)` ردیف می‌سازد. در کد فعلی هر ردیف فقط `resource_id`، `action` و `reasons` دارد.

کاندیدا: `_rule_candidates` از ادعاهای غیر `unsupported` با نوع `rule` یا `exception` یا مرتبطیت `permission` می‌سازد. شاهد هر ادعا باید با `hash` و بازه‌ی بلوک منطبق باشد.

انتشار: `publish_manifest` پیش از نوشتن نشانگر، همه‌ی artifactها را می‌خواند؛ نسخه‌ی هر فایل، هویت `run_id`، `document_hash` و `snapshot_id` و digestها را می‌سنجد. اگر `complete` برابر `true` باشد و `semantic_review.semantic_complete` برابر `true` نباشد، خطا داده می‌شود.

## ۴. قرارداد matrix.json و analysis_manifest.json

### ۴-۱. matrix.json

| کلید | معنا |
|---|---|
| `schema_version` | نسخه‌ی قرارداد؛ `1.0`. |
| `run_id`، `document_hash`، `snapshot_id` | هویت اجرا، سند و snapshot. |
| `claims` | فهرست `PolicyClaim` کامپایل‌شده. |
| `rule_candidates` | ادعاهای معنایی به‌علاوه‌ی `projection_status`، `review_reason`، `policy` و `affected_scope` (در صورت وجود). |
| `uncertainties` | فهرست `PolicyUncertainty` با `scope` (یا `null` برای سراسری)، `reason`، `evidence`، `claim_id` و `revision`. |
| `dispositions` | فهرست `claim_id`، `revision` و `disposition`. |
| `family_readiness` | فهرست ردیف‌ها با `resource_id`، `action` و `reasons` (در کد فعلی). |
| `global_incomplete` | در اجرای `20261205T122228Z-d8ffc7` وجود دارد و `true` است؛ کد فعلی آن را نمی‌نویسد. |

### ۴-۲. analysis_manifest.json

| کلید | معنا |
|---|---|
| `schema_version` | `1.1` برای نشانگر فعلی. |
| `run_id`، `document_hash`، `snapshot_id` | هویت بسته. |
| `complete` | تمامیت بسته؛ برابر است با بیت بازبینی و نبود ابهام سراسری. |
| `files` | نگاشت نام فایل به `sha256:<hex>`؛ برای نسخه‌ی `1.1` هفت فایل: `blocks.json`، `model.json`، `analysis_intake.json`، `semantic_model.json`، `semantic_review.json`، `matrix.json`، `source_review.json`، و در صورت وجود `rules_override.json`. |

نسخه‌های artifactها در `_ARTIFACT_VERSIONS` تعریف شده‌اند. نشانگر نسخه‌ی `1.0` بدون `source_review.json` هم خوانده می‌شود.

## ۵. قواعد نگاشت و سقف‌ها

- ادعای `compiled` فقط وقتی است که وضعیت معنایی `supported` یا `provisional`، رمزگذاری `structured`، نوع `permission` و سیاست با شناسه و revision ادعا برابر باشد.
- کنش ناشناخته ریسک `unverified_operation` دارد و دامنه‌اش `null` می‌شود؛ این ابهام سراسری است.
- فیلدی که در مدل کسب‌وکار نیست یا به موجودیت دیگری تعلق دارد، ریسک `unverified_field_scope` دارد.
- مجوز بی‌قید ریسک `unconditional_allow_unverified` دارد؛ منع بی‌قید ریسک `unconditional_deny_unverified` دارد.
- مالکیت یا شعبه‌ای که نمایندگی نشده، `ownership_or_branch_scope_unrepresented` یا `ownership_alternative_unrepresented` می‌گیرد.
- عبارت «فقط ... قابل ...» که شرط لازم است، `necessary_condition_as_grant` می‌گیرد.
- `require` فقط شرط‌های `FactEquals` و `QuantityCompare` دارد و نقش ندارد.
- `allow_only` باید یک `AnyOf` صریح داشته باشد، وگرنه اعتبارسنجی مدل خطا می‌دهد.
- شاهد هر سیاست باید زیرمجموعه‌ی شاهد ادعا باشد.

سقف‌های مرحله‌ی ۴: `_BATCH_SIZE` برابر ۱۰، `_MAX_CALLS` برابر ۶۰ و `_MAX_INPUT_BYTES` برابر ۲۸٬۰۰۰ بایت ([s4_policy_drafting.py](../../src/modules/doc_analysis/s4_policy_drafting.py)). تصمیم ۱۵ در [decisions.md](../../docs/decisions.md) برای همین سقف ۴۸٬۰۰۰ بایت نوشته است؛ این تعارض باز است.

## ۶. بازتولید اجرا

```powershell
# از ریشه‌ی مخزن، آزمون‌های مرحله‌ی ۵ را اجرا کنید
uv run pytest tests/integration/test_analysis_package.py tests/integration/test_analysis_inputs.py tests/integration/test_s4_source_review_pass.py tests/unit/modules/test_analysis_intake.py tests/unit/modules/test_policy_canonical.py tests/unit/modules/test_policy_projection.py tests/unit/modules/test_policy_projection_scope.py tests/unit/modules/test_permission_policy.py -q

# بررسی digest فایل‌های اجرای واقعی
$run = "reports\evidence\runs\20261205T122228Z-d8ffc7"
Get-FileHash "$run\matrix.json" -Algorithm SHA256
Get-FileHash "$run\analysis_manifest.json" -Algorithm SHA256
```

خروجی مدل زبانی ممکن است بین اجراها فرق کند، پس اجرای کامل بایت‌به‌بایت تکرار نمی‌شود. digest نشانگر را با `Get-FileHash` مقایسه کنید.

## ۷. آزمون‌های مرتبط

| فایل آزمون | شمار | پوشش |
|---|---:|---|
| فایل [test_analysis_package.py](../../tests/integration/test_analysis_package.py) | ۹ | نشانگر، digestها، نسخه‌ها و رد بسته‌ی مختلط |
| فایل [test_analysis_inputs.py](../../tests/integration/test_analysis_inputs.py) | ۳ | تغییر ورودی، ledger جعلی و override |
| فایل [test_s4_source_review_pass.py](../../tests/integration/test_s4_source_review_pass.py) | ۲۲ | اجرای `MatrixStage` بر خروجی مرحله‌ی ۴ |
| فایل [test_analysis_intake.py](../../tests/unit/modules/test_analysis_intake.py) | ۴ | ledger ورودی و کاندیدای معیوب |
| فایل [test_policy_canonical.py](../../tests/unit/modules/test_policy_canonical.py) | ۱۳ | نام‌گذاری کنش و ابهام |
| فایل [test_policy_projection.py](../../tests/unit/modules/test_policy_projection.py) | ۲۴ | طبقه‌بندی هر ادعا، ابهام سراسری، آمادگی خانواده |
| فایل [test_policy_projection_scope.py](../../tests/unit/modules/test_policy_projection_scope.py) | ۵ | `allow_only`، شرط لازم و ادعای موقت |
| فایل [test_permission_policy.py](../../tests/unit/modules/test_permission_policy.py) | ۳۱ | ارزیاب سه‌ارزشی (بدون مصرف‌کننده‌ی تولیدی) |

جمع: ۱۱۱ آزمون، همه گذشتند.

## ۸. محدودیت‌های شناخته‌شده

- آزمونی برای بازکامپایل بایت‌به‌بایت وجود ندارد.
- ارزیاب `PermissionPolicy` مصرف‌کننده‌ی تولیدی ندارد.
- اجرای واقعی با کد قبلی ساخته شده است؛ فیلدهای `mapping_ready`، `definitive_ready` و `global_incomplete` در کد فعلی نیستند.
- سقف بایت پیش‌نویس در تصمیم ۱۵ و کد متفاوت است.
- اجرای `20261206T215003Z-13270a` فقط یک نمونه‌ی شش‌بندی است.
- `lint-imports`، `ruff` و `mypy` برای این گزارش اجرا نشد.
