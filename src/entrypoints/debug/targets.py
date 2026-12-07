"""Resolve fixed local systems to their BA documents and probe inputs."""

from __future__ import annotations

import json
import threading
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.domain.system_map import AccountRef
from src.entrypoints.api.errors import ApiError
from src.entrypoints.api.validation import (
    AllowlistEntry,
    parse_allowlist,
    validate_openapi_url,
    validate_target_url,
)
from src.entrypoints.debug.test_systems import TARGET_SYSTEMS

_SYSTEMS_ROOT = Path(__file__).resolve().parents[3] / "test-systems"

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from src.entrypoints.api.run_manager import TargetInputsFactory
    from src.modules.default_stages import TargetInputs


class TargetPlanner:
    """Validates the optional ``target`` of a start request and returns how to build its inputs."""

    def __init__(
        self,
        *,
        allowlist: Sequence[AllowlistEntry],
        build: TargetInputsFactory,
        reset_target: Callable[[str], None] | None = None,
    ) -> None:
        """Keep the allowlist, inputs builder, and optional pre-run DB reset hook."""
        self._allowlist = allowlist
        self._build = build
        self._reset_target = reset_target

    def plan(self, payload: dict[str, Any]) -> tuple[str, Callable[..., TargetInputs | None]]:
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
        accounts = _load_test_accounts(_SYSTEMS_ROOT / system.folder)

        def _build_fresh(cancel: threading.Event | None = None) -> TargetInputs | None:
            if self._reset_target is not None:
                self._reset_target(system.id)
            return _with_accounts(self._build(target, None, cancel or threading.Event()), accounts)

        return markdown, _build_fresh


def _load_test_accounts(system_dir: Path) -> tuple[AccountRef, ...]:
    path = system_dir / "benchmark" / "test_accounts.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    entries = raw.get("accounts") if isinstance(raw, dict) else None
    if not isinstance(entries, list):
        return ()
    accounts: list[AccountRef] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        role, username = item.get("role"), item.get("username")
        if isinstance(role, str) and role and isinstance(username, str) and username:
            accounts.append(
                AccountRef(
                    role=role,
                    username=username,
                    password_env=str(item.get("password_env") or ""),
                    purpose=str(item.get("purpose") or ""),
                )
            )
    return tuple(accounts)


def _with_accounts(
    built: TargetInputs | None, accounts: tuple[AccountRef, ...]
) -> TargetInputs | None:
    if built is None or not accounts:
        return built
    defaults = {
        acc.password_env: f"Test#{acc.username}2026" for acc in accounts if acc.password_env
    }
    base_lookup = built.secret_lookup

    def _lookup(name: str) -> str | None:
        found = base_lookup(name) if base_lookup is not None else None
        return found if found else defaults.get(name)

    return replace(
        built,
        accounts=built.accounts or accounts,
        secret_lookup=_lookup if defaults else base_lookup,
    )
