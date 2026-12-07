"""Stage 7 (``s07_objectives``): generate, validate and prioritize security scenarios (T07-T10)."""

from __future__ import annotations

import json
from functools import partial
from typing import TYPE_CHECKING, Any

from src.domain.run import StageResult
from src.domain.scenarios import (
    CATEGORY_LABELS,
    NotApplicableItem,
    ObjectivesArtifact,
    ScenarioBatchDraft,
    ScenarioDraft,
    SecurityScenario,
)
from src.kernel.errors import RunNotFoundError
from src.modules.doc_analysis.analysis_package import load_package
from src.modules.doc_analysis.call_progress import CallProgress
from src.modules.scenario_gen.s06_system_map import CATALOG_ARTIFACT, SYSTEM_MAP_ARTIFACT
from src.modules.scenario_gen.scenario_claim_slices import build_uncovered_claims_slices
from src.modules.scenario_gen.scenario_contested import (
    build_contested_slices,
    contested_claims,
    missing_check_targets,
)
from src.modules.scenario_gen.scenario_prompts import (
    SYSTEM_PROMPT,
    build_scenario_user_prompt,
)
from src.modules.scenario_gen.scenario_slicing import (
    ScenarioSlice,
    build_scenario_slices,
    build_uncovered_ops_slices,
)
from src.modules.scenario_gen.scenario_validator import validate_and_prioritize_scenarios
from src.modules.stage import RunCancelled
from src.ports.llm_provider import (
    LlmError,
    LlmOutputInvalidError,
    LlmProvider,
    LlmRequest,
    LlmUnavailableError,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from pydantic import JsonValue

    from src.modules.doc_analysis.analysis_package import AnalysisPackage
    from src.modules.stage import StageContext

STAGE_NAME = "s07_objectives"
OBJECTIVES_ARTIFACT = "objectives.json"
OBJECTIVES_REPORT_ARTIFACT = "objectives_report.md"
_MAX_INVALID_RETRIES = 1


class ObjectivesStage:
    """Generate and validate security test scenarios across all 5 SOW categories / 17 checks."""

    name = STAGE_NAME

    def __init__(
        self,
        *,
        llm: LlmProvider,
        redact: Callable[[object], object],
    ) -> None:
        """Store the structured LLM provider and artifact redactor."""
        self._llm = llm
        self._redact = redact

    def run(self, _request: object, ctx: StageContext) -> StageResult:
        """Build slices from stage 5 (+ optional stage 6), generate scenarios and validate."""
        package = load_package(ctx)
        system_map = _read_optional_json(ctx, SYSTEM_MAP_ARTIFACT)
        api_catalog = _read_optional_json(ctx, CATALOG_ARTIFACT)

        slices = build_scenario_slices(package, system_map=system_map, api_catalog=api_catalog)
        ctx.log(
            STAGE_NAME,
            f"قوانین به {len(slices)} برش تقسیم شدند؛ تولید سناریو روی 5 دسته و 17 زیرمحور...",
            level="running",
            details={"slices": len(slices)},
        )
        progress = CallProgress(
            ctx.store, ctx.run_id, lambda text: str(self._redact(text)), preserve_existing=True
        )
        all_drafts, all_na, failed_slices, last_error = self._run_slices(
            slices, progress, is_cancelled=ctx.is_cancelled
        )
        if slices and len(failed_slices) == len(slices) and last_error is not None:
            raise last_error

        first_pass = self._validate(
            package, all_drafts, all_na, system_map=system_map, api_catalog=api_catalog
        )
        gap_slices = _build_gap_slices(
            package, first_pass, system_map=system_map, api_catalog=api_catalog
        )
        artifact = first_pass
        if gap_slices:
            ctx.log(
                STAGE_NAME,
                f"تولید دور دوم برای {len(gap_slices)} برش تکمیلی پوشش...",
                level="running",
            )
            missing_now = _missing_names(first_pass)
            gap_drafts, gap_na, gap_failed, _ = self._run_slices(
                gap_slices, progress, is_cancelled=ctx.is_cancelled
            )
            all_drafts.extend(gap_drafts)
            all_na.extend(item for item in gap_na if item.sub_check in missing_now)
            failed_slices.extend(gap_failed)
            artifact = self._validate(
                package, all_drafts, all_na, system_map=system_map, api_catalog=api_catalog
            )

        json_ref = ctx.write_json(
            OBJECTIVES_ARTIFACT, self._redact(artifact.model_dump(mode="json"))
        )
        report_text = str(self._redact(_render_report_md(artifact)))
        report_ref = ctx.write_text(OBJECTIVES_REPORT_ARTIFACT, report_text)

        summary: dict[str, JsonValue] = {
            "slices": len(slices) + len(gap_slices),
            "scenarios": artifact.summary.scenarios_total,
            "t08": artifact.summary.t08_access_ownership_exposure,
            "t09": artifact.summary.t09_workflow_business_logic,
            "dropped": artifact.summary.dropped_total,
            "sub_checks_covered": artifact.summary.sub_checks_covered,
        }
        if failed_slices:
            summary["failed_slices"] = len(failed_slices)
        return StageResult(stage=STAGE_NAME, artifacts=(json_ref, report_ref), summary=summary)

    @staticmethod
    def _validate(
        package: AnalysisPackage,
        drafts: list[ScenarioDraft],
        not_applicable: list[NotApplicableItem],
        *,
        system_map: dict[str, Any] | None,
        api_catalog: dict[str, Any] | None,
    ) -> ObjectivesArtifact:
        return validate_and_prioritize_scenarios(
            package=package,
            drafts=drafts,
            not_applicable=not_applicable,
            system_map=system_map,
            api_catalog=api_catalog,
        )

    def _run_slices(
        self,
        slices: Sequence[ScenarioSlice],
        progress: CallProgress,
        *,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> tuple[
        list[ScenarioDraft],
        list[NotApplicableItem],
        list[str],
        LlmError | None,
    ]:
        drafts: list[ScenarioDraft] = []
        not_applicable: list[NotApplicableItem] = []
        failed: list[str] = []
        last_error: LlmError | None = None
        for slice_item in slices:
            if is_cancelled is not None and is_cancelled():
                raise RunCancelled
            try:
                batch = self._generate_slice(slice_item, progress)
            except (LlmUnavailableError, LlmOutputInvalidError) as exc:
                failed.append(slice_item.slice_id)
                last_error = exc
                continue
            drafts.extend(batch.scenarios)
            not_applicable.extend(batch.not_applicable)
        return drafts, not_applicable, failed, last_error

    def _generate_slice(
        self, slice_item: ScenarioSlice, progress: CallProgress
    ) -> ScenarioBatchDraft:
        user_prompt = build_scenario_user_prompt(slice_item)
        last_error: LlmOutputInvalidError | None = None
        for attempt in range(_MAX_INVALID_RETRIES + 1):
            index, call_ref = progress.start_stage_call(
                "s07",
                "generate_security_scenarios",
                attempt=attempt + 1,
                label=slice_item.slice_id,
            )
            try:
                resp = self._llm.generate_structured(
                    LlmRequest(
                        system_prompt=SYSTEM_PROMPT,
                        user_prompt=user_prompt,
                        response_schema=ScenarioBatchDraft,
                        temperature=0.0,
                        purpose="generate_security_scenarios",
                        call_ref=call_ref,
                        on_key_error=partial(progress.key_error, index),
                    )
                )
            except LlmOutputInvalidError as exc:
                progress.finish(index, "invalid", str(exc), raw_output=exc.raw_text)
                last_error = exc
            except LlmError as exc:
                progress.finish(index, "unavailable", str(exc))
                raise
            else:
                if resp.dropped and not resp.parsed.scenarios and not resp.parsed.not_applicable:
                    msg = f"all {len(resp.dropped)} generated item(s) failed schema validation"
                    progress.finish(index, "invalid", msg, raw_output=resp.raw_text)
                    last_error = LlmOutputInvalidError(msg, raw_text=resp.raw_text)
                    continue
                note = f"dropped {len(resp.dropped)} invalid item(s)" if resp.dropped else None
                progress.finish(index, "ok", note)
                return resp.parsed
        if last_error is not None:
            raise last_error
        return ScenarioBatchDraft()


def _build_gap_slices(
    package: AnalysisPackage,
    first_pass: ObjectivesArtifact,
    *,
    system_map: dict[str, Any] | None,
    api_catalog: dict[str, Any] | None,
) -> tuple[ScenarioSlice, ...]:
    """Collect uncovered operations, uncovered claims and missing/contested checks in one pass."""
    ops_slices = build_uncovered_ops_slices(
        package=package,
        system_map=system_map,
        api_catalog=api_catalog,
        covered_op_ids=_covered_operation_ids(first_pass.scenarios),
    )
    claim_slices = build_uncovered_claims_slices(
        package=package,
        uncovered_ids={item.claim_id for item in first_pass.uncovered_claims},
        system_map=system_map,
    )
    recheck_slices = _recheck_slices(package, first_pass, system_map)
    return (*ops_slices, *claim_slices, *recheck_slices)


def _covered_operation_ids(scenarios: Iterable[SecurityScenario]) -> set[str]:
    """Return operations bound by runnable scenarios that survived validation."""
    return {
        op_id
        for scenario in scenarios
        if scenario.api_binding is not None
        and scenario.api_binding.binding_status in {"bound", "partial"}
        for op_id in scenario.api_binding.operation_ids
    }


def _read_optional_json(ctx: StageContext, name: str) -> dict[str, Any] | None:
    try:
        raw = ctx.store.read_bytes(ctx.run_id, name)
    except RunNotFoundError:
        return None
    decoded = json.loads(raw)
    return decoded if isinstance(decoded, dict) else None


def _recheck_slices(
    package: AnalysisPackage, artifact: ObjectivesArtifact, system_map: dict[str, Any] | None
) -> tuple[ScenarioSlice, ...]:
    matrix = package.artifacts["matrix.json"]
    not_applicable = {c.sub_check for c in artifact.coverage if c.status == "not_applicable"}
    return (
        *build_contested_slices(
            package=package,
            contested=contested_claims(matrix, not_applicable),
            system_map=system_map,
        ),
        *build_contested_slices(
            package=package,
            contested=missing_check_targets(matrix, _missing_names(artifact)),
            system_map=system_map,
            kind="missing_check",
        ),
    )


def _missing_names(artifact: ObjectivesArtifact) -> set[str]:
    return {c.sub_check for c in artifact.coverage if c.status == "missing"}


_STATUS_LABELS = {"covered": "پوشش‌داده‌شده", "not_applicable": "نامرتبط", "missing": "خالی"}


def _render_report_md(artifact: ObjectivesArtifact) -> str:
    s = artifact.summary
    lines = [
        "# گزارش سناریوهای تست امنیتی (مرحله‌ی 7)",
        "",
        f"- **شناسه‌ی اجرا:** `{artifact.run_id}`",
        f"- **کل سناریوهای معتبر:** {s.scenarios_total} "
        f"(T08: {s.t08_access_ownership_exposure} · T09: {s.t09_workflow_business_logic})",
        f"- **پوشش 17 زیرمحور:** پوشش‌داده‌شده={s.sub_checks_covered} · "
        f"نامرتبط={s.sub_checks_not_applicable} · خالی={s.sub_checks_missing}",
        f"- **سناریوهای ردشده در اعتبارسنجی:** {s.dropped_total}",
        "",
        "## پوشش 5 دسته و 17 محور امنیتی",
        "",
        "| دسته | زیرمحور | وضعیت | تعداد |",
        "|---|---|---|---|",
    ]
    for row in artifact.coverage:
        label = CATEGORY_LABELS[row.category]
        status = _STATUS_LABELS[row.status]
        lines.append(f"| {label} | `{row.sub_check}` | {status} | {row.scenario_count} |")

    if artifact.scenarios:
        lines.extend(["", "## فهرست سناریوهای اولویت‌بندی‌شده", ""])
        for sc in artifact.scenarios:
            binding = sc.api_binding.binding_status if sc.api_binding else "abstract"
            lines.append(
                f"- **{sc.id}** [{sc.priority} / {sc.severity} / {binding}] "
                f"`{sc.sub_check}` — {sc.title} "
                f"(نقش: `{sc.actor_role}` · منبع: `{sc.target_resource}` · "
                f"بندها: {', '.join(sc.block_ids)})"
            )
    if artifact.uncovered_claims:
        lines.extend(
            [
                "",
                f"## ادعاهای ماتریس بدون سناریو ({s.claims_uncovered} از {s.claims_total})",
                "",
            ]
        )
        lines.extend(
            f"- `{item.claim_id}` — منبع `{item.resource_id}` · عمل `{item.action}` · "
            f"اثر `{item.effect}`"
            for item in artifact.uncovered_claims
        )
    if artifact.dropped_scenarios:
        lines.extend(["", "## سناریوهای ردشده در اعتبارسنجی (T10)", ""])
        lines.extend(
            f"- `{item.sub_check}` — {item.title}: `{item.reason}`"
            for item in artifact.dropped_scenarios
        )
    return "\n".join(lines) + "\n"
