"""Stage-8 runner: orchestrate sessions, world-state discovery and scenario execution."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from src.domain.s08_execution import ExecutionResults
from src.domain.scenarios import ObjectivesArtifact
from src.domain.system_map import AccountRef, ApiCatalog, SystemMap
from src.kernel.errors import RunNotFoundError
from src.kernel.redaction import Redactor
from src.modules.execution.s08_call_journal import (
    CALL_JOURNAL_ARTIFACT,
    CallJournal,
    RecordingHttpClient,
    RecordingLlmProvider,
)
from src.modules.execution.s08_scenario_executor import (
    DEFAULT_MAX_SCENARIOS,
    ExecutionDeps,
    execute_scenarios,
)
from src.modules.execution.s08_session_manager import SessionManager
from src.modules.execution.s08_world_state import discover_world_state

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from src.modules.stage import StageContext
    from src.ports.llm_provider import LlmProvider
    from src.ports.s08_http_client import TargetHttpClient

EXECUTION_RESULTS_ARTIFACT = "execution_results.json"
_CATALOG_ARTIFACT = "api_catalog.json"
_SYSTEM_MAP_ARTIFACT = "system_map.json"
_OBJECTIVES_ARTIFACT = "objectives.json"


def run_stage8(  # noqa: PLR0913 - explicit stage inputs, all keyword-only
    *,
    ctx: StageContext,
    http_client: TargetHttpClient,
    accounts: Sequence[AccountRef],
    secret_lookup: Callable[[str], str | None] | None = None,
    llm: LlmProvider | None = None,
    max_scenarios: int = DEFAULT_MAX_SCENARIOS,
    redact: Callable[[object], object] | None = None,
) -> ExecutionResults:
    """Authenticate test accounts, discover world state and execute bound stage-7 scenarios.

    Every HTTP and LLM call is journaled to ``s08_calls.jsonl`` before it is sent.
    """
    catalog, system_map = _load_stage6_artifacts(ctx)
    if catalog is None or system_map is None:
        return ExecutionResults(
            run_id=ctx.run_id,
            safety_stats=http_client.stats(),
            skipped="missing_stage6_artifacts",
        )
    ctx.store.write_text(ctx.run_id, CALL_JOURNAL_ARTIFACT, "")
    journal = CallJournal(
        lambda line: ctx.store.append_text(ctx.run_id, CALL_JOURNAL_ARTIFACT, line),
        redact=redact or Redactor(),
    )
    recording_http = RecordingHttpClient(http_client, journal)
    recording_llm = RecordingLlmProvider(llm, journal) if llm is not None else None
    sessions = SessionManager(
        http_client=recording_http,
        catalog=catalog,
        system_map=system_map,
        accounts=accounts,
        secret_lookup=secret_lookup,
    )
    ctx.log("s08_agent_loop", f"در حال احراز هویت {len(accounts)} حساب کاربری...", level="running")
    session_records = sessions.authenticate_all()
    auth_ok = sum(1 for s in session_records if s.authenticated)
    ctx.log(
        "s08_agent_loop",
        f"احراز هویت انجام شد: {auth_ok} از {len(session_records)} حساب موفق؛ کشف world_state...",
        level="info" if auth_ok == len(session_records) else "warn",
    )
    world_state = discover_world_state(
        http_client=recording_http,
        catalog=catalog,
        system_map=system_map,
        sessions=sessions,
    )
    ctx.log(
        "s08_agent_loop",
        (
            f"کشف وضعیت سامانه تمام شد: {world_state.records_total} رکورد "
            f"در {world_state.endpoints_probed} مسیر."
        ),
        level="info",
    )
    objectives = _load_objectives(ctx)
    scenarios = (
        execute_scenarios(
            objectives.scenarios,
            ExecutionDeps(
                catalog=catalog,
                system_map=system_map,
                sessions=sessions,
                world=world_state,
                http_client=recording_http,
                llm=recording_llm,
            ),
            max_scenarios=max_scenarios,
        )
        if objectives is not None
        else []
    )
    for item in scenarios:
        first_ex = item.exchanges[0] if item.exchanges else None
        http_info = (
            f"{first_ex.method} {first_ex.path} -> HTTP {first_ex.status}"
            if first_ex is not None
            else item.status
        )
        lvl = "warn" if item.status in {"blocked_by_safety", "setup_failed"} else "info"
        ctx.log(
            "s08_agent_loop",
            f"اجرای {item.scenario_id} ({item.actor_account or '-'}): {http_info}",
            level=lvl,
        )
    return ExecutionResults(
        run_id=ctx.run_id,
        document_hash=system_map.document_hash,
        snapshot_id=system_map.snapshot_id,
        step="step2_execution" if objectives is not None else "step1_discovery",
        sessions=session_records,
        world_state=world_state,
        scenarios=scenarios,
        safety_stats=http_client.stats(),
    )


def _load_stage6_artifacts(ctx: StageContext) -> tuple[ApiCatalog | None, SystemMap | None]:
    try:
        raw_cat = json.loads(ctx.store.read_bytes(ctx.run_id, _CATALOG_ARTIFACT))
        raw_map = json.loads(ctx.store.read_bytes(ctx.run_id, _SYSTEM_MAP_ARTIFACT))
        if isinstance(raw_map, dict) and "skipped" in raw_map:
            return None, None
        return ApiCatalog.model_validate(raw_cat), SystemMap.model_validate(raw_map)
    except (FileNotFoundError, KeyError, RunNotFoundError, TypeError, ValueError):
        return None, None


def _load_objectives(ctx: StageContext) -> ObjectivesArtifact | None:
    try:
        raw = json.loads(ctx.store.read_bytes(ctx.run_id, _OBJECTIVES_ARTIFACT))
        if isinstance(raw, dict) and "skipped" in raw:
            return None
        return ObjectivesArtifact.model_validate(raw)
    except (FileNotFoundError, KeyError, RunNotFoundError, TypeError, ValueError):
        return None
