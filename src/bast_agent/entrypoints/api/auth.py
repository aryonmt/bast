"""Bearer token authentication dependency for ``/v1`` REST endpoints."""

from __future__ import annotations

import secrets
from typing import TYPE_CHECKING

from fastapi import Header

from bast_agent.entrypoints.api.errors import ApiError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable


def make_bearer_auth(expected_token: str) -> Callable[[str | None], Awaitable[None]]:
    """Create a FastAPI dependency validating ``Authorization: Bearer <token>``.

    Args:
        expected_token: Non-empty expected service token.

    Returns:
        FastAPI dependency callable that raises 401 ``UNAUTHORIZED`` on mismatch.
    """
    expected_bytes = expected_token.encode("utf-8")

    async def _verify(authorization: str | None = Header(default=None)) -> None:
        if not authorization:
            raise ApiError(401, "UNAUTHORIZED", "Missing bearer token.")
        scheme, _, provided = authorization.partition(" ")
        if scheme.lower() != "bearer" or not provided:
            raise ApiError(401, "UNAUTHORIZED", "Invalid Authorization header format.")
        if not secrets.compare_digest(provided.encode("utf-8"), expected_bytes):
            raise ApiError(401, "UNAUTHORIZED", "Invalid bearer token.")

    return _verify
