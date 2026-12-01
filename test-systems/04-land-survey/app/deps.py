"""Synthetic test identity dependencies."""

import sqlite3
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request

from app.db import connect


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    """Yield the SQLite connection bound to the current app instance."""
    connection = connect(request.app.state.db_path)
    try:
        yield connection
    finally:
        connection.close()


DbConnection = Annotated[sqlite3.Connection, Depends(get_db)]
AuthorizationHeader = Annotated[str | None, Header()]


def current_user(
    request: Request,
    db: DbConnection,
    authorization: AuthorizationHeader = None,
) -> dict[str, str]:
    """Resolve a benchmark identity from a token issued for this app session."""
    if authorization is None or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401)
    token = authorization.removeprefix("Bearer ")
    username = request.app.state.identity_tokens.get(token)
    if username is None:
        raise HTTPException(status_code=401)
    row = db.execute(
        "SELECT username, role, display_name FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=401)
    return dict(row)


CurrentUser = Annotated[dict[str, str], Depends(current_user)]
