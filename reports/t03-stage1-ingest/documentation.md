# مستند فنی T03 و مرحله‌ی ۱: فایل‌ها، فیلدهای خروجی و نحوه‌ی اجرا

این سند شرح فنی کاری است که برای تسک T03 و مرحله‌ی ۱ (`s01_ingest`) انجام شد. برای خواندن گزارش کامل و نتیجه‌ها به [report.md](report.md) و برای معیارها به [acceptance-criteria.md](acceptance-criteria.md) مراجعه کنید.

## ۱. کار انجام‌شده، به‌طور خلاصه

مرحله‌ی ۱ یک سند Markdown فارسی را می‌گیرد و آن را به فهرستی از **بندهای شماره‌دار** تبدیل می‌کند. هر بند یک عنوان، یک پاراگراف، یک آیتم فهرست، یک ردیف جدول، یک بلوک کد یا یک نقل‌قول است. برای هر بند، متن پاک‌سازی‌شده، زمینه‌ی ساختاری، بازه‌ی بایتی در فایل اصلی و رویدادهای پاک‌سازی ذخیره می‌شود. خروجی در فایل `blocks.json` پوشه‌ی اجرا می‌نشیند.

کارهای انجام‌شده:

- انتقال پارسر Markdown از کد آزمایشی به ریپو و قرار دادن آن پشت پورت `DocumentParser`، تا لایه‌ی `modules` به کتابخانه‌ی پارس وابسته نباشد.
- پیاده‌سازی شماره‌گذاری بندها، زمینه‌ی ساختاری (مسیر عنوان، زنجیره‌ی فهرست، سرستون و سلول جدول) و بازه‌ی بایتی.
- پاک‌سازی HTML خام: حذف کامنت، عناصر خطرناک، عناصر پنهان و نویسه‌های کنترل جهت، با ثبت هر حذف.
- سیاست یونیکد نسخه‌ی ۱.۱ برای نیم‌فاصله، علامت‌های جهت و نویسه‌های نامرئی.
- رفع چهار ایراد که در بازبینی اول پیدا شد: جدول داخل آیتم فهرست، کد داخل آیتم و نقل‌قول، بندهای خالی و جداکننده‌ی خط U+2028. بازبینی امنیتی دو یافته‌ی دیگر را نشان داد: کد داخل آیتم فهرست باید بند جدا باشد و جهت‌نماهای باز کد باید بسته شوند، و بندهای بی‌متن هم نباید ساخته شوند.
- نوشتن آزمون‌های پذیرش و رگرسیون، و اجرای چهار سند نمونه با دستور `bast run-demo`.

## ۲. فایل‌های کد و نقش هرکدام

### ۲-۱. مدل داده و سیاست

| فایل | خط | نقش |
|---|---:|---|
| فایل `src/bast_agent/domain/blocks.py` | ۱۵۶ | مدل‌های خروجی: `DocumentBlocks`، `Block`، `SanitizationEvent`، `UnicodeFinding`، `HeadingRef`، `ListContext`، `TableContext`، `TableCell` و نوع‌های لیترال مثل `BlockType` |
| فایل `src/bast_agent/domain/unicode_policy.py` | ۱۹۲ | سیاست یونیکد نسخه‌ی ۱.۱: جدول نویسه‌ها، `classify_codepoint`، `normalize_unicode` و `close_open_bidi` |

### ۲-۲. هسته‌ی مشترک و پورت

| فایل | خط | نقش |
|---|---:|---|
| فایل `src/bast_agent/kernel/errors.py` | ۸۶ | کدهای خطای مرحله‌ی ۱: `DOCUMENT_INVALID_ENCODING`، `DOCUMENT_TOO_LARGE`، `DOCUMENT_EMPTY`، `DOCUMENT_TOO_DEEPLY_NESTED` |
| فایل `src/bast_agent/kernel/redaction.py` | ۸۴ | پاک‌ساز رمز؛ کلیدها و مقدارهای مشکوک را پیش از نوشتن حذف می‌کند |
| فایل `src/bast_agent/kernel/hashing.py` | ۴۱ | هش SHA-256 بایت‌های خام سند با پیشوند `sha256:` |
| فایل `src/bast_agent/ports/document_parser.py` | ۳۲ | پروتکل `DocumentParser` با متد `parse`؛ قرارداد بین مرحله و پارسر |

### ۲-۳. پارسر Markdown (آداپتور)

| فایل | خط | نقش |
|---|---:|---|
| فایل `src/bast_agent/adapters/markdown/parser.py` | ۲۷ | کلاس `MarkdownDocumentParser`؛ پیاده‌سازی پورت `DocumentParser` با تابع `read_document` |
| فایل `src/bast_agent/adapters/markdown/document.py` | ۱۱۳ | نقطه‌ی ورود پارس: `make_parser` (تنظیم markdown-it)، `PARSER` سراسری، `read_document` (بررسی عمق تودرتویی، ساخت وضعیت، پیمایش، ثبت لینک‌های مرجع، خطای سند خالی، پیوند بند قبلی و بعدی) |
| فایل `src/bast_agent/adapters/markdown/walker.py` | ۲۹۳ | پیمایش درخت به ترتیب سند: `walk_siblings` بر اساس نوع گره، `emit_code_block` برای بلوک کد، `walk_list` برای آیتم‌های فهرست با جدول و کد داخلشان |
| فایل `src/bast_agent/adapters/markdown/builder.py` | ۲۴۲ | وضعیت پیمایش (`State`: شمارنده‌ها، پشته‌ی عنوان، بندها، رویدادهای سطح سند)، `find_top_level_heading_depth`، `finish_block` (ساخت یک بند)، `emit_table_row` و `emit_table` |
| فایل `src/bast_agent/adapters/markdown/normalize.py` | ۷۵ | `normalize_parts` (اعمال سیاست یونیکد روی هر بخش متن و پیوستن بخش‌های مرئی) و `settle_blank` (بندهای بی‌متن را به سطح سند می‌برد) |
| فایل `src/bast_agent/adapters/markdown/flatten.py` | ۹۱ | کلاس `Part` (بخشی از متن یک بند همراه خط و پرچم کد) و `flatten_blockquote` (تبدیل نقل‌قول به بخش‌ها) |
| فایل `src/bast_agent/adapters/markdown/inline.py` | ۲۲۹ | `render_inline` (رندر عناصر درون‌خطی و پاک‌سازی HTML درون‌خطی)، `inline_tokens_of` |
| فایل `src/bast_agent/adapters/markdown/html_sanitize.py` | ۲۲۳ | `sanitize_html_block` (پاک‌سازی HTML خام با BeautifulSoup و tinycss2)، `classify_inline_html` |
| فایل `src/bast_agent/adapters/markdown/html_tags.py` | ۲۰۳ | جدول برچسب‌های خطرناک، برچسب‌های هرگز رندرنشده، برچسب‌های بی‌خطر و قوانین پنهان‌سازی؛ کلاس `RawSanEvent` |
| فایل `src/bast_agent/adapters/markdown/line_index.py` | ۱۰۶ | `LineIndex` (نگاشت شماره‌ی خط به بایت)، `make_event` (ساخت رویداد با موقعیت) و `map_of` (بازه‌ی خط یک گره) |

### ۲-۴. مرحله و زیرساخت اجرا

| فایل | خط | نقش |
|---|---:|---|
| فایل `src/bast_agent/modules/doc_analysis/s01_ingest.py` | ۱۳۴ | `IngestStage`: کنترل کدگذاری و اندازه، حذف BOM، فراخوانی پارسر، ساخت `DocumentBlocks`، پاک‌سازی رمز و نوشتن `blocks.json` و خلاصه‌ی مرحله |
| فایل `src/bast_agent/modules/registry.py` | ۵۸ | `ALL_STAGES`: فهرست ده مرحله با شماره، نام، ماژول، تسک‌ها و وضعیت پیاده‌سازی |
| فایل `src/bast_agent/modules/default_stages.py` | ۳۴ | سیم‌کشی پیاده‌سازی‌های مرحله‌های پیاده‌شده (فعلاً مرحله‌ی ۱ و ۲) |
| فایل `src/bast_agent/modules/pipeline.py` | ۲۶۰ | `PipelineRunner`: اجرای مرحله‌ها به ترتیب، نوشتن ورودی‌های اجرا، به‌روزرسانی `status.json` و رویدادهای ردیابی |
| فایل `src/bast_agent/modules/tracer.py` | — | `Tracer`: ساخت رویداد از نام‌های `EventName` و نوشتن در `trace.jsonl` |
| فایل `src/bast_agent/entrypoints/cli.py` | — | دستور `bast run-demo [--document FILE]` |
| فایل `src/bast_agent/entrypoints/settings.py` | — | تنظیم‌ها؛ حد سند `BAST_MAX_DOCUMENT_BYTES` و حد بند `BAST_MAX_BLOCK_BYTES` |
| فایل `src/bast_agent/entrypoints/bootstrap.py` | — | سیم‌کشی ذخیره‌ساز، ساعت، پارسر و مرحله‌ها |

### ۲-۵. آزمون‌ها و نمونه‌ها

| فایل | تعداد آزمون | محتوا |
|---|---:|---|
| فایل `tests/integration/test_stage_one_markdown.py` | ۶۳ | رفتار ساختاری، پاک‌سازی HTML، یونیکد، سقف‌ها و آزمون‌های رگرسیون بازبینی |
| فایل `tests/integration/test_stage_one_samples.py` | ۸ | چهار سند نمونه: هیچ عنوان یا آیتم و سطر جدولی گم نمی‌شود، محتوای پنهان به متن نمی‌رسد |
| فایل `tests/unit/modules/test_s01_ingest.py` | ۸ | رفتار مرحله: ذخیره‌ی هش و اندازه، شمارش خلاصه، رمزپاک‌سازی، سند خالی، سند بزرگ، کدگذاری نامعتبر، BOM |
| فایل `tests/fakes/ingest.py` | — | تابع `stage_one` که مرحله‌ی ۱ را با پارسر واقعی روی متن اجرا و `blocks.json` را برمی‌گرداند |
| فایل `tests/architecture/test_architecture.py` | ۷ | قراردادهای لایه‌ها، محدودیت اندازه‌ی فایل (۳۰۰ خط) و وجود docstring |
| فایل `tests/fixtures/md-samples/` | ۴ سند | نمونه‌های واقعی: سفارش‌ها، املاک، وام بانکی و انبار |

## ۳. ترتیب کار یک بند در مرحله‌ی ۱

۱. **خواندن:** متن سند به UTF-8 کدگذاری می‌شود. اگر بیش از `max_document_bytes` باشد، خطای `DOCUMENT_TOO_LARGE` می‌آید.
۲. **BOM:** اگر ابتدای متن BOM باشد حذف می‌شود و `leading_bom_removed` درست می‌شود. بازه‌های بایتی بعد از این حذف هم به فایل خام اشاره می‌کنند.
۳. **پارس:** markdown-it با حالت CommonMark، جدول GFM، خط‌خوردگی و HTML خام درخت نحوی می‌سازد. اگر عمق تودرتویی به حد ۹۰ برسد، خطای `DOCUMENT_TOO_DEEPLY_NESTED` می‌آید تا محتوایی بی‌صدا گم نشود.
۴. **پیمایش:** گره‌ها به ترتیب سند پیمایش می‌شوند. عنوان سطح اول شماره‌ی بخش را بالا می‌برد. فهرست‌ها، جدول‌ها و کدها و نقل‌قول‌ها هرکدام قاعده‌ی خودشان را دارند.
۵. **پاک‌سازی HTML:** HTML خام با bs4 پاک می‌شود: کامنت، عناصر خطرناک، عناصر پنهان (با `hidden`، `aria-hidden`، یا استایل `display:none` و مشابه) و ویژگی‌های متنی. هر حذف یک رویداد با شماره‌ی خط می‌گیرد.
۶. **یونیکد:** روی هر بخش متن سیاست یونیکد اعمال می‌شود. نیم‌فاصله و ZWJ دست‌نخورده می‌مانند. نویسه‌های کنترل جهت حذف و ثبت می‌شوند. کد هرگز چیزی را از دست نمی‌دهد؛ فقط ثبت می‌شود.
۷. **بندسازی:** اگر متن مرئی بماند، بند با شناسه‌ی `B-<بخش>-<بند>` ساخته می‌شود. اگر متن مرئی نماند ولی هشدار یونیکد داشته باشد، بند ساخته نمی‌شود و هشدارها به‌صورت رویداد `removed_invisible` در سطح سند ثبت می‌شوند.
۸. **زمینه:** مسیر عنوان، زنجیره‌ی فهرست، سرستون و سلول‌های جدول، و شناسه‌ی پاراگراف مقدمه به بند اضافه می‌شود.
۹. **سقف بند:** بندی که از `max_block_bytes` بزرگ‌تر است بریده نمی‌شود؛ فقط `oversized` آن درست می‌شود.
۱۰. **رمزپاک‌سازی و نوشتن:** همه‌ی رشته‌ها و کلیدهای `blocks.json` پیش از ذخیره با پاک‌ساز رمز می‌گذرند و فایل به‌صورت اتمیک نوشته می‌شود.

## ۴. خروجی: فایل `blocks.json`

### ۴-۱. ریشه‌ی فایل (`DocumentBlocks`)

| فیلد | نوع | معنی |
|---|---|---|
| فیلد `schema_version` | رشته | نسخه‌ی قرارداد؛ فعلاً `1.1` |
| فیلد `run_id` | رشته | شناسه‌ی اجرا |
| فیلد `document_hash` | رشته | `sha256:` و هش بایت‌های خام سند |
| فیلد `document_bytes` | عدد | اندازه‌ی سند خام به بایت |
| فیلد `leading_bom_removed` | بولی | اگر BOM حذف شده باشد `true` است |
| فیلد `unicode_policy_version` | رشته | نسخه‌ی سیاست یونیکد؛ فعلاً `1.1` |
| فیلد `blocks` | فهرست | بندها به ترتیب سند |
| فیلد `document_sanitization_events` | فهرست | رویدادهایی که به بند خاصی تعلق ندارند، مثل کامنتی که خارج از هر بند است یا بندی که بی‌متن ماند |

### ۴-۲. هر بند (`Block`)

| فیلد | نوع | معنی |
|---|---|---|
| فیلد `id` | رشته | شناسه‌ی یکتا در همان اجرا، مثل `B-03-02` |
| فیلد `type` | رشته | یکی از `heading`، `paragraph`، `list_item`، `table_row`، `code_block`، `blockquote` |
| فیلد `structural` | بولی | برای عنوان و ردیف سرستون جدول `true` است؛ مرحله‌ی پوشش بابت آن‌ها کارت نمی‌خواهد |
| فیلد `text` | رشته | متن پاک‌شده؛ همان متنی که به مدل می‌رسد |
| فیلد `section_no` | رشته | شماره‌ی بخش سطح اول، دو رقمی، مثل `03` |
| فیلد `block_no` | رشته | شماره‌ی بند در بخش، دو رقمی |
| فیلد `heading_path` | فهرست | عنوان‌های بالادست: هر مورد `level`، `text` و `block_id` دارد |
| فیلد `line_start` و `line_end` | عدد | شماره‌ی خط یک‌مبنای اول و آخر بند در سند اصلی |
| فیلد `source_start_byte` و `source_end_byte` | عدد | بازه‌ی بایتی صفرمبنا در فایل خام؛ شروع شامل و پایان غیرشامل |
| فیلد `list_context` | شیء یا `null` | برای آیتم فهرست: `ancestor_block_ids`، `ancestor_texts`، `marker_kind` (`bullet` یا `ordered`)، `marker_start`، `level` و `intro_block_id` |
| فیلد `table_context` | شیء یا `null` | برای ردیف جدول: `table_id`، `header_texts`، `cells`، `cell_by_header` و `intro_block_id` |
| فیلد `code_language` | رشته یا `null` | زبان اعلام‌شده‌ی بلوک کد، مثل `sql` |
| فیلد `previous_block_id` و `next_block_id` | رشته یا `null` | شناسه‌ی بند قبلی و بعدی در سند |
| فیلد `sanitization_events` | فهرست | رویدادهای پاک‌سازی این بند |
| فیلد `unicode_warnings` | فهرست | هشدارهای یونیکد این بند |
| فیلد `oversized` | بولی | اگر بند از `max_block_bytes` بزرگ‌تر باشد `true` است |

### ۴-۳. اجزای زمینه

| مدل | فیلدها |
|---|---|
| مدل `HeadingRef` | `level`، `text`، `block_id` |
| مدل `ListContext` | `ancestor_block_ids`، `ancestor_texts`، `marker_kind`، `marker_start`، `level`، `intro_block_id` |
| مدل `TableContext` | `table_id`، `header_texts`، `cells` (فهرست `TableCell`)، `cell_by_header`، `intro_block_id` |
| مدل `TableCell` | `column` (شماره‌ی ستون از صفر)، `header` (نام ستون)، `text` |

در `cell_by_header` وقتی سرستون تکراری باشد، فقط اولین سلول هر نام نگه داشته می‌شود. فهرست کامل `cells` همه‌ی سلول‌ها را دارد.

### ۴-۴. رویداد پاک‌سازی (`SanitizationEvent`)

| فیلد | معنی |
|---|---|
| فیلد `kind` | یکی از `removed_comment`، `removed_dangerous_tag`، `removed_hidden_element`، `removed_markup`، `unwrapped_tag`، `dropped_attribute_text`، `removed_invisible` |
| فیلد `tag` | برچسب مرتبط، یا `null` |
| فیلد `line` | شماره‌ی خط |
| فیلد `source_start_byte` و `source_end_byte` | بازه‌ی بایتی کل خط |
| فیلد `detail` | توضیح کوتاه انسانی |

### ۴-۵. هشدار یونیکد (`UnicodeFinding`)

| فیلد | معنی |
|---|---|
| فیلد `kind` | `bidi_control`، `direction_mark`، `stray_invisible`، `control`، `other_format` یا `separator` |
| فیلد `action` | `removed` یا `kept`؛ هشدار هرگز حذفی را ادعا نمی‌کند که انجام نشده |
| فیلد `codepoint` | برچسب کد، مثل `U+202E` |
| فیلد `in_code` | اگر در بلوک کد بوده باشد `true` است |
| فیلد `line` و `source_byte` | خط و بایت شروع خط در فایل خام |

### ۴-۶. نمونه‌ی واقعی

بخشی از یک آیتم فهرست از اجرای نمونه‌ی ۳ (وام بانکی):

```json
{
  "id": "B-01-74",
  "type": "list_item",
  "structural": false,
  "text": "کنترل الزامی ردیف 1: بررسی تطبیق شناسه حساب واریز با نام متقاضی اصلی ...",
  "section_no": "01",
  "block_no": "74",
  "line_start": 117,
  "line_end": 117,
  "source_start_byte": 17453,
  "source_end_byte": 17678,
  "list_context": {"marker_kind": "bullet", "level": 1, "intro_block_id": "B-01-73"},
  "sanitization_events": [],
  "unicode_warnings": [],
  "oversized": false
}
```

## ۵. ردیابی اجرا: فایل `trace.jsonl`

هر خط یک رویداد JSON است با فیلدهای `ts` (زمان UTC)، `run_id`، `event`، `stage` و `data`. رویدادهای مرحله‌ی ۱ این‌ها هستند:

| رویداد | وقتی | `data` |
|---|---|---|
| رویداد `run.started` | شروع اجرا | خالی |
| رویداد `stage.started` | شروع `s01_ingest` | خالی |
| رویداد `stage.completed` | پایان موفق | `artifacts` و `summary` شامل `block_count`، `section_count`، `sanitization_events`، `unicode_warnings`، `oversized_blocks` |
| رویداد `stage.failed` | خطا | `error_class`، `error_code`، `error_message` |
| رویداد `stage.skipped` | مرحله‌ی پیاده‌نشده | `reason` |
| رویداد `run.completed` | پایان اجرا | `state` |

## ۶. نحوه‌ی اجرا

### اجرای مرحله روی یک فایل

```powershell
uv run bast run-demo --document tests\fixtures\md-samples\sample_01_orders_procurement.md
```

خروجی دستور شناسه‌ی اجرا، وضعیت و مسیر پوشه را چاپ می‌کند. پوشه‌ی اجرا زیر `runs\` می‌نشیند و در git نیست.

اجرای کامل شامل مرحله‌ی ۲ است و به کلید مدل زبانی نیاز دارد که در `.env` تنظیم می‌شود. الگوی بی‌رمز آن `.env.example` است.

### اجرای آزمون‌ها و گیت

```powershell
uv run pytest tests\integration\test_stage_one_markdown.py tests\integration\test_stage_one_samples.py tests\unit\modules\test_s01_ingest.py -q
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run lint-imports
uv run pytest -q
```

### خواندن خروجی

```powershell
uv run python -c "import json,sys; d=json.load(open(sys.argv[1], encoding='utf-8')); print(len(d['blocks']), 'بند')" runs\<run_id>\blocks.json
```

## ۷. محدودیت‌های شناخته‌شده

این موارد در `docs\ingest.md` هم ثبت شده‌اند:

- قواعد داخل عنصر `<style>` اعمال نمی‌شوند؛ خود عنصر با محتوایش حذف می‌شود.
- مقدار `var()` در استایل درون‌خطی ارزیابی نمی‌شود.
- یک خط خالی داخل `<div style="display:none">` سند را به چند بند می‌شکند.
- رویدادها در سطح خط ثبت می‌شوند، نه ستون.
- سلول اضافه‌ی جدول که بیشتر از سرستون است رندر نمی‌شود و رویدادی هم ثبت نمی‌شود.
- توابع `walk_siblings`، `render_inline` و `sanitize_html_block` از حد پیچیدگی ruff بیشترند و در `pyproject.toml` استثنا دارند. تقسیم آن‌ها بدهی ثبت‌شده است.
