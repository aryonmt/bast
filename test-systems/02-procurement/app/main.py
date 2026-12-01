"""Procurement test system: FastAPI entrypoint.

This service exists to evaluate security-testing tooling. Run it only on an isolated network.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import db
from .routers import (
    admin,
    attachments,
    audit,
    auth,
    budgets,
    delegations,
    departments,
    goods_receipts,
    invoices,
    items,
    notifications,
    payments,
    portal,
    purchase_orders,
    reports,
    requisitions,
    rfqs,
    users,
    vendors,
)

DESCRIPTION = """
سامانه‌ی تدارکات و خرید سازمانی (شرکت نمونه‌ی ارغوان صنعت).

احراز هویت: `POST /api/v1/auth/login` توکن Bearer می‌دهد. اسناد تحلیل کسب‌وکار همراه سامانه در پوشه‌ی `docs/ba` قرار دارند.
خطاها به شکل `{"detail": "...", "code": "..."}` برگردانده می‌شوند.
"""

TAGS = [
    {"name": "auth", "description": "ورود، خروج و هویت کاربر"},
    {"name": "users", "description": "کاربران و پروفایل"},
    {"name": "departments", "description": "واحدهای سازمانی"},
    {"name": "delegations", "description": "تفویض اختیار تأیید واحد"},
    {"name": "budgets", "description": "بودجه‌ی واحدها و دفتر بودجه"},
    {"name": "vendors", "description": "تأمین‌کنندگان، ارزیابی، قرارداد و اطلاعات بانکی"},
    {"name": "vendor-portal", "description": "پورتال تأمین‌کننده"},
    {"name": "items", "description": "کالاها و خدمات"},
    {"name": "requisitions", "description": "درخواست‌های خرید"},
    {"name": "attachments", "description": "پیوست‌ها و طبقه‌بندی"},
    {"name": "rfqs", "description": "استعلام قیمت و پیشنهادها"},
    {"name": "purchase-orders", "description": "سفارش‌های خرید"},
    {"name": "goods-receipts", "description": "رسید کالا و انبار"},
    {"name": "inventory", "description": "موجودی انبار"},
    {"name": "invoices", "description": "فاکتور و تطبیق سه‌طرفه"},
    {"name": "payments", "description": "پرداخت‌ها"},
    {"name": "reports", "description": "گزارش‌ها"},
    {"name": "audit", "description": "دفتر رویدادها"},
    {"name": "notifications", "description": "اعلان‌ها"},
    {"name": "admin", "description": "پیکربندی و داده‌ی آزمایشی"},
]


@asynccontextmanager
async def lifespan(_: FastAPI):
    conn = db.connect()
    try:
        db.init_db(conn)
    finally:
        conn.close()
    yield


app = FastAPI(
    title="Procurement Service",
    version="1.0.0",
    description=DESCRIPTION,
    openapi_tags=TAGS,
    lifespan=lifespan,
    servers=[{"url": "http://127.0.0.1:8082", "description": "محیط آزمایشی محلی"}],
)

for module in (
    auth,
    users,
    departments,
    delegations,
    budgets,
    vendors,
    portal,
    items,
    requisitions,
    attachments,
    rfqs,
    purchase_orders,
    goods_receipts,
    invoices,
    payments,
    audit,
    notifications,
    reports,
    admin,
):
    app.include_router(module.router)


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
    body = exc.detail if isinstance(exc.detail, dict) else {"detail": str(exc.detail), "code": "ERROR"}
    return JSONResponse(body, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    location = ".".join(str(part) for part in errors[0].get("loc", ()) if part != "body") if errors else ""
    detail = f"ورودی نامعتبر است ({location})" if location else "ورودی نامعتبر است"
    return JSONResponse({"detail": detail, "code": "VALIDATION_ERROR"}, status_code=422)


@app.get("/health", tags=["admin"], operation_id="health", summary="وضعیت سرویس")
def health() -> dict[str, str]:
    return {"status": "ok"}
