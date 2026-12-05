# نمای کلی معماری

رفتار کامل مرحله‌ها در `architecture.md` است؛ این سند ساختار کد فعلی را نشان می‌دهد. اگر دو سند تناقض داشتند، `decisions.md` تصمیم آخر است.

namespace پایتون پروژه همان بسته‌ی `src` است؛ کد لایه‌ها مستقیماً زیر `src/` قرار دارد و importها با پیشوند `src.` نوشته می‌شوند.

## لایه‌ها

پیکان یعنی «مجاز است import کند». برعکس آن ممنوع است و import-linter جلوی آن را می‌گیرد.

```mermaid
flowchart TD
    E[entrypoints: CLI، API، Settings] --> A[adapters: فایل، ساعت، تصادفی]
    A --> M[modules: مرحله‌ها و runner]
    M --> P[ports: رابط‌ها]
    P --> D[domain: مدل‌های داده]
    D --> K[kernel: ابزار پایه]
    E -.->|سیم‌کشی در bootstrap| M
```

## بسته‌ها

| بسته | مسئولیت | می‌تواند import کند |
|---|---|---|
| بسته‌ی `kernel` | شناسه، هش، خطاها، پاک‌سازی رمز، مدل رویداد | فقط stdlib و pydantic |
| بسته‌ی `domain` | مدل‌های داده: بلوک، درخواست، وضعیت اجرا، ارجاع artifact؛ سیاست یونیکد | `kernel` و pydantic |
| بسته‌ی `ports` | رابط‌های `Protocol`: `RunStore`، `TraceSink`، `DocumentParser`، `Clock`، `IdSource` | `domain` و `kernel` |
| بسته‌ی `modules` | مرحله‌ها، `PipelineRunner`، `Tracer`، registry | `ports`، `domain`، `kernel` |
| بسته‌ی `adapters` | پیاده‌سازی واقعی: نوشتن اتمیک، `FsRunStore`، `JsonlSink`، پارسر Markdown (`adapters/markdown`)، ساعت و تصادف سیستم | `ports`، `domain`، `kernel` و کتابخانه‌های پارس |
| بسته‌ی `entrypoints` | دستور `bast`، API، `Settings`، `bootstrap` | همه‌ی لایه‌ها |

## مرحله‌ها

مرحله‌ها در `modules/registry.py` ثبت‌اند. مرحله‌ی پیاده‌نشده در اجرا با رویداد `stage.skipped` و دلیلش گزارش می‌شود، نه بی‌صدا.

| مرحله | کار | وضعیت |
|---|---|---|
| مرحله‌ی 1 `s01_ingest` | خواندن سند و شماره‌زدن بندها | پیاده؛ شرح در [ingest.md](../ingest.md) |
| مرحله‌ی 2 `s02_extract` | استخراج مدل کسب‌وکار با مدل زبانی الف | پیاده؛ `s02_extract` در رجیستری پیاده‌شده است |
| مرحله‌ی 3 `s03_structural_check` | ساخت دفتر رخدادها، اعتبارسنجی ساختاری و تطبیق پوشش بندها | پیاده؛ خروجی در `analysis_intake.json`، `structural_model.json` و `structural_report.md` |
| مرحله‌ی 4 `s04_semantic_judge` | خواندن مستقل سند، تطبیق نامزدها، داوری کلان و اصلاح محدود | پیاده؛ خروجی‌های `semantic_model.json` و `semantic_review.json` |
| مرحله‌ی 5 `s05_matrix` | تبدیل محافظه‌کارانه‌ی قواعد به ماتریس و بسته‌ی مصرف مرحله‌ی 6 | پیاده؛ خروجی `matrix.json` و نشانگر `analysis_manifest.json` |
| مرحله‌ی 6 `s06_system_map` | ساخت کاتالوگ OpenAPI و نگاشت نقش، منبع و عملیات کسب‌وکار | پیاده؛ نگاشت‌های ناقص در خروجی حفظ می‌شوند |
| مرحله‌ی 7 `s07_objectives` | ساخت هدف‌های آزمون از مدل، ماتریس و نقشه‌ی سامانه | پیاده؛ سناریوهای نامعتبر یا غیرقابل‌اجرا کنار گذاشته می‌شوند |
| مرحله‌ی 8 `s08_agent_loop` | حلقه‌ی آزمونگر؛ در پیاده‌سازی فعلی فقط GETهای بدون پارامتر را می‌فرستد | پیاده؛ محدود به probe خواندنی فعلی |
| مرحله‌ی 9 | داوری بر پایه‌ی شواهد | ثبت‌شده، پیاده‌نشده |
| مرحله‌ی 10 `s10_report` | خلاصه‌ی اجرا؛ تا پیاده‌شدن داور verdict برابر `not_assessed` است | پیاده؛ گزارش کامل امنیتی نیست |

## جریان یک اجرا

دستور `bast run-demo` (یا متد `PipelineRunner.run`) این کارها را به ترتیب انجام می‌دهد:

1. رویداد `run.started` را در `trace.jsonl` می‌نویسد.
2. فایل‌های ورودی `manifest.json`، `request.json` و `document.md` را می‌نویسد.
3. هر مرحله را اجرا می‌کند؛ مرحله‌ی پیاده‌شده رویداد `stage.started` و سپس `stage.completed` یا `stage.failed` می‌گیرد و مرحله‌ی پیاده‌نشده با دلیل `stage.skipped` ثبت می‌شود.
4. فایل `status.json` را پس از هر مرحله به‌روز می‌کند و در پایان `run.completed` یا `run.failed` می‌نویسد.

فهرست فایل‌ها در `reference/run-folder.md` و رویدادها در `tracing.md` است.
