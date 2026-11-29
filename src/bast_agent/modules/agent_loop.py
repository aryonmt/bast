"""Stage 8 (``s08_agent_loop``): read-only GET probing of the test system.

Only GET operations of the run's OpenAPI document whose paths have no parameters are sent, up to
``ProbeLimits.max_requests``. Every request and its result (or error) goes to ``probes.json``.
Nothing is written to the target, and no model is called here.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from bast_agent.domain.request import RunRequest
from bast_agent.domain.run import ArtifactRef, StageResult
from bast_agent.modules.stage import StageContext
from bast_agent.ports.target_probe import TargetProbe

PROBES_ARTIFACT = "probes.json"
STAGE_NAME = "s08_agent_loop"
NO_TARGET = "no_target"


@dataclass(frozen=True, slots=True)
class ProbeLimits:
    """Bounds of the probing.

    Attributes:
        max_requests: Most GET requests one run may send.
    """

    max_requests: int = 50


class AgentLoopStage:
    """Probes the GET endpoints of the OpenAPI document; never writes to the target.

    Args:
        probe: Read-only HTTP port to the test system.
        openapi: Parsed OpenAPI document of the run (``paths`` is used).
        limits: Request budget.
    """

    name = STAGE_NAME

    def __init__(
        self,
        probe: TargetProbe | None,
        openapi: Mapping[str, Any],
        limits: ProbeLimits,
    ) -> None:
        """Keep the probe (``None`` when the run has no target), the document and the budget."""
        self._probe = probe
        self._openapi = openapi
        self._limits = limits

    def run(self, _request: RunRequest, ctx: StageContext) -> StageResult:
        """Send the budgeted GET probes and store what happened.

        Without a probe (no target was given for the run) nothing is sent, and the artifact
        says so instead of pretending that probing happened.
        """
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
        records = [self._probe_one(self._probe, path) for path in paths]
        errors = sum(1 for r in records if "error" in r)
        artifact = ctx.write_json(PROBES_ARTIFACT, {"requests": records})
        return StageResult(
            stage=STAGE_NAME,
            artifacts=(artifact,),
            summary={"requests": len(records), "errors": errors},
        )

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
