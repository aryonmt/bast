# آزمون‌ها

قاعده‌ی کلی: اول آزمونِ شکست‌خورده، بعد کد. آزمون بی‌شبکه، بی‌ساعت واقعی و سریع است.

## لایه‌ها و نشانگرها

هر آزمون دقیقاً یک نشانگر لایه دارد (`--strict-markers` روشن است):

| نشانگر | معنی | پوشه |
|---|---|---|
| نشانگر `unit` | تابع یا کلاس تنها، بدون I/O | `tests/unit` |
| نشانگر `integration` | چند بخش با فایل محلی و دوبل‌های درون‌حافظه | `tests/integration` |
| نشانگر `e2e` | کل اجرای `bast run-demo` با ساعت و شناسه‌ی ثابت، و مقایسه با فایل golden | `tests/e2e` |
| نشانگر `architecture` | import-linter و محدودیت‌های ساختاری | `tests/architecture` |

## اجرا

```bash
uv run pytest -q                        # همه‌ی آزمون‌ها (مثل CI)
uv run coverage run -m pytest           # همراه پوشش
uv run coverage combine && uv run coverage report
```

آزمون‌ها به‌صورت تصادفی مرتب می‌شوند (`pytest-randomly`)؛ هر آزمون باید مستقل باشد. `--disable-socket` شبکه را می‌بندد و هشدارها به خطا تبدیل می‌شوند (`filterwarnings = error`).

## کف پوشش

پوشش شاخه‌ای باید حداقل **85٪** باشد (`fail_under = 85`). این عدد را پایین نبرید.

## دوبل‌ها

- دوبل‌های `FakeClock` و `FakeIdSource` در `tests/fakes/time_and_ids.py` زمان و شناسه‌ی قطعی می‌دهند.
- دوبل `InMemoryRunStore` در `tests/fakes/run_store.py` جای `FsRunStore` را در آزمون‌ها می‌گیرد؛ قرارداد `RunStore` هر دو را با هم می‌سنجد.
- دوبل‌های `InMemoryTraceSink` و `FailingSink` در `tests/fakes/trace_sink.py` رویدادها را ضبط یا خطا می‌دهند.
- تابع `stage_one` در `tests/fakes/ingest.py` مرحله‌ی ۱ را با پارسر واقعی روی متن اجرا می‌کند و `blocks.json` را برمی‌گرداند؛ نمونه‌های سند در `tests/fixtures/md-samples/` هستند.
- هر آزمون در یک پوشه‌ی موقت شروع می‌شود و بدون متغیر `BAST_*` (`tests/conftest.py`).
