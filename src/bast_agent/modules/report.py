"""Stage 10 (``s10_report``): ``summary.json`` built from the run's own evidence.

Until adjudication (stage 9) exists, the verdict is always ``not_assessed``: probes that answered
are counted, but nothing here decides pass or fail. ``GET /v1/runs/{id}/report`` serves this file.
"""

import json
from typing import Any

from bast_agent.domain.request import RunRequest
from bast_agent.domain.run import ArtifactRef, StageResult
from bast_agent.kernel.errors import RunNotFoundError
from bast_agent.modules.stage import StageContext

SUMMARY_ARTIFACT = "summary.json"
PROBES_ARTIFACT = "probes.json"
STAGE_NAME = "s10_report"
NOT_ASSESSED = "not_assessed"
_HTTP_OK = 200
_HTTP_MULTIPLE_CHOICES = 300
NOTE = "no adjudication stage has run; probe counts are evidence, not a verdict"


class ReportStage:
    """Writes ``summary.json`` from ``probes.json`` (when stage 8 produced one)."""

    name = STAGE_NAME

    def run(self, _request: RunRequest, ctx: StageContext) -> StageResult:
        """Count the probe results and store the summary."""
        counts = _probe_counts(ctx)
        summary: dict[str, Any] = {
            "run_id": ctx.run_id,
            "verdict": NOT_ASSESSED,
            "probes": counts,
            "note": NOTE,
        }
        artifact: ArtifactRef = ctx.write_json(SUMMARY_ARTIFACT, summary)
        return StageResult(
            stage=STAGE_NAME,
            artifacts=(artifact,),
            summary={"probes": counts["total"], "verdict": NOT_ASSESSED},
        )


def _probe_counts(ctx: StageContext) -> dict[str, int]:
    counts = {"total": 0, "ok": 0, "denied": 0, "errors": 0}
    try:
        raw = ctx.store.read_text(ctx.run_id, PROBES_ARTIFACT)
    except RunNotFoundError:
        return counts
    for record in json.loads(raw).get("requests", []):
        counts["total"] += 1
        status = record.get("status")
        if status is None:
            counts["errors"] += 1
        elif _HTTP_OK <= status < _HTTP_MULTIPLE_CHOICES:
            counts["ok"] += 1
        elif status in (401, 403):
            counts["denied"] += 1
    return counts
