"""Validation of the optional test-system part of a console run request."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

from bast_agent.entrypoints.api.errors import ApiError
from bast_agent.entrypoints.api.validation import (
    AllowlistEntry,
    validate_openapi_url,
    validate_target_token,
    validate_target_url,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from bast_agent.entrypoints.api.run_manager import TargetInputsFactory
    from bast_agent.modules.default_stages import TargetInputs


class TargetPlanner:
    """Validates the optional ``target`` of a start request and returns how to build its inputs."""

    def __init__(
        self,
        *,
        allowlist: Sequence[AllowlistEntry],
        env: Mapping[str, str],
        token_env_prefix: str,
        build: TargetInputsFactory,
    ) -> None:
        """Keep the allowlist, the variables and the inputs builder of one console."""
        self._allowlist = allowlist
        self._env = env
        self._prefix = token_env_prefix
        self._build = build

    def plan(self, payload: dict[str, Any]) -> Callable[[], TargetInputs | None] | None:
        """Return a builder of the target inputs, or ``None``; raise ApiError if invalid."""
        raw = payload.get("target")
        if raw is None:
            return None
        if not isinstance(raw, dict) or not isinstance(raw.get("base_url"), str):
            raise ApiError(422, "VALIDATION_ERROR", "target.base_url is required.")
        target = validate_target_url(raw["base_url"], self._allowlist)
        api_docs = payload.get("api_docs")
        if isinstance(api_docs, dict) and isinstance(api_docs.get("openapi_url"), str):
            validate_openapi_url(api_docs["openapi_url"], target)
        token_env = raw.get("token_env")
        if token_env is not None and not isinstance(token_env, str):
            raise ApiError(422, "VALIDATION_ERROR", "target.token_env must be a string.")
        validate_target_token(token_env, prefix=self._prefix, env=self._env)
        return lambda: self._build(target, token_env, threading.Event())
