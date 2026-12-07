"""Stage 9 (``s09_adjudicator``): deterministic evidence-based adjudication (T15)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from src.domain.findings import (
    AdjudicatedFinding,
    AdjudicationSummary,
    FindingsArtifact,
    GateVerdict,
)
from src.domain.run import StageResult
from src.kernel.errors import RunNotFoundError
from src.modules.result_analysis.s09_evidence_helpers import (
    known_session_users,
    known_world_record_ids,
)
from src.modules.result_analysis.s09_llm_adjudicator import refine_findings_with_llm
from src.modules.result_analysis.s09_verdict_rules import (
    decide_verdict,
    opt_int,
    opt_str,
    primary_exchange,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from src.modules.stage import StageContext
    from src.ports.llm_provider import LlmProvider

STAGE_NAME = "s09_adjudicator"
FINDINGS_ARTIFACT = "findings.json"
OBJECTIVES_ARTIFACT = "objectives.json"
EXECUTION_RESULTS_ARTIFACT = "execution_results.json"
BLOCKS_ARTIFACT = "blocks.json"
SYSTEM_MAP_ARTIFACT = "system_map.json"

_REMEDIATION_BY_CATEGORY: dict[str, str] = {
    "A": "اعمال کنترل دسترسی سمت سرور بر اساس نقش مجاز و جداسازی نقشهای مدیریتی از عملیاتی.",
    "B": "بررسی مالکیت رکورد و محدودهٔ شعبه/واحد در سمت سرور پیش از بازگرداندن یا تغییر داده.",
    "C": "اعتبارسنجی قطعی پیش‌شرطها و ماشین وضعیت در تمام مسیرها از جمله عملیات دسته‌ای.",
    "D": "اعمال محدودیتهای عددی، یک‌بارمصرف‌بودن عملیات حساس و تفکیک وظایف در سمت سرور.",
    "E": "حذف یا ماسک‌کردن فیلدهای حساس مانند کد ملی و یادداشت داخلی در خروجی پاسخ و گزارشها.",
}


class AdjudicatorStage:
    """Evaluate stage-8 execution evidence against stage-7 objectives (hybrid + LLM)."""

    name = STAGE_NAME

    def __init__(
        self,
        redact: Callable[[object], object] | None = None,
        llm: LlmProvider | None = None,
    ) -> None:
        """Store optional redactor and optional LLM provider for semantic 2xx adjudication."""
        self._redact = redact or (lambda value: value)
        self._llm = llm

    def run(self, _request: object, ctx: StageContext) -> StageResult:
        """Read stage-7/8 artifacts, adjudicate findings and write ``findings.json``."""
        objectives = _read_optional_json(ctx, OBJECTIVES_ARTIFACT)
        execution = _read_optional_json(ctx, EXECUTION_RESULTS_ARTIFACT)
        blocks = _read_optional_json(ctx, BLOCKS_ARTIFACT) if self._llm is not None else None
        system_map = (
            _read_optional_json(ctx, SYSTEM_MAP_ARTIFACT) if self._llm is not None else None
        )
        ctx.log(STAGE_NAME, "شروع داوری قطعی و بررسی معنایی پاسخهای 2xx...", level="running")
        artifact = adjudicate_run(
            ctx.run_id,
            objectives,
            execution,
            llm=self._llm,
            blocks=blocks,
            system_map=system_map,
        )
        ref = ctx.write_json(FINDINGS_ARTIFACT, self._redact(artifact.model_dump(mode="json")))
        return StageResult(
            stage=STAGE_NAME,
            artifacts=(ref,),
            summary={
                "verdict": artifact.verdict,
                "confirmed": artifact.summary.confirmed,
                "suspected": artifact.summary.suspected,
                "executed": artifact.summary.executed,
            },
        )


def adjudicate_run(
    run_id: str,
    objectives: Mapping[str, Any] | None,
    execution: Mapping[str, Any] | None,
    *,
    llm: LlmProvider | None = None,
    blocks: Mapping[str, Any] | None = None,
    system_map: Mapping[str, Any] | None = None,
) -> FindingsArtifact:
    """Adjudicate stage-8 results deterministically, then optionally refine 2xx with LLM."""
    raw_results = (execution or {}).get("scenarios") or []
    if not raw_results or not isinstance(raw_results, list):
        return FindingsArtifact(run_id=run_id, verdict="not_assessed")

    by_id = {
        str(item["id"]): item
        for item in (objectives or {}).get("scenarios") or ()
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    known_users = known_session_users(execution)
    known_ids = known_world_record_ids(execution)
    findings = tuple(
        _adjudicate_one(
            result, by_id.get(str(result.get("scenario_id") or "")), known_users, known_ids
        )
        for result in raw_results
        if isinstance(result, dict)
    )
    warnings: tuple[str, ...] = ()
    if llm is not None:
        findings, warnings = refine_findings_with_llm(
            findings,
            llm=llm,
            objectives=objectives,
            execution=execution,
            blocks=blocks,
            system_map=system_map,
        )
    summary = _summarize(findings)
    verdict = _gate_verdict(summary)
    return FindingsArtifact(
        run_id=run_id, verdict=verdict, summary=summary, findings=findings, warnings=warnings
    )


def _adjudicate_one(
    result: Mapping[str, Any],
    scenario: Mapping[str, Any] | None,
    known_users: frozenset[str],
    known_ids: frozenset[str] = frozenset(),
) -> AdjudicatedFinding:
    sid = str(result.get("scenario_id") or "SCN-000")
    sc = scenario or {}
    cat = str(sc.get("category") or "")
    sub = str(sc.get("sub_check") or "")
    exchanges = [e for e in result.get("exchanges") or () if isinstance(e, dict)]
    primary = primary_exchange(exchanges)
    verdict, reason, proof = decide_verdict(result, sc, exchanges, known_users, known_ids=known_ids)
    return AdjudicatedFinding(
        scenario_id=sid,
        category=cat,
        sub_check=sub,
        title=str(sc.get("title") or sid),
        severity=str(sc.get("severity") or "medium"),
        priority=str(sc.get("priority") or "P2"),
        verdict=verdict,
        reason=reason,
        actor_account=opt_str(result.get("actor_account")),
        victim_account=opt_str(result.get("victim_account")),
        http_method=str(primary.get("method") or "") if primary else "",
        http_path=str(primary.get("path") or "") if primary else "",
        http_status=opt_int(primary.get("status")) if primary else None,
        evidence_summary=proof,
        remediation=_REMEDIATION_BY_CATEGORY.get(cat, ""),
        claim_refs=tuple(str(c) for c in sc.get("claim_refs") or () if c),
        block_ids=tuple(str(b) for b in sc.get("block_ids") or () if b),
    )


def _summarize(findings: tuple[AdjudicatedFinding, ...]) -> AdjudicationSummary:
    keys = (
        "confirmed",
        "suspected",
        "not_reproduced",
        "false_positive",
        "inconclusive",
        "not_tested",
    )
    counts = {key: sum(1 for item in findings if item.verdict == key) for key in keys}
    executed = sum(1 for item in findings if item.verdict not in {"inconclusive", "not_tested"})
    return AdjudicationSummary(
        total_scenarios=len(findings),
        executed=executed,
        confirmed=counts["confirmed"],
        suspected=counts["suspected"],
        not_reproduced=counts["not_reproduced"],
        false_positive=counts["false_positive"],
        inconclusive=counts["inconclusive"],
        not_tested=counts["not_tested"],
    )


def _gate_verdict(summary: AdjudicationSummary) -> GateVerdict:
    if summary.total_scenarios == 0 or summary.executed == 0:
        return "not_assessed"
    if summary.confirmed > 0:
        return "FAIL"
    if summary.suspected > 0 or summary.inconclusive > 0 or summary.not_tested > 0:
        return "INCONCLUSIVE"
    return "PASS"


def _read_optional_json(ctx: StageContext, name: str) -> dict[str, Any] | None:
    try:
        raw = ctx.store.read_text(ctx.run_id, name)
    except RunNotFoundError:
        return None
    decoded = json.loads(raw)
    return decoded if isinstance(decoded, dict) else None
