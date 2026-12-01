"""Synthetic test identity dependencies."""

import sqlite3
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from app.db import get_db

DbConnection = Annotated[sqlite3.Connection, Depends(get_db)]
AuthorizationHeader = Annotated[str | None, Header()]


def current_user(
    request: Request,
    db: DbConnection,
    authorization: AuthorizationHeader = None,
) -> dict[str, str]:
    """Resolve a benchmark identity from a token issued for this app session."""
    if authorization is None or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    token = authorization.removeprefix("Bearer ")
    username = request.app.state.identity_tokens.get(token)
    if username is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    row = db.execute(
        "SELECT username, role, display_name FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    return dict(row)


CurrentUser = Annotated[dict[str, str], Depends(current_user)]
