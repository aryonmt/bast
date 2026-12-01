from __future__ import annotations

import os
import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from ..db import reset_data
from ..deps import Conn, allow, audit, err
from ..rules import DEFAULT_FISCAL_YEAR, Role

router = APIRouter(tags=["admin"])


class ConfigUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    maintenance_message: str | None = Field(default=None, max_length=500)
    default_fiscal_year: str | None = Field(default=None, pattern=r"^1[34]\d{2}$")


def _read_config(conn: sqlite3.Connection) -> dict[str, str]:
    values = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM app_config").fetchall()}
    return {
        "maintenance_message": values.get("maintenance_message", ""),
        "default_fiscal_year": values.get("default_fiscal_year", str(DEFAULT_FISCAL_YEAR)),
    }


def _set_config(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO app_config (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


@router.get(
    "/api/v1/admin/config",
    operation_id="get_config",
    summary="پیکربندی سامانه",
    description="پیام نگهداری و سال مالی پیش‌فرض سامانه را برمی‌گرداند.",
)
def get_config(actor: Annotated[sqlite3.Row, allow(Role.SYSTEM_ADMIN)], conn: Conn) -> dict[str, str]:
    return _read_config(conn)


@router.patch(
    "/api/v1/admin/config",
    operation_id="update_config",
    summary="ویرایش پیکربندی",
    description="مدیر سامانه پیام نگهداری یا سال مالی پیش‌فرض را تغییر می‌دهد. فیلد ناشناخته پذیرفته نمی‌شود.",
)
def update_config(
    body: ConfigUpdateBody,
    actor: Annotated[sqlite3.Row, allow(Role.SYSTEM_ADMIN)],
    conn: Conn,
) -> dict[str, str]:
    changes: list[str] = []
    if body.maintenance_message is not None:
        _set_config(conn, "maintenance_message", body.maintenance_message)
        changes.append("maintenance_message")
    if body.default_fiscal_year is not None:
        _set_config(conn, "default_fiscal_year", body.default_fiscal_year)
        changes.append("default_fiscal_year")
    audit(conn, actor, "config.update", "app_config", None, ",".join(changes))
    result = _read_config(conn)
    conn.commit()
    return result


@router.post(
    "/api/v1/admin/test-data/reset",
    operation_id="reset_test_data",
    summary="بازنشانی داده‌ی آزمایشی",
    description="همه‌ی جدول‌ها را پاک و داده‌ی آغازین را دوباره بارگذاری می‌کند. فقط در حالت آزمایشی در دسترس است.",
)
def reset_test_data(actor: Annotated[sqlite3.Row, allow(Role.SYSTEM_ADMIN)], conn: Conn) -> dict[str, Any]:
    if os.environ.get("PROCSVC_TEST_MODE", "1") != "1":
        raise err(404, "منبع یافت نشد", "NOT_FOUND")
    reset_data(conn)
    conn.commit()
    return {"status": "ok"}
