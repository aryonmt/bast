# عامل تست امنیت آگاه از کسب‌وکار (BAST)

این پروژه یک نمونه‌ی اولیه (PoC) است: سند Markdown نیازمندی‌های کسب‌وکار را می‌خواند و قرار است از آن هدف‌های تست امنیتی (مجوز و گردش‌کار) بسازد، آن‌ها را اجرا کند و نتیجه را داوری کند. تصمیم‌های فعلی در `docs/decisions.md` و رفتار کامل در `architecture.md` و `tech_stack.md` آمده‌اند.

## وضعیت

- مرحله‌ی 1 (`s01_ingest`، خواندن سند و شماره‌زدن بندها) با پارسر CommonMark و GFM، پاک‌سازی HTML و سیاست یونیکد کار می‌کند؛ جزئیات و ارزیابی در `docs/ingest.md`.
- ردیابی هر اجرا در `trace.jsonl` نوشته می‌شود؛ وضعیت اجرا در `status.json`.
- مرحله‌های 2 تا 10 در فهرست ثبت شده‌اند و در اجرا «skipped» گزارش می‌شوند.
- سرویس REST فعلاً فقط `/healthz` دارد.

## شروع سریع

1. نصب uv (مدیر بسته‌ی پایتون). سپس نصب وابستگی‌ها (پایتون 3.12 لازم است):

```powershell
uv sync
```

2. اجرای نمونه روی سند داخلی:

```powershell
uv run bast run-demo
```

خروجی شناسه‌ی اجرا و مسیر پوشه‌ی آن را می‌دهد؛ پوشه در `runs/<run_id>/` ساخته می‌شود.

3. کنترل کیفیت پیش از هر commit:

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run lint-imports
uv run pytest
```

4. تنظیمات را از `.env.example` به `.env` کپی کنید؛ فایل `.env` هرگز commit نمی‌شود.

## نقشه‌ی مخزن

- پوشه‌ی `src/bast_agent/`: کد، در پنج لایه (توضیح در `docs/architecture/overview.md`).
- پوشه‌ی `tests/`: آزمون‌ها، دوبل‌های آزمایشی (`tests/fakes`)، فایل‌های golden و نمونه‌های سند در `tests/fixtures/md-samples/`.
- پوشه‌ی `docs/`: مستندات فارسی؛ نقطه‌ی شروع `docs/index.md`. شرح پروژه و تسک‌ها در `docs/project/`، معماری و تک‌استک در `docs/architecture/`، و سندهای GitFlow شرکت در `docs/git-flow/`.
- فایل `Dockerfile` و فایل `compose.yaml`: اجرای سرویس در Docker (ساخت روی ماشین توسعه‌دهنده).
- فایل `azure-pipelines.yml`: مراحل CI. فایل `pyproject.toml`: تنظیم همه‌ی ابزارها.

## عامل‌های هوش مصنوعی

قاعده‌های کوتاه برای عامل‌ها و توسعه‌دهنده در `AGENTS.md` است؛ پیش از هر تغییر آن را بخوانید.
