"""Resolve fixed local systems to their BA documents and probe inputs."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bast_agent.entrypoints.api.errors import ApiError
from bast_agent.entrypoints.api.validation import (
    AllowlistEntry,
    parse_allowlist,
    validate_openapi_url,
    validate_target_url,
)
from bast_agent.entrypoints.debug.test_systems import TARGET_SYSTEMS

_SYSTEMS_ROOT = Path(__file__).resolve().parents[4] / "test-systems"

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from bast_agent.entrypoints.api.run_manager import TargetInputsFactory
    from bast_agent.modules.default_stages import TargetInputs


class TargetPlanner:
    """Validates the optional ``target`` of a start request and returns how to build its inputs."""

    def __init__(
        self,
        *,
        allowlist: Sequence[AllowlistEntry],
        build: TargetInputsFactory,
    ) -> None:
        """Keep the allowlist, the variables and the inputs builder of one console."""
        self._allowlist = allowlist
        self._build = build

    def plan(self, payload: dict[str, Any]) -> tuple[str, Callable[[], TargetInputs | None]]:
        """Return the fixed BA document and target-input builder for a selected system."""
        target_id = payload.get("target_id")
        if not isinstance(target_id, str):
            raise ApiError(422, "TARGET_REQUIRED", "Select a test system.")
        system = next((item for item in TARGET_SYSTEMS if item.id == target_id), None)
        if system is None:
            raise ApiError(422, "UNKNOWN_TARGET_SYSTEM", "The selected target is unknown.")
        try:
            markdown = (_SYSTEMS_ROOT / system.folder / system.ba_document).read_text(
                encoding="utf-8"
            )
        except OSError as exc:
            raise ApiError(
                500, "TARGET_DOCUMENT_UNAVAILABLE", "The target BA document is unavailable."
            ) from exc
        target = validate_target_url(
            system.base_url, (*self._allowlist, *parse_allowlist([system.base_url]))
        )
        validate_openapi_url(system.openapi_url, target)
        return markdown, lambda: self._build(target, None, threading.Event())
