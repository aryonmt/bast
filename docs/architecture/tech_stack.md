# بررسی و انتخاب ابزارها و فناوری‌های مورد نیاز

**تسک:** T01 — بررسی و انتخاب ابزارها و فناوری‌های مورد نیاز (Epic 1) · **وضعیت:** تک‌استک مراحل ۱ تا ۷ در کد پیاده‌سازی و در `pyproject.toml` قفل شده است · **پشتوانه:** `architecture.md` و `architecture.html`

> این سند هم مثل `architecture.md` بر پایه‌ی کد واقعی مخزن به‌روز نگه داشته می‌شود. بخش‌های مربوط به مراحل **۱ تا ۷**، لایه‌ی LLM، OpenAPI، آرتیفکت‌ها و ابزارهای کیفیت کد دقیقاً با پیاده‌سازی فعلی (`src/` و `pyproject.toml`) هم‌تراز شده‌اند؛ بخش‌های مربوط به طراحی مراحل **۸ تا ۱۰** (حلقه‌ی عامل، دروازه‌ی ایمنی و Recorder) بدون تغییر حفظ شده‌اند.

## ۰. اصول انتخاب

انتخاب‌ها از اصل‌های `architecture.md` پیروی می‌کنند:

- کمترین تعداد ابزار و کتابخانه‌ی ضروری؛ همه‌چیز در یک زبان (Python 3.12).

- کد مرز، ثبت و حکم را نگه می‌دارد؛ مدل زبانی هیچ‌وقت کلاینت شبکه‌ی آزاد یا اجازه‌ی اجرای مستقیم درخواست ندارد.

- هیچ پایگاه داده، صف پیام یا چارچوب Agent سنگینی اضافه نمی‌شود مگر نیاز واقعی اثبات شود.

- ابزار باید قرارداد و خروجی قابل‌اعتبارسنجی داشته باشد (Pydantic v2 Schema، نه حدس متنی).

- معماری پورت و آداپتور با `import-linter` و آزمون‌های معماری (`tests/architecture/test_architecture.py`) به‌صورت خودکار محافظت می‌شود (`entrypoints > adapters > modules > ports > domain > kernel`).

- چیزی که SOW و `architecture.md` صریحاً خارج از دامنه‌ی PoC گذاشته‌اند (UI، PDF/DOCX، داشبورد، تست قالبی بدون مدل زبانی، هم‌زمانی واقعی) اینجا فقط برای تکمیل بررسی T01 ارزیابی می‌شود، نه برای ورود به وابستگی‌های اجرایی این نسخه.

## ۱. ابزارهای تحلیل مستندات (مراحل ۱ تا ۵)

### ۱-۱. پارس Markdown

**انتخاب (پیاده‌شده در `src/adapters/markdown/`):** `markdown-it-py>=3.0.0,<4.0.0` با `MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])`، به‌علاوه‌ی پیمایش `SyntaxTreeNode`. گزینه‌ی `html` صریح نوشته می‌شود تا پذیرش HTML خام به پیش‌فرض پنهان پریست تکیه نکند.

مرحله‌ی ۱ (`s01_ingest`) تقسیم را بر اساس درخت ساختاری (AST) انجام می‌دهد، نه Regex یا حدس مرز. `markdown-it-py` برای هر توکن بلوکی `token.map = [start, end]` می‌دهد که مستقیماً به `line_start`/`line_end` بند تبدیل می‌شود، و با `SyntaxTreeNode` درخت تمیزی برای پیمایش عنوان‌ها، فهرست‌های تودرتو، جدول‌های GFM و بلوک‌های کد/نقل‌قول می‌دهد.

| گزینه                | ارزیابی                                                                                             | وضعیت                      |
| -------------------- | --------------------------------------------------------------------------------------------------- | -------------------------- |
| **`markdown-it-py`** | توکن‌ها موقعیت خط دارند؛ پشتیبانی کامل CommonMark+GFM؛ بالغ و پرکاربرد در Python                    | **انتخاب‌شده و پیاده‌شده** |
| `mistune` v3         | سریع‌تر، ولی نگاشت خط به تمیزی `token.map` روی همه‌ی گره‌های بلوکی نیست؛ سرعت اولویت این مرحله نیست | ردشده                      |
| `marko`              | AST دارد، اما کندتر و اکوسیستم کوچک‌تر                                                              | ردشده                      |
| `python-markdown`    | خروجی مستقیم HTML/ElementTree می‌دهد، نه درخت وفادار به منبع با شماره‌ی خط                          | ردشده                      |
| `cmarkgfm`           | فقط رندر به HTML؛ AST با شماره‌ی خط در دسترس Python نیست                                            | ردشده                      |

پیکربندی `linkify-it-py` اضافه نمی‌شود، چون تبدیل خودکار متن شبه‌لینک به لینک لازم این پروژه نیست و فقط ریسک تغییر ناخواسته‌ی متن را اضافه می‌کند.

### ۱-۲. پاک‌سازی HTML خام و محتوای پنهان

**انتخاب (پیاده‌شده در `html_sanitize.py` و `html_tags.py`):** `beautifulsoup4>=4.12.0,<5.0.0` با پارسر داخلی `html.parser`، به‌علاوه‌ی `tinycss2>=1.3.0,<1.6.0` برای خواندن مقدار `style`.

- `BeautifulSoup(html, "html.parser")` چون `Tag.sourceline`/`Tag.sourcepos` را به‌صورت بومی می‌دهد (برخلاف `lxml` که این دو را در `bs4` پشتیبانی نمی‌کند)؛ بدون این دو، موقعیت `sanitization_events` در سند اصلی قابل محاسبه نیست.

- `tinycss2.parse_declaration_list` برای پارس مقدار واقعی `style`، به‌جای جست‌وجوی رشته‌ای به دنبال `display:none` که با فاصله، حروف بزرگ یا ترتیب متفاوت دور زده می‌شود.

- این پاک‌سازی فقط روی توکن‌های `html_block` **و** `html_inline`ای اجرا می‌شود که خود `markdown-it-py` تشخیص داده است؛ هرگز روی `code_block`/`code_inline`/`fence` و هرگز با Regex روی متن خام اجرا نمی‌شود.

| گزینه                                             | ارزیابی                                                                                                                   | وضعیت                      |
| ------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- | -------------------------- |
| **`beautifulsoup4` (`html.parser`) + `tinycss2`** | پیمایش DOM کامل، `sourceline`/`sourcepos` بومی، پارس واقعی CSS درون‌خطی                                                   | **انتخاب‌شده و پیاده‌شده** |
| `nh3` (اتصال به `ammonia`/Rust)                   | سریع و امن برای حذف تگ بر پایه‌ی فهرست مجاز، ولی منطق `aria-hidden`/`display:none` و ثبت رخداد با موقعیت در آن جایی ندارد | ردشده برای این مرحله       |
| `bleach`                                          | دیگر نگهداری نمی‌شود (Deprecated)                                                                                         | ردشده                      |
| `lxml.html.clean`                                 | نیاز به وابستگی سیستمی `libxml2`؛ در `bs4` با آن `sourceline`/`sourcepos` در دسترس نیست                                   | ردشده                      |

### ۱-۳. نرمال‌سازی یونیکد فارسی

**انتخاب (پیاده‌شده در `src/domain/unicode_policy.py` و `src/adapters/markdown/normalize.py`):** کتابخانه‌ی استاندارد `unicodedata`، بدون کتابخانه‌ی خارجی.

یک فهرست بسته و نسخه‌دار از کدپوینت‌ها اعمال می‌شود: نیم‌فاصله (`U+200C`) و `U+200D` حفظ می‌شوند؛ `U+061C`/`U+200E`/`U+200F` حفظ و ثبت می‌شوند؛ نویسه‌های جهت‌دهی ناایمن (`U+202A`–`U+202E` و `U+2066`–`U+2069`) حذف و در `unicode_warnings` ثبت می‌شوند.

### ۱-۴. مدل‌های دامنه و اعتبارسنجی قطعی (مراحل ۱ تا ۷)

**انتخاب:** `Pydantic v2` (`pydantic>=2.8,<3`) با مدل‌های `frozen=True` و `extra="forbid"` برای تمام قراردادهای دامنه در `src/domain/`:

- مرحله‌ی ۱: `blocks.py` (`Block`، `BlocksDocument` نسخه‌ی `1.1`)

- مرحله‌ی ۲: `business_model.py`، `cards.py`، `dropped_items.py`

- مرحله‌ی ۳: `analysis_intake.py`، `structural_model.py`

- مرحله‌ی ۴: `document_review.py`، `candidate_review.py`، `global_review.py`، `repair.py`، `semantic_model.py` (نسخه‌ی `1.1`)

- مرحله‌ی ۵: `policy.py`، `analysis_package.py`

- مرحله‌ی ۶: `system_map.py` (`ApiCatalog`، `ApiOperation`، `ApiParam`، `ApiField`، `SystemMap`)

- مرحله‌ی ۷: `scenarios.py` (`ScenarioBatchDraft`، `SecurityScenario`، `RequiredEvidence`، `ApiBinding`، `ObjectivesArtifact`)

### ۱-۵. PDF و DOCX — خارج از دامنه‌ی این نمونه

ورودی این نسخه فقط Markdown فارسی است. برای فاز بعد:

| فرمت | نامزد فاز بعد          | نکته                                                                                                               |
| ---- | ---------------------- | ------------------------------------------------------------------------------------------------------------------ |
| DOCX | `python-docx`          | خواندن مستقیم درخت پاراگراف/Heading/جدول بدون وابستگی باینری خارجی                                                 |
| PDF  | `PyMuPDF` یا `Docling` | PDF فارسی معمولاً مشکل ترتیب منطقی/بصری RTL و جدول دارد؛ خروجی باید پیش از ورود به مرحله‌ی ۱ به Markdown تبدیل شود |

## ۲. روش‌های استفاده از LLM و Agent برای استخراج قواعد

### ۲-۱. فراخوانی مدل: پورت `LlmProvider` + آداپتور مستقیم Gemini روی `httpx`

**انتخاب (پیاده‌شده در `src/ports/llm_provider.py` و `src/adapters/llm/`):** به‌جای اضافه کردن SDKهای سنگین چندگانه (`openai` / `anthropic`)، تمام مراحل دارای مدل زبانی (مراحل ۲، ۴، ۶ و ۷) پشت پورت واحد `LlmProvider` کار می‌کنند:

```
class LlmProvider(Protocol):
    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]: ...

```

- **آداپتور `GeminiProvider` (`src/adapters/llm/gemini.py`):** مستقیماً با `httpx` به Gemini REST API متصل می‌شود و `responseJsonSchema` بومی را از مدل Pydantic می‌سازد؛ بنابراین بدون وابستگی SDK اضافی، خروجی JSON ساختاریافته و معتبر می‌گیرد.

- **مدیریت سهمیه، صف و استخر کلید (`src/adapters/llm/throttled.py`):** `ThrottledLlmProvider` فاصله‌ی زمانی بین درخواست‌ها را کنترل می‌کند و `KeyPoolLlmProvider` روی چند کلید API چرخش/Failover انجام می‌دهد، کلیدهایی را که سهمیه‌ی روزانه‌شان (`quota=rpd`) تمام شده تا پایان روز UTC کنار می‌گذارد و تلاش دوباره روی `Timeout` را محدود نگه می‌دارد.

- **بازیافت و اعتبارسنجی پاسخ (`src/adapters/llm/answers.py`):** پاسخ خام را با Pydantic v2 اعتبارسنجی می‌کند و در مدل‌های لیستی می‌تواند اقلام معتبر را حتی هنگام خراب‌بودن یک قلم نجات دهد (salvage).

- **ثبت پیشرفت زنده (`src/modules/doc_analysis/call_progress.py` و `live_review_progress.py`):** هر فراخوانی با `purpose`، `call_ref`، مدت زمان و وضعیت در `llm_progress.json` ثبت می‌شود.

| گزینه                                                           | ارزیابی                                                                                                                                                  | وضعیت                      |
| --------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------- |
| **آداپتور مستقیم روی `httpx` + پورت `LlmProvider` + `KeyPool`** | بدون وابستگی SDK اضافه؛ کنترل کامل روی `responseJsonSchema`، Timeout، استخر چندکلیدی و سانسور خطاها؛ تعویض سرویس‌دهنده فقط با پیاده‌سازی یک آداپتور جدید | **انتخاب‌شده و پیاده‌شده** |
| SDK رسمی `openai` / `anthropic`                                 | در طراحی اولیه نامزد بودند، ولی در پیاده‌سازی فعلی Gemini مستقیم روی `httpx` جایگزین آن‌ها شد تا وابستگی‌ها کمینه بماند                                  | جایگزین ممکن در فاز بعد    |
| `LiteLLM`                                                       | لایه‌ی انتزاعی اضافه که تفاوت‌های `responseJsonSchema` و مدیریت خطای سهمیه را پنهان می‌کند                                                               | ردشده                      |
| `Instructor`                                                    | با `responseJsonSchema` بومی + اعتبارسنجی/salvage داخلی `answers.py` تکراری است                                                                          | غیرضروری                   |
| `PydanticAI`                                                    | کنترل مستقیم صف، سقف فراخوانی و گیت‌های ایمنی در کد پروژه ساده‌تر و شفاف‌تر است                                                                          | ردشده                      |

### ۲-۲. تفکیک نقش «پیشنهاددهنده (مدل الف)» و «داور (مدل ب)»

در کد فعلی (`src/entrypoints/bootstrap.py` و `src/modules/default_stages.py`) دو نمونه‌ی جداگانه‌ی `LlmProvider` به پایپلاین تزریق می‌شود:

- **مدل پیشنهاددهنده (`llm` / Model A):** در مرحله‌ی ۲ (`s02_extract`)، دور پیشنهاد ترمیم در مرحله‌ی ۴ (`RepairCoordinator`)، مرحله‌ی ۶ (`s06_system_map`) و مرحله‌ی ۷ (`s07_objectives`).

- **مدل داور مستقل (`reviewer` / Model B):** در مرحله‌ی ۴ (`SourceReviewer`، `CandidateReviewer`، `policy_drafting`، `GlobalReviewer` و بازبینی ترمیم در `RepairCoordinator`).

هر دو نقش از طریق تنظیمات محیط (`BAST_GEMINI_MODEL` و `BAST_REVIEWER_MODEL` در `src/entrypoints/settings.py`) قابل پیکربندی روی مدل‌های متفاوت هستند و به‌دلیل جداسازی کامل پشت `LlmProvider`، اتصال مدل ب به یک سرویس‌دهنده‌ی مستقل دیگر بدون تغییر در منطق مراحل ۱ تا ۷ ممکن است.

**قرارداد Schema در مراحل ۱ تا ۷:** همه‌ی مدل‌های پیش‌نویس ارسالی به LLM در `src/domain/` تخت و غیربازگشتی طراحی شده‌اند (بدون `$ref` خودارجاع). در مرحله‌ی ۷ به‌جای درخت بازگشتی `violation_claim`، قالب `ScenarioBatchDraft` با شاهد ماشینی تخت `RequiredEvidence` (`body_has_marker`، `field_changed`، `state_is`، `counter_gt`، `field_value_present`) استفاده می‌شود.

### ۲-۳. حلقه‌ی Agent (مرحله‌ی ۸)

**انتخاب:** حلقه‌ی ساده‌ی Python با پنج ابزار بسته (`call`, `read`, `bind`, `seed`, `finish` — دقیقاً طبق جدول مرحله‌ی ۸ معماری)، مدل زبانی هیچ‌وقت کلاینت شبکه یا HTTP آزاد ندارد.

جریان بین مرحله‌ها خطی است؛ فقط مرحله‌ی ۸ به تصمیم‌گیری پویا بر اساس پاسخ سامانه نیاز دارد، و آن هم برای هر هدف مستقل و کوتاه است (سقف ۲۰ درخواست). حلقه‌ی اختصاصی کنترل ابزارها، سقف گام/زمان/درخواست، و استقلال منطق ایمنی از تصمیم مدل را ساده نگه می‌دارد.

| گزینه                     | ارزیابی                                                                                                                                         | وضعیت          |
| ------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- | -------------- |
| **حلقه‌ی اختصاصی Python** | کنترل کامل روی قفل‌های دروازه (رد `finish` قبل از `control_check`، تبدیل خودکار شناسه به متغیر، نشانه‌ی یکتا)؛ بدون وابستگی اضافه               | **انتخاب‌شده** |
| `LangGraph`               | نقطه‌قوتش Checkpoint، گراف چندعامله و توقف برای تأیید انسانی است؛ هیچ‌کدام در این PoC لازم نیست (بخش ۲ معماری: «هیچ انسانی در جریان اجرا نیست») | ردشده          |
| `CrewAI` / `AutoGen`      | مکالمه‌ی آزاد بین عامل‌ها کنترل بودجه‌ی دقیق و مرز ایمنی هر درخواست را سخت می‌کند                                                               | ردشده          |
| `Temporal` / `Celery`     | برای اجرای توزیع‌شده و صف سنگین مناسب است؛ یک Worker و یک اجرای فعال در هر لحظه نیاز به این زیرساخت ندارد                                       | ردشده در PoC   |

## ۳. ابزارهای اجرای تست خودکار API و UI

### ۳-۱. کلاینت HTTP و دروازه‌ی ایمنی (`transport.py`)

**انتخاب:** `httpx`، به‌عنوان تنها راه ارسال درخواست به سامانه‌ی تحت تست.

مرحله‌ی ۸ معماری دقیقاً همین رفتار را از دروازه می‌خواهد: فهرست مجاز میزبان/پورت، `follow_redirects=False`، نادیده‌گرفتن تنظیمات پراکسی محیط، و IP Pinning برای جلوگیری از DNS rebinding (حل‌کردن میزبان به IP، سنجش IP با فهرست مجاز/ممنوع، و اتصال به همان IP با Verification درست TLS/SNI). `httpx` این را با `extensions={"sni_hostname": ...}` و کنترل صریح `follow_redirects`/`trust_env` می‌دهد، و کلاینت Sync/Async یکسان دارد.

| گزینه                                              | ارزیابی                                                                                                                 | وضعیت          |
| -------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- | -------------- |
| **`httpx`**                                        | کنترل دقیق Redirect/Proxy/TLS-SNI لازم برای دروازه؛ Sync و Async یکپارچه؛ همان کتابخانه که فراخوانی LLM هم رویش بنا شده | **انتخاب‌شده** |
| `requests`                                         | بدون پشتیبانی بومی Async/HTTP2؛ توسط قانون `ruff` (`banned-api`) در کل مخزن ممنوع است                                   | ردشده          |
| `aiohttp`                                          | در این PoC هدف‌ها یکی‌یکی اجرا می‌شوند؛ هم‌زمانی واقعی خارج از دامنه است                                                | ردشده          |
| کتابخانه‌های آماده‌ی ضد SSRF (`safehttpx` و مشابه) | به‌طور پیش‌فرض تمام IPهای شبکه‌ی خصوصی را مسدود می‌کنند، در حالی که سامانه‌ی QA ما خودش محلی/داخلی است                  | ردشده          |

### ۳-۲. ابزار OpenAPI (مرحله‌ی ۶)

**انتخاب (پیاده‌شده در `src/entrypoints/api/openapi_fetch.py`، `src/adapters/http/target_probe.py` و `src/modules/scenario_gen/openapi_catalog.py`):** پیمایش و اعتبارسنجی مستقیم در کد خالص پایتون + Pydantic v2 — **بدون `pyyaml` و بدون `openapi-spec-validator`**:

۱. سند OpenAPI JSON پیش از شروع مرحله‌ی ۶ توسط لایه‌ی entrypoint (`openapi_fetch.py`) از طریق `HttpxTargetProbe.get_json(...)` واکشی می‌شود (فقط `GET`، مسیر مطلق ساده، `follow_redirects=False`، `trust_env=False`، سقف ۲ مگابایت، روی میزبان مجاز). خود مرحله‌ی ۶ هیچ درخواست شبکه‌ای نمی‌فرستد. ۲. `openapi_catalog.py` دیکشنری JSON را پیمایش می‌کند و هر `$ref` خارجی (هر چیزی که با `#/` شروع نشود) را صریحاً رد می‌کند و فقط ارجاع‌های داخلی `#/components/...` را با محافظت در برابر چرخه (cycle guard) حل می‌کند. ۳. فهرست مرتب و هش‌شده‌ی عملیات‌ها (`operation_id`، `method`، `path`، `path_params`، `query_params`، `request_body_fields`، `response_fields`، `is_destructive`، `requires_auth`) به مدل `ApiCatalog` تبدیل و در `api_catalog.json` ذخیره می‌شود.

| گزینه                                                   | ارزیابی                                                                                                                                   | وضعیت                      |
| ------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- | -------------------------- |
| **پیمایش داخلی Python + Pydantic v2 با حل `$ref` محلی** | صفر وابستگی اضافه (`pyyaml`/`openapi-spec-validator` حذف شد)؛ کنترل کامل روی مرز امنیتی `$ref` خارجی؛ خروجی دقیقاً متناسب با `ApiCatalog` | **انتخاب‌شده و پیاده‌شده** |
| `openapi-spec-validator` + `pyyaml`                     | در طراحی اولیه پیشنهاد شد، ولی با JSON مستقیم و اعتبارسنجی داخلی سبک‌تر و بدون ریسک Resolver خارجی پیاده شد                               | کنارگذاشته‌شده             |
| `prance` / `openapi3-parser` / `aiopenapi3`             | سنگین‌تر از نیاز مرحله‌ی ۶ یا دارای ریسک حل خودکار `$ref` خارجی                                                                           | ردشده                      |

### ۳-۳. تست رابط کاربری — خارج از دامنه‌ی این نمونه

طبق SOW و `architecture.md`، PoC فقط از مسیر API تست می‌کند. برای فاز بعد `Playwright` (Python) + `pytest-playwright` توصیه می‌شود.

### ۳-۴. تست فازی قرارداد API (Schemathesis) — خارج از دامنه‌ی این نمونه

«تست قالبی بدون مدل زبانی» خارج از دامنه‌ی PoC است؛ منطق تست اصلی مبتنی بر قواعد کسب‌وکار است.

## ۴. ابزارهای جمع‌آوری درخواست‌ها و پاسخ‌ها (شواهد)

### ۴-۱. Recorder درون‌فرآیندی روی `httpx`

**انتخاب:** پیاده‌سازی Recorder داخل همان `transport.py`، نه یک پراکسی شبکه‌ی مستقل.

چون طبق بخش ۸ معماری همه‌ی درخواست‌های عامل از یک کلاینت مرکزی (`transport.py`) عبور می‌کنند، برای ثبت شواهد نیازی به دیدن ترافیک از بیرون نیست. Recorder پیش از ارسال و پس از دریافت پاسخ، فیلدهای لازم برای شواهد قابل‌بازپخش را ثبت می‌کند: `run_id`، `objective_id`، شناسه‌ی گام، روش و مسیر، Headerهای غیرحساس، بدنه‌ی ماسک‌شده، Status Code، مدت زمان، Hash بدنه و وضعیت کوتاه‌شدن.

| گزینه                          | ارزیابی                                                                                       | وضعیت          |
| ------------------------------ | --------------------------------------------------------------------------------------------- | -------------- |
| **Recorder داخلی روی `httpx`** | بدون پراکسی و گواهی TLS جدا؛ اتصال مستقیم به شناسه‌ی هدف/گام؛ ماسک‌سازی پیش از نوشتن روی دیسک | **انتخاب‌شده** |
| `mitmproxy`                    | افزودن پراکسی فقط مدیریت گواهی TLS و پیچیدگی را اضافه می‌کند بدون قابلیت تازه                 | ردشده          |
| `OWASP ZAP` به‌عنوان پراکسی    | بسیار سنگین (JVM)؛ پیچیدگی راه‌اندازی در Pipeline و ناهماهنگی با بازپخش بدون مدل              | ردشده          |
| `VCR.py` / `httpdbg`           | برای تست واحد یا دیباگ محلی مناسب‌اند، نه برای ماسک‌سازی سخت‌گیرانه در شواهد امنیتی           | ردشده          |

### ۴-۲. ماسک‌سازی و ذخیره

شواهد و همه‌ی آرتیفکت‌های مراحل با سانسور خودکار (`src/kernel/redaction.py`) و نوشتن اتمیک (`src/adapters/storage/atomic_write.py` با `tempfile` + `os.replace`) ذخیره می‌شوند تا فایل نیمه‌نوشته هرگز خروجی معتبر شمرده نشود.

### ۴-۳. لاگ‌برداری ساختاریافته و ردیابی

**انتخاب:** کتابخانه‌ی استاندارد `logging` برای لاگ سرویس + فایل `trace.jsonl` (`src/adapters/observability/jsonl_sink.py` و `src/kernel/trace_events.py`) برای رویدادهای `run.*` و `stage.*`.

## ۵. فناوری پیاده‌سازی سرویس و REST API

### ۵-۱. زبان: Python 3.12

**انتخاب:** Python 3.12 (`requires-python = ">=3.12,<3.13"` در `pyproject.toml`). همه‌ی اجزا در یک زبان و با پشتیبانی کامل Type Hints مدرن (PEP 695) پیاده شده‌اند.

### ۵-۲. مدیریت وابستگی: `uv`

**انتخاب:** `uv` به‌همراه `pyproject.toml`، `uv.lock` و build backend از نوع `hatchling>=1.25`.

### ۵-۳. فریم‌ورک REST و کنسول دیباگ: FastAPI + Uvicorn

**انتخاب:** `fastapi>=0.115` روی `uvicorn[standard]>=0.30` با `--workers 1`:

- **سرویس REST اصلی (`src/entrypoints/api/`):** مسیرهای `POST /v1/runs`، `GET /v1/runs/{id}`، `GET /v1/runs/{id}/report`، `POST /v1/runs/{id}/cancel` با اعتبارسنجی `validation.py` و احراز هویت `auth.py`.

- **کنسول دیباگ محلی (`src/entrypoints/debug/`):** رابط سبک محلی (`console.html`) برای اجرای مراحل، مشاهده‌ی پیشرفت زنده (`llm_progress.json`) و مدیریت سامانه‌های آزمایشی محلی (`test_systems.py`).

- **رابط خط فرمان (`src/entrypoints/cli.py`):** اسکریپت `bast` تعریف‌شده در `[project.scripts]`.

### ۵-۴. مدل داده و تنظیمات

**انتخاب:** `Pydantic v2` و `pydantic-settings>=2.7`. تنها ماژول مجاز به خواندن `os.environ` در کل مخزن `src/entrypoints/settings.py` است (کنترل‌شده با آزمون معماری).

### ۵-۵. اجرای پس‌زمینه و وضعیت اجرا — بدون پایگاه داده

**انتخاب:** یک Thread پس‌زمینه با پرچم توقف (`threading.Event`) داخل سرویس FastAPI (`src/entrypoints/api/run_manager.py`) و ثبت وضعیت در `status.json` اتمیک (`status_io.py`) — بدون SQLite، Celery یا صف پیام جدا.

### ۵-۶. ذخیره‌ی آرتیفکت‌های مراحل ۱ تا ۷

**انتخاب (`src/adapters/storage/fs_run_store.py`):** فایل‌های JSON و Markdown در پوشه‌ی `outputs/` هر اجرا با نوشتن اتمیک و سانسور خودکار:

| مرحله                              | آرتیفکت‌های نوشته‌شده در کد                                                                                                      |
| ---------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| مرحله‌ی ۱ (`s01_ingest`)           | `document.md`، `blocks.json` (نسخه‌ی `1.1`)                                                                                      |
| مرحله‌ی ۲ (`s02_extract`)          | `model.raw.json` (و `model.raw.partial.json` در حالت ناقص)، `model.json`، `model_report.md`                                      |
| مرحله‌ی ۳ (`s03_structural_check`) | `analysis_intake.json`، `structural_model.json`، `structural_report.md`                                                          |
| مرحله‌ی ۴ (`s04_semantic_judge`)   | `source_review.json`، `reconciliation.json`، `semantic_model.json` (`1.1`)، `semantic_review.json` (`1.1`)، `semantic_report.md` |
| مرحله‌ی ۵ (`s05_matrix`)           | `matrix.json` (`1.0`)، `analysis_manifest.json` (امضای SHA-256 بسته)                                                             |
| مرحله‌ی ۶ (`s06_system_map`)       | `api_catalog.json`، `system_map.json`                                                                                            |
| مرحله‌ی ۷ (`s07_objectives`)       | `objectives.json`، `objectives_report.md`                                                                                        |

### ۵-۷. تست، کیفیت کد و گیت‌های معماری

**انتخاب (فعال و اجباری در `pyproject.toml`):**

- **تست:** `pytest>=9,<10` با `--disable-socket` (`pytest-socket`)، `pytest-timeout` (۶۰ ثانیه)، `pytest-randomly`، `hypothesis` و `coverage[toml]`. برای شبیه‌سازی HTTP از `httpx.MockTransport` بومی استفاده می‌شود (نیازی به `respx` نیست).

- **لینتر و فرمت:** `ruff>=0.8` با قوانین سخت‌گیرانه (`line-length=100`، `C901<=10`، `PLR0913<=6`، `PLR0917<=4`، Google docstrings، ممنوعیت `requests` و `urllib.request`).

- **تایپ‌چک:** `mypy>=1.13` در حالت `strict = true` با پلاگین `pydantic.mypy`.

- **قرارداد لایه‌ها و ساختار:** `import-linter>=2.1` و `tests/architecture/test_architecture.py` (محدودیت حداکثر ۵۰۰ خط برای هر فایل پایتون، ممنوعیت دسترسی به `os.environ` بیرون از `settings.py`، و الزام docstring برای همه‌ی پکیج‌ها).

### ۵-۸. بسته‌بندی و ۵-۹. اتصال به CI/CD

**انتخاب:** `Docker` / `docker compose` (کاربر غیر Root) + پایپلاین Azure DevOps YAML و CLI مستقل.

## ۶. فهرست واقعی وابستگی‌ها (منطبق با `pyproject.toml`)

```
[project]
name = "bast-agent"
version = "0.1.0"
requires-python = ">=3.12,<3.13"

dependencies = [
  "fastapi>=0.115",
  "uvicorn[standard]>=0.30",
  "pydantic>=2.8,<3",
  "pydantic-settings>=2.7",
  "markdown-it-py>=3.0.0,<4.0.0",
  "beautifulsoup4>=4.12.0,<5.0.0",
  "tinycss2>=1.3.0,<1.6.0",
  "httpx>=0.27,<1",
]

[dependency-groups]
test = [
  "pytest>=9,<10",
  "pytest-socket>=0.7",
  "pytest-timeout>=2.3",
  "pytest-randomly>=3.15",
  "coverage[toml]>=7.6",
  "hypothesis>=6.100",
]
lint = ["ruff>=0.8", "import-linter>=2.1"]
typecheck = ["mypy>=1.13"]
hooks = ["pre-commit>=4.0"]
dev = [
  { include-group = "test" },
  { include-group = "lint" },
  { include-group = "typecheck" },
  { include-group = "hooks" },
]

```

کتابخانه‌های استاندارد `json`، `pathlib`، `hashlib`، `logging`، `unicodedata`، `threading`، `ipaddress`، `socket` و `tempfile` بدون وابستگی خارجی استفاده می‌شوند.

## ۷. گزینه‌هایی که انتخاب نشدند (جمع‌بندی)

| ابزار یا فناوری                                     | حوزه                   | دلیل رد                                                                                            |
| --------------------------------------------------- | ---------------------- | -------------------------------------------------------------------------------------------------- |
| `nh3`                                               | پاک‌سازی HTML          | پیمایش DOM و ثبت موقعیت رخداد (`aria-hidden`، `display:none`) ندارد                                |
| `openai` / `anthropic` SDK (در این نسخه)            | لایه‌ی LLM             | فراخوانی مستقیم Gemini با `httpx` و `responseJsonSchema` سبک‌تر و با استخر کلید داخلی سازگارتر بود |
| `LiteLLM` / `Instructor`                            | لایه‌ی LLM             | لایه‌ی انتزاعی اضافه در برابر پورت `LlmProvider` و `answers.py` داخلی                              |
| `pyyaml` / `openapi-spec-validator` / `prance`      | OpenAPI (مرحله‌ی ۶)    | کاتالوگ‌ساز داخلی Python + Pydantic v2 روی JSON با رد قطعی `$ref` خارجی صفر وابستگی اضافه دارد     |
| `respx`                                             | تست HTTP               | `httpx.MockTransport` بومی بدون وابستگی اضافه تمام تست‌ها را پوشش می‌دهد                           |
| `LangChain` / `LangGraph` / `CrewAI`                | Agent/ارکستراسیون      | لایه‌ی انتزاعی سنگین که PoC به آن نیاز ندارد                                                       |
| `Celery` / `RabbitMQ` / `Temporal` / `SQLite`       | اجرای پس‌زمینه و ذخیره | یک Worker و یک اجرای فعال با `status.json` اتمیک کافی است                                          |
| `Schemathesis` / `Playwright` / `mitmproxy` / `ZAP` | تست فازی، UI و پراکسی  | خارج از دامنه‌ی PoC یا تکراری با کلاینت مرکزی `httpx`                                              |

## ۸. نگاشت ابزارها به ماژول‌های معماری

| ماژول                   | مرحله‌ها     | ابزار واقعی در کد                                                                                                            |
| ----------------------- | ------------ | ---------------------------------------------------------------------------------------------------------------------------- |
| ۱. تحلیل مستندات        | ۱ تا ۵       | `markdown-it-py`، `beautifulsoup4`/`tinycss2`، `unicodedata`، Pydantic v2، `GeminiProvider` + `KeyPool` روی `httpx`          |
| ۲. تولید سناریو         | ۶ و ۷        | `openapi_catalog.py` (Python خالص + Pydantic v2، بدون `openapi-spec-validator`)، `GeminiProvider` روی `httpx`                |
| ۳. اجرای تست            | ۸            | `httpx` (دروازه‌ی ایمنی + Recorder)، مدل الف                                                                                 |
| ۴. تحلیل نتایج          | ۹ و ۱۰       | کد خالص پایتون، Pydantic v2                                                                                                  |
| ۵. سرویس، دیباگ و کیفیت | ۱۱ و زیرساخت | FastAPI/Uvicorn، `pydantic-settings`، `pytest`/`hypothesis`/`pytest-socket`، `ruff`، `mypy`، `import-linter`، Docker Compose |

## ۹. جمع‌بندی وضعیت تک‌استک (مراحل ۱ تا ۷)

تک‌استک پیاده‌شده و قفل‌شده در `pyproject.toml`: **Python 3.12 + uv + markdown-it-py + beautifulsoup4/tinycss2 + Pydantic v2 + FastAPI/Uvicorn (`--workers 1`) + httpx (برای Gemini REST API با `responseJsonSchema`/KeyPool و واکشی امن OpenAPI) + کاتالوگ‌ساز داخلی OpenAPI (بدون `pyyaml`/`openapi-spec-validator`) + pytest/hypothesis/pytest-socket + ruff + mypy (strict) + import-linter.**
