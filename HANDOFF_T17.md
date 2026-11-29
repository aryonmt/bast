# یادداشت انتقال: T17 و کارهای نیمه‌تمام

این برنچ یک نسخه‌ی موقت برای ادامه‌ی کار روی سیستم دیگر است. **گیت این نسخه قرمز است** و هنوز
commit پایدار حساب نمی‌شود. هیچ تستی بعد از آخرین تغییرات اجرا نشده است.

## وضعیت کد

- **مرحله‌ی ۸ (`s08_agent_loop`):** فقط GET به مسیرهای بدون پارامتر OpenAPI، با سقف درخواست،
  و نتیجه در `probes.json`. بدون هدف، با `skipped: no_target` ثبت می‌شود.
- **مرحله‌ی ۱۰ (`s10_report`):** `summary.json` با شمارش پاسخ‌ها. حکم همیشه `not_assessed` است،
  چون مرحله‌ی ۹ (داوری) هنوز پیاده نشده.
- **آداپتور HTTP (`adapters/http/target_probe.py`):** فقط GET، مسیر ساده، بدون ریدایرکت،
  سقف حجم برای `get_json`، و متد `close()`.
- **آداپتور gateway (`adapters/llm/openai_compatible.py`):** پروتکل chat-completions با
  `Authorization: Bearer`. تست‌های آفلاین آن سبز بودند (۱۲ تست). در `bootstrap.py` اگر
  `BAST_GATEWAY_BASE_URL` و `BAST_GATEWAY_API_KEY` ست باشند، Model A از آن استفاده می‌کند؛ وگرنه Gemini.
- **API:**
  - `run_manager.py`: اجرا قبل از دریافت OpenAPI به `RUNNING` می‌رود؛ خواندن و نوشتن
    `status.json` در `status_io.py` با تلاش مجدد برای خطای موقت ویندوز.
  - `openapi_fetch.py`: دریافت OpenAPI با سقف زمانی و لغو؛ پروب بسته می‌شود.
  - `run_metadata.py`: فایل‌های metadata اجرا (از `run_manager.py` جدا شد تا از سقف ۳۰۰ خط بگذرد).
- **کنسول دیباگ (`entrypoints/debug/`):** نمای فقط-خواندنی اجراها و تایم‌لاین ۱ تا ۱۰،
  به‌علاوه‌ی اجرای یک مرحله از روی `POST /api/runs` (فقط برای پوشه‌ی محلی).

## گیت: وضعیت دقیق

- ruff check، ruff format، mypy و import-linter در آخرین اجرا سبز بودند.
- pytest در اجرای کامل: **۷ تست شکست خورد**، از جمله:
  - `test_api_runs.py::test_post_run_lifecycle_artifacts_and_report_not_ready`
  - `test_api_runs.py::test_cancel_during_slow_openapi_fetch_stops_promptly_without_leaking_thread`
  - بقیه‌ی ۵ مورد هنوز نام‌برداری نشده‌اند.
- علت دقیق شکست‌ها **ثبت نشده** است. احتمال اصلی: تغییرات ساختاری `status_io.py`،
  `openapi_fetch.py` و `run_metadata.py` که بعد از آخرین اجرای موفق اضافه شدند.

**اولین کار روی سیستم جدید:** `pytest tests/integration/test_api_runs.py -q` را اجرا کنید،
خطای هر تست را بگیرید، و علت را برطرف کنید. بعد گیت کامل را اجرا کنید.

## ناپایداری تست API

- قبل از این تغییرات، `test_api_runs` حدود ۱ بار در ۱۰ تا ۲۵ اجرا شکست می‌خورد. علت دقیق
  هنوز با traceback کامل تأیید نشده.
- فرضیه‌ها: خواندن `status.json` هنگام جایگزینی اتمیک (`PermissionError` در ویندوز)،
  و رشته‌ی باقی‌مانده‌ی `_fetch_openapi` که بعد از پایان اجرا کار می‌کند.
- برای ریشه‌یابی: تست را در حلقه اجرا کنید تا اولین شکست، و خطای کامل آن را ذخیره کنید.

## پیکربندی (`.env` روی سیستم جدید)

- `BAST_SERVICE_TOKEN`: باید مقدار داشته باشد؛ بدون آن API بالا نمی‌آید.
- `BAST_GATEWAY_BASE_URL=https://arionhub.pro/v1` و `BAST_GATEWAY_API_KEY=...`
- `BAST_MODEL_A=gpt-5.6-luna` و `BAST_MODEL_B=claude-haiku-5-5`
  (مدل B هنوز در کد استفاده نمی‌شود.)
- `.env` در git نیست و نباید commit شود. نمونه‌ی آن `.env.example` است.

## کارهای مانده (به ترتیب)

1. رفع ۷ تست شکست‌خورده و اجرای گیت کامل تا سبز شود.
2. ریشه‌یابی ناپایداری `test_api_runs` با traceback.
3. اجرای واقعی روی `test-systems/01-bank-loans`:
   - سامانه را روی `127.0.0.1:8081` بالا ببرید (`python -m uvicorn app.main:app --port 8081`)
   - `BAST_TARGET_ALLOWLIST=127.0.0.1:8081` را در `.env` بگذارید (`http://` لازم است)
   - `uvicorn bast_agent.entrypoints.api.app:create_app --factory` را روی یک پورت دیگر اجرا کنید
   - یک اجرای API بگیرید و `probes.json` و `summary.json` را بررسی کنید
4. بررسی این‌که `probes.json` و `summary.json` با سامانه‌ی واقعی درست نوشته شده‌اند.
5. ساخت فرم UI برای ورودی‌های API (آدرس هدف، حساب‌ها، سند، نسخه) و ارسال به `POST /v1/runs`.
   فعلاً کنسول فقط با سند Markdown و runner محلی کار می‌کند.
6. مرحله‌ی ۹ (داوری) و مراحل ۵ تا ۷ هنوز پیاده نشده‌اند؛ تا آن زمان حکم نهایی تست نداریم.

## چیزهایی که commit نشده‌اند (عمداً)

- `test-systems/`: یک repo git جدا است و remote ندارد. کارهای آن (`02-procurement/` و تغییر `README.md`)
  باید جداگانه پشتیبان گرفته شود.
- `_console_runs/`، `_demo_runs/`، `_real_runs/`، `_t05_runs/`: خروجی اجراهای محلی.
- `gemini_handoff/`: دامپ فایل‌ها برای Gemini.
- `.env`: هرگز.

## نکات محیطی

- `uv` روی سیستم جدید باید نصب باشد؛ در این سیستم با `python -m pip install --user uv` نصب شد.
- `.venv` از این سیستم قابل انتقال نیست؛ با `uv sync` از نو بسازید.
- `pytest` را با `-m "unit or integration or e2e or architecture"` اجرا کنید؛ marker های
  `live_llm` و `eval` در این برنچ ثبت نشده‌اند.
