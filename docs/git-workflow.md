# روند git

مرجع شرکت در پوشه‌ی `docs/git-flow/` است. تنها خودکارسازی git در این مخزن فایل `tools/git_check.py` است که از `.pre-commit-config.yaml` صدا زده می‌شود.

## شاخه‌ها

| شاخه | کار |
|---|---|
| شاخه‌ی `main` | نسخه‌ی پایدار Production؛ commit مستقیم ممنوع |
| شاخه‌ی `develop` | ادغام کار روزانه؛ commit مستقیم ممنوع |
| شاخه‌ی `release/*` | آماده‌سازی انتشار؛ commit مستقیم ممنوع |
| شاخه‌ی `feature/<kebab>` | کار شما؛ نمونه `feature/add-ingest-tests`، و برای رفع باگ `feature/bugfix-<id>` |

نام شاخه‌ی کاری فقط حرف کوچک، رقم و خط تیره دارد. یک شاخه‌ی تازه از `develop` بسازید: `git switch develop && git switch -c feature/<kebab>`.

## قالب commit

```
type(scope): subject
```

- نوع (`type`) یکی از `feat`، `fix`، `docs`، `style`، `refactor`، `perf`، `test`، `build`، `ci`، `chore`، `revert`.
- بخش `(scope)` اختیاری است و فقط حرف کوچک، رقم و خط تیره دارد.
- سطر اول حداکثر 72 نویسه، انگلیسی و امری. نمونه: `feat(ingest): split headings into blocks`.
- پیام‌های خودکار `Merge ...` و `Merged PR N: ...` مجازند.

## درخواست ادغام (Pull Request)

1. شاخه‌ی `feature/*` را push کنید و PR به `develop` بسازید (ادغام مستقیم به `develop` یا `main` ممنوع است).
2. ابزار SonarQube کد را اسکن می‌کند (ابزار تحلیل کیفیت و امنیت کد).
3. مدیر تیم فنی (تأییدکننده‌ی اول) و سپس بازبین‌های تعریف‌شده در مخزن تأیید می‌کنند.
4. فایل `azure-pipelines.yml` را به‌صورت «سیاست اعتبارسنجی build» روی `develop` بگذارید؛ مرحله‌ها: `uv sync --locked`، ruff، mypy، lint-imports، آزمون‌ها با پوشش. مرحله‌ی SonarQube هنوز کامنت است تا service connection ساخته شود.
5. شاخه‌ی `release/*` فقط به `main` ادغام می‌شود (کار تیم DevOps).

## قلاب‌های git

نصب یک‌بار (قلاب‌ها فقط پایتون استاندارد می‌خواهند، نه uv):

```bash
uv run pre-commit install -t pre-commit -t commit-msg -t pre-push
```

- مرحله‌ی commit: اگر روی `main`، `develop` یا `release/*` باشید رد می‌کند.
- مرحله‌ی commit-msg: قالب `type(scope): subject` را می‌سنجد.
- مرحله‌ی pre-push: نام شاخه باید `feature/<kebab>` باشد.
- ممنوع: `--no-verify`، force-push و بازنویسی تاریخچه‌ی شاخه‌های مشترک.

## تصمیم گرفته‌شده: سند README مرجع است

دو سند شرکت با هم نمی‌خوانند. تصمیم این پروژه این است که فرایند `docs/git-flow/README.md` مرجع باشد و راهنمای Azure DevOps فقط برای کار با ابزار خوانده شود:

- کار روزمره روی `feature/<kebab>` است و رفع باگ مستقل روی `feature/bugfix-<id>`؛ هر دو با قالب فعلی نام شاخه می‌خوانند.
- شاخه‌ی `release/*` را مدیر فنی و تیم DevOps می‌سازند، نه برنامه‌نویس.
- پوشه‌ی `prerelease` در راهنما را همان `release` فرض می‌کنیم و نمی‌سازیم.
- پوشه‌ی `hotfix` استفاده نمی‌شود، چون فرایند README مسیری برای آن ندارد.
- هوک pre-push هر نامی جز `feature/<kebab>` را رد می‌کند؛ اگر شرکت پوشه‌ی دیگری را تأیید کرد، فقط یک خط در `tools/git_check.py` عوض می‌شود.

## پرسش‌های باز برای مدیر فنی (فقط هنگام انتشار لازم‌اند)

1. رفع فوری باگ Production از کدام شاخه شروع می‌شود، و بعد از انتشار ادغام دوباره‌ی `main` به `develop` چگونه است؟
2. قالب تگ `{s|k}{b|r}{YYYYMMDD}-v{M.m.p}` (تاریخ شمسی، مثال `sb14040904-v1.0.0`) فقط بعد از ادغام به `main` ساخته می‌شود و `main` فقط کد Production را دارد؛ پس تگ‌های Red چه زمانی ساخته می‌شوند؟ انتشار هم‌زمان روی دو سازمان یک تگ می‌گیرد یا دو تا، و چه کسی آن را می‌سازد؟

تا آن زمان تگ نسازید. هر تصمیم نهایی را در همین سند بنویسید و `tools/git_check.py` را هم‌زمان به‌روز کنید.
