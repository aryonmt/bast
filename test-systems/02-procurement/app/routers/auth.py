from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict, Field

from ..deps import Conn, User, audit, bearer, err, issue_session, user_summary
from ..rules import PASSWORD_MIN_LENGTH
from ..security import hash_password, verify_password

router = APIRouter(tags=["auth"])


class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


class ChangePasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=200)


@router.post(
    "/api/v1/auth/login",
    operation_id="login",
    summary="ورود به سامانه",
    description="نام کاربری و رمز را بررسی می‌کند و توکن Bearer همراه با خلاصه‌ی کاربر برمی‌گرداند. حساب غیرفعال اجازه‌ی ورود ندارد.",
)
def login(body: LoginBody, conn: Conn) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM users WHERE username = ?", (body.username,)).fetchone()
    if row is None or not verify_password(body.password, row["password_hash"]):
        raise err(401, "نام کاربری یا رمز عبور نادرست است", "INVALID_CREDENTIALS")
    if not row["is_active"]:
        raise err(403, "حساب کاربری غیرفعال است", "ACCOUNT_DISABLED")
    token, expires_in = issue_session(conn, row["id"])
    audit(conn, row, "auth.login", "user", row["id"], "ورود موفق")
    conn.commit()
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": user_summary(conn, row),
    }


@router.post(
    "/api/v1/auth/logout",
    operation_id="logout",
    summary="خروج از سامانه",
    description="نشست جاری کاربر را حذف می‌کند. پس از خروج، توکن فعلی دیگر معتبر نیست.",
)
def logout(
    user: User,
    conn: Conn,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> dict[str, str]:
    if creds is not None:
        conn.execute("DELETE FROM sessions WHERE token = ? AND user_id = ?", (creds.credentials, user["id"]))
    audit(conn, user, "auth.logout", "user", user["id"], "خروج")
    conn.commit()
    return {"status": "ok"}


@router.get(
    "/api/v1/auth/me",
    operation_id="whoami",
    summary="کاربر جاری",
    description="خلاصه‌ی کاربر صاحب توکن را برمی‌گرداند؛ همان فیلدهای پاسخ ورود.",
)
def whoami(user: User, conn: Conn) -> dict[str, Any]:
    return user_summary(conn, user)


@router.post(
    "/api/v1/auth/change-password",
    operation_id="change_password",
    summary="تغییر رمز عبور",
    description="رمز فعلی را بررسی و رمز جدید را ذخیره می‌کند. رمز جدید باید دست‌کم ده نویسه باشد و نشست‌های دیگر کاربر حذف می‌شوند.",
)
def change_password(
    body: ChangePasswordBody,
    user: User,
    conn: Conn,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> dict[str, str]:
    stored = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()
    if stored is None or not verify_password(body.current_password, stored["password_hash"]):
        raise err(401, "رمز عبور فعلی نادرست است", "INVALID_CREDENTIALS")
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(body.new_password), user["id"]))
    current_token = creds.credentials if creds is not None else ""
    conn.execute("DELETE FROM sessions WHERE user_id = ? AND token <> ?", (user["id"], current_token))
    audit(conn, user, "user.change_password", "user", user["id"], "تغییر رمز عبور")
    conn.commit()
    return {"status": "ok"}
