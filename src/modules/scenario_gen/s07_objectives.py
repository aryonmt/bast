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
)
from src.kernel.errors import RunNotFoundError
from src.modules.doc_analysis.analysis_package import load_package
from src.modules.doc_analysis.call_progress import CallProgress
from src.modules.scenario_gen.s06_system_map import CATALOG_ARTIFACT, SYSTEM_MAP_ARTIFACT
from src.modules.scenario_gen.scenario_binding import symbol_alias_map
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
from src.ports.llm_provider import (
    LlmError,
    LlmOutputInvalidError,
    LlmProvider,
    LlmRequest,
    LlmUnavailableError,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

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
        progress = CallProgress(
            ctx.store, ctx.run_id, lambda text: str(self._redact(text)), preserve_existing=True
        )
        all_drafts, all_na, failed_slices, last_unavailable = self._run_slices(slices, progress)
        if slices and len(failed_slices) == len(slices) and last_unavailable is not None:
            raise last_unavailable

        covered_ops = _collect_covered_ops(all_drafts, system_map, package)
        gap_slices = build_uncovered_ops_slices(
            package=package,
            system_map=system_map,
            api_catalog=api_catalog,
            covered_op_ids=covered_ops,
        )
        if gap_slices:
            gap_drafts, gap_na, gap_failed, _ = self._run_slices(gap_slices, progress)
            all_drafts.extend(gap_drafts)
            all_na.extend(gap_na)
            failed_slices.extend(gap_failed)

        artifact = validate_and_prioritize_scenarios(
            package=package,
            drafts=all_drafts,
            not_applicable=all_na,
            system_map=system_map,
            api_catalog=api_catalog,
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
            "confirmed_eligible": artifact.summary.confirmed_eligible,
            "dropped": artifact.summary.dropped_total,
            "sub_checks_covered": artifact.summary.sub_checks_covered,
        }
        if failed_slices:
            summary["failed_slices"] = len(failed_slices)
        return StageResult(stage=STAGE_NAME, artifacts=(json_ref, report_ref), summary=summary)

    def _run_slices(
        self,
        slices: Sequence[ScenarioSlice],
        progress: CallProgress,
    ) -> tuple[
        list[ScenarioDraft],
        list[NotApplicableItem],
        list[str],
        LlmUnavailableError | None,
    ]:
        drafts: list[ScenarioDraft] = []
        not_applicable: list[NotApplicableItem] = []
        failed: list[str] = []
        last_unavailable: LlmUnavailableError | None = None
        for slice_item in slices:
            try:
                batch = self._generate_slice(slice_item, progress)
            except LlmUnavailableError as exc:
                failed.append(slice_item.slice_id)
                last_unavailable = exc
                continue
            drafts.extend(batch.scenarios)
            not_applicable.extend(batch.not_applicable)
        return drafts, not_applicable, failed, last_unavailable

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
                progress.finish(index, "ok")
                return resp.parsed
        if last_error is not None:
            raise last_error
        return ScenarioBatchDraft()


def _collect_covered_ops(
    drafts: Sequence[ScenarioDraft],
    system_map: Mapping[str, Any] | None,
    package: AnalysisPackage,
) -> set[str]:
    if not system_map or system_map.get("skipped"):
        return set()
    ops_by_key: dict[tuple[str, str], list[str]] = {}
    for item in system_map.get("operation_mappings", ()):
        if isinstance(item, dict):
            res_id, action, op_ids = (
                item.get("resource_id"),
                item.get("action"),
                item.get("operation_ids"),
            )
            if isinstance(res_id, str) and isinstance(action, str) and isinstance(op_ids, list):
                ops_by_key[(res_id, action)] = [str(o) for o in op_ids if o]
    entity_aliases = symbol_alias_map(package.artifacts["model.json"].get("entities"))
    covered: set[str] = set()
    for draft in drafts:
        covered.update(o for o in draft.suggested_operation_ids if o)
        canon_res = entity_aliases.get(
            draft.target_resource.strip().lower(), draft.target_resource.strip()
        )
        covered.update(ops_by_key.get((canon_res, draft.target_action.strip()), ()))
    return covered


def _read_optional_json(ctx: StageContext, name: str) -> dict[str, Any] | None:
    try:
        raw = ctx.store.read_bytes(ctx.run_id, name)
    except RunNotFoundError:
        return None
    decoded = json.loads(raw)
    return decoded if isinstance(decoded, dict) else None


def _render_report_md(artifact: ObjectivesArtifact) -> str:
    s = artifact.summary
    lines = [
        "# گزارش سناریوهای تست امنیتی (مرحله‌ی 7)",
        "",
        f"- **شناسه‌ی اجرا:** `{artifact.run_id}`",
        f"- **کل سناریوهای معتبر:** {s.scenarios_total} "
        f"(T08: {s.t08_access_ownership_exposure} · T09: {s.t09_workflow_business_logic})",
        f"- **سقف حکم:** Confirmed={s.confirmed_eligible} · Potential={s.potential_only}",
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
        lines.append(f"| {label} | `{row.sub_check}` | {row.status} | {row.scenario_count} |")

    if artifact.scenarios:
        lines.extend(["", "## فهرست سناریوهای اولویت‌بندی‌شده", ""])
        for sc in artifact.scenarios:
            binding = sc.api_binding.binding_status if sc.api_binding else "abstract"
            lines.append(
                f"- **{sc.id}** [{sc.priority} / {sc.severity} / {sc.verdict_cap} / {binding}] "
                f"`{sc.sub_check}` — {sc.title} "
                f"(نقش: `{sc.actor_role}` · منبع: `{sc.target_resource}` · "
                f"بندها: {', '.join(sc.block_ids)})"
            )
    if artifact.dropped_scenarios:
        lines.extend(["", "## سناریوهای ردشده در اعتبارسنجی (T10)", ""])
        lines.extend(
            f"- `{item.sub_check}` — {item.title}: `{item.reason}`"
            for item in artifact.dropped_scenarios
        )
    return "\n".join(lines) + "\n"
