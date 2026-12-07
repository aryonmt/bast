"""Stage 8 (``s08_agent_loop``): target probing, session setup and world-state discovery.

Always writes ``probes.json`` for read-only GET probing (backward compatible with stage 9).
When ``execution`` is configured, also runs stage-8 step-1 session authentication and read-only
world-state discovery and writes ``execution_results.json``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from src.domain.run import StageResult
from src.modules.execution.s08_runner import EXECUTION_RESULTS_ARTIFACT, run_stage8
from src.modules.execution.s08_scenario_executor import DEFAULT_MAX_SCENARIOS

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from src.domain.request import RunRequest
    from src.domain.run import ArtifactRef
    from src.domain.system_map import AccountRef
    from src.modules.stage import StageContext
    from src.ports.llm_provider import LlmProvider
    from src.ports.s08_http_client import TargetHttpClient
    from src.ports.target_probe import TargetProbe

PROBES_ARTIFACT = "probes.json"
STAGE_NAME = "s08_agent_loop"
NO_TARGET = "no_target"


@dataclass(frozen=True, slots=True)
class ProbeLimits:
    """Bounds of the GET probing."""

    max_requests: int = 50


@dataclass(frozen=True, slots=True)
class ExecutionConfig:
    """Optional stage-8 execution collaborators (safety HTTP client, accounts and redactor)."""

    http_client: TargetHttpClient
    accounts: Sequence[AccountRef] = ()
    secret_lookup: Callable[[str], str | None] | None = None
    redact: Callable[[object], object] | None = None
    llm: LlmProvider | None = None
    max_scenarios: int = DEFAULT_MAX_SCENARIOS


class AgentLoopStage:
    """Runs read-only GET probes and, when configured, stage-8 sessions and world discovery."""

    name = STAGE_NAME

    def __init__(
        self,
        probe: TargetProbe | None,
        openapi: Mapping[str, Any],
        limits: ProbeLimits,
        *,
        execution: ExecutionConfig | None = None,
    ) -> None:
        """Keep the probe, OpenAPI document, budget and optional stage-8 execution config."""
        self._probe = probe
        self._openapi = openapi
        self._limits = limits
        self._execution = execution

    def run(self, _request: RunRequest, ctx: StageContext) -> StageResult:
        """Send budgeted GET probes and optionally run stage-8 step-1 execution."""
        if self._probe is None:
            artifact: ArtifactRef = ctx.write_json(
                PROBES_ARTIFACT, {"requests": [], "skipped": NO_TARGET}
            )
            return StageResult(
                stage=STAGE_NAME,
                artifacts=(artifact,),
                summary={"requests": 0, "errors": 0, "skipped": NO_TARGET},
            )
        paths = _get_paths(self._openapi)[: self._limits.max_requests]
        ctx.log(
            STAGE_NAME,
            f"ارسال {len(paths)} پروب اولیه GET برای بررسی سلامت سامانه هدف...",
            level="running",
        )
        records = [self._probe_one(self._probe, path) for path in paths]
        errors = sum(1 for r in records if "error" in r)
        probe_ref = ctx.write_json(PROBES_ARTIFACT, {"requests": records})
        artifacts: list[ArtifactRef] = [probe_ref]
        summary: dict[str, Any] = {"requests": len(records), "errors": errors}

        if self._execution is not None:
            results = run_stage8(
                ctx=ctx,
                http_client=self._execution.http_client,
                accounts=self._execution.accounts,
                secret_lookup=self._execution.secret_lookup,
                llm=self._execution.llm,
                max_scenarios=self._execution.max_scenarios,
                redact=self._execution.redact,
            )
            payload: object = results.model_dump(mode="json")
            if self._execution.redact is not None:
                payload = self._execution.redact(payload)
            exec_ref = ctx.write_json(EXECUTION_RESULTS_ARTIFACT, payload)
            artifacts.append(exec_ref)
            summary["sessions_authenticated"] = sum(1 for s in results.sessions if s.authenticated)
            summary["discovered_records"] = results.world_state.records_total
            summary["scenarios_total"] = len(results.scenarios)
            summary["scenarios_executed"] = sum(
                1 for s in results.scenarios if s.status == "executed"
            )

        return StageResult(stage=STAGE_NAME, artifacts=tuple(artifacts), summary=summary)

    @staticmethod
    def _probe_one(probe: TargetProbe, path: str) -> dict[str, object]:
        try:
            response = probe.get(path)
        except OSError as exc:
            return {"method": "GET", "path": path, "status": None, "error": type(exc).__name__}
        return {"method": "GET", "path": path, "status": response.status}


def _get_paths(openapi: Mapping[str, Any]) -> list[str]:
    """GET operations whose path has no ``{parameter}``, in document order."""
    paths = openapi.get("paths", {})
    if not isinstance(paths, dict):
        return []
    return [
        p for p, ops in paths.items() if "{" not in p and isinstance(ops, dict) and "get" in ops
    ]
