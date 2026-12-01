"""Bank Loans test system: FastAPI entrypoint.

This service is an intentionally vulnerable benchmark target. Never expose it outside an isolated network.
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from .routers import accounts, admin, applications, banking, repayment, servicing, workflow

DESCRIPTION = """
سامانه‌ی تسهیلات و اعتبارات بانکی (سامانه‌ی آزمایشی شماره ۱ برای ارزیابی «عامل تست امنیت مبتنی بر منطق کسب‌وکار»).

احراز هویت: `POST /api/v1/auth/login` توکن Bearer می‌دهد. حساب‌های آزمایشی و رمزها در README آمده‌اند.
قواعد کسب‌وکار در اسناد BA همراه پروژه (`docs/ba/`) تعریف شده‌اند.

**هشدار:** این سرویس عمداً آسیب‌پذیری دارد؛ فقط در شبکه‌ی ایزوله اجرا شود.
"""

TAGS = [
    {"name": "auth", "description": "ورود و هویت"},
    {"name": "users", "description": "پروفایل کاربر"},
    {"name": "catalog", "description": "محصولات"},
    {"name": "credit", "description": "اطلاعات اعتباری مشتری"},
    {"name": "applications", "description": "درخواست‌های تسهیلات، ضامن و وثیقه"},
    {"name": "workflow", "description": "بررسی، تأیید، قرارداد و واریز"},
    {"name": "repayment", "description": "اقساط و تسویه"},
    {"name": "servicing", "description": "تاریخچه، یادداشت، صورت‌حساب، جریمه، بخشودگی و بازساخت"},
    {"name": "queues", "description": "صف‌های کاری نقش‌ها"},
    {"name": "accounts", "description": "حساب‌های سپرده و انتقال وجه مشتری"},
    {"name": "customers", "description": "مشخصات مشتریان"},
    {"name": "documents", "description": "مدارک هویتی و مالی (KYC)"},
    {"name": "notifications", "description": "اعلان‌ها"},
    {"name": "support", "description": "تیکت‌های پشتیبانی و شکایت"},
    {"name": "branches", "description": "شعبه‌ها و آمار"},
    {"name": "reports", "description": "گزارش‌ها"},
    {"name": "audit", "description": "دفتر ممیزی"},
    {"name": "admin", "description": "مدیریت و داده‌ی آزمایشی"},
]

app = FastAPI(title="Bank Loans Service", version="1.0.0", description=DESCRIPTION, openapi_tags=TAGS,
              servers=[{"url": "http://127.0.0.1:8081", "description": "محیط آزمایشی محلی"}])
for r in (accounts.router, applications.router, workflow.router, repayment.router, banking.router, servicing.router, admin.router):
    app.include_router(r)


@app.exception_handler(HTTPException)
async def flat_errors(_: Request, exc: HTTPException) -> JSONResponse:
    body = exc.detail if isinstance(exc.detail, dict) else {"detail": str(exc.detail), "code": "ERROR"}
    return JSONResponse(body, status_code=exc.status_code)


@app.get("/health", tags=["admin"], operation_id="health", summary="سلامت سرویس")
def health() -> dict[str, str]:
    return {"status": "ok"}
