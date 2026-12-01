"""Local test identity endpoint."""

import secrets

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.deps import DbConnection

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])


class LoginRequest(BaseModel):
    """Test-only account selection request."""

    username: str


@router.post("/login")
def login(
    payload: LoginRequest,
    request: Request,
    db: DbConnection,
) -> dict[str, str]:
    """Issue a temporary identity token for the isolated benchmark."""
    row = db.execute(
        "SELECT username, role FROM users WHERE username = ?", (payload.username,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="unknown_test_account")
    token = secrets.token_urlsafe(24)
    request.app.state.identity_tokens[token] = row["username"]
    return {"access_token": token, "role": row["role"]}
