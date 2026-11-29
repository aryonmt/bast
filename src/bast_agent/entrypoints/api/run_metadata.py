"""Run-folder metadata written when a run is accepted (target, accounts, config).

Only variable names are written for passwords; secret values never reach the run folder.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from bast_agent.kernel.errors import BastError

if TYPE_CHECKING:
    from collections.abc import Callable

    from bast_agent.entrypoints.api.schemas import CreateRunRequest
    from bast_agent.entrypoints.api.validation import ValidatedTarget
    from bast_agent.ports.run_store import RunStore


def write_api_metadata(
    *,
    store: RunStore,
    redact: Callable[[object], object],
    run_id: str,
    req: CreateRunRequest,
    target: ValidatedTarget,
) -> None:
    """Write the API metadata files of one run (passwords appear only as variable names)."""
    target_data = {
        "base_url": target.base_url,
        "scheme": target.scheme,
        "host": target.host,
        "port": target.port,
    }
    accounts_data = [
        {"role": a.role, "username": a.username, "password_env": a.password_env}
        for a in req.accounts
    ]
    run_config = {
        "build": req.build.model_dump(mode="json"),
        "gate": req.gate.model_dump(mode="json"),
        "run_level": req.run_level,
        "api_docs": req.api_docs.model_dump(mode="json") if req.api_docs else None,
        "document": {"doc_id": req.document.doc_id, "version": req.document.version},
    }
    store.write_json(run_id, "target.json", redact(target_data))
    store.write_json(run_id, "accounts.json", redact(accounts_data))
    store.write_json(run_id, "run_config.json", redact(run_config))
    if req.hints is not None:
        store.write_json(run_id, "hints.json", redact(req.hints))
    if req.rules_override is not None:
        store.write_json(run_id, "rules_override.json", redact(req.rules_override))


def read_run_inputs(store: RunStore, run_id: str) -> dict[str, dict[str, str] | None]:
    """Return the target, document and build a run was accepted with.

    Each value is ``None`` when its file is missing, for example in run folders written before
    these files existed. The values never include secrets.

    Args:
        store: Run folder store to read from.
        run_id: Identifier of the run.

    Returns:
        A mapping with the keys ``target``, ``document`` and ``build``.
    """
    target = _read_json_object(store, run_id, "target.json")
    config = _read_json_object(store, run_id, "run_config.json")
    return {
        "target": {"base_url": target["base_url"]} if "base_url" in target else None,
        "document": config.get("document"),
        "build": config.get("build"),
    }


def _read_json_object(store: RunStore, run_id: str, name: str) -> dict[str, Any]:
    """Parse one JSON object from the run folder, or return an empty dict if it is absent."""
    try:
        parsed = json.loads(store.read_text(run_id, name))
    except BastError:
        return {}
    return parsed if isinstance(parsed, dict) else {}
