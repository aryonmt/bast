"""Stage 10 (``s10_report``): ``summary.json`` and ``final_report.md`` built from run evidence.

When stage 9 (``findings.json``) has adjudicated executed scenarios, the gate verdict is
``PASS``, ``FAIL``, or ``INCONCLUSIVE`` backed by technical evidence, accompanied by a
CI/CD ``exit_code``, stable ``finding_signature`` hashes, BA block quotes, and coverage metrics.
When no adjudication ran (probes only or no target), the verdict remains ``not_assessed``.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any

from src.domain.run import StageResult
from src.kernel.errors import RunNotFoundError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from src.domain.request import RunRequest
    from src.domain.run import ArtifactRef
    from src.modules.stage import StageContext

SUMMARY_ARTIFACT = "summary.json"
REPORT_MD_ARTIFACT = "final_report.md"
PROBES_ARTIFACT = "probes.json"
FINDINGS_ARTIFACT = "findings.json"
OBJECTIVES_ARTIFACT = "objectives.json"
BLOCKS_ARTIFACT = "blocks.json"
SYSTEM_MAP_ARTIFACT = "system_map.json"
STAGE_NAME = "s10_report"
NOT_ASSESSED = "not_assessed"
_HTTP_OK = 200
_HTTP_MULTIPLE_CHOICES = 300
_BLOCK_QUOTE_CAP = 240
_SIGNATURE_LEN = 12
NOTE = "no adjudication stage has run; probe counts are evidence, not a verdict"
PASS_DISCLAIMER = (
    "PASS یعنی در محدوده‌ی تست‌شده آسیب‌پذیری تأییدشده‌ای دیده نشد، "  # noqa: S105
    "نه تضمین امنیت کامل."
)
_EXIT_CODES: dict[str, int] = {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}


class ReportStage:
    """Writes ``summary.json`` (and ``final_report.md`` when adjudicated findings exist)."""

    name = STAGE_NAME

    def __init__(self, redact: Callable[[object], object] | None = None) -> None:
        """Store an optional redactor applied before writing final summary and report files."""
        self._redact = redact or (lambda value: value)

    def run(self, _request: RunRequest, ctx: StageContext) -> StageResult:
        """Compile probe counts, stage-9 findings, BA blocks, and coverage into final reports."""
        counts = _probe_counts(ctx)
        findings_doc = _read_optional_json(ctx, FINDINGS_ARTIFACT)
        verdict = str((findings_doc or {}).get("verdict") or NOT_ASSESSED)
        if not findings_doc or verdict == NOT_ASSESSED:
            summary: dict[str, Any] = {
                "run_id": ctx.run_id,
                "verdict": NOT_ASSESSED,
                "probes": counts,
                "note": NOTE,
            }
            artifact: ArtifactRef = ctx.write_json(SUMMARY_ARTIFACT, self._redact(summary))
            return StageResult(
                stage=STAGE_NAME,
                artifacts=(artifact,),
                summary={"probes": counts["total"], "verdict": NOT_ASSESSED},
            )

        objectives_doc = _read_optional_json(ctx, OBJECTIVES_ARTIFACT)
        blocks_doc = _read_optional_json(ctx, BLOCKS_ARTIFACT)
        system_map_doc = _read_optional_json(ctx, SYSTEM_MAP_ARTIFACT)
        block_texts = _index_block_texts(blocks_doc)

        confirmed = [
            f
            for f in findings_doc.get("findings") or ()
            if isinstance(f, dict) and f.get("verdict") == "confirmed"
        ]
        compact_confirmed = [_compact_confirmed(f) for f in confirmed]
        unique_signatures = len({str(item["finding_signature"]) for item in compact_confirmed})
        exit_code = _EXIT_CODES.get(verdict)
        coverage = _build_coverage(findings_doc, objectives_doc, system_map_doc)

        summary = {
            "run_id": ctx.run_id,
            "verdict": verdict,
            "exit_code": exit_code,
            "probes": counts,
            "findings_summary": findings_doc.get("summary") or {},
            "unique_confirmed": unique_signatures,
            "coverage": coverage,
            "confirmed_findings": compact_confirmed,
            "warnings": findings_doc.get("warnings") or [],
            "note": (
                f"adjudicated {len(confirmed)} confirmed finding(s) "
                f"({unique_signatures} unique); gate={verdict}"
            ),
        }
        ctx.log(
            STAGE_NAME,
            (
                f"گزارش نهایی آماده شد: Gate={verdict} (exit_code={exit_code}) | "
                f"{unique_signatures} آسیب‌پذیری یکتا."
            ),
            level="warn" if verdict == "FAIL" else "done",
        )
        json_ref: ArtifactRef = ctx.write_json(SUMMARY_ARTIFACT, self._redact(summary))
        md_text = str(
            self._redact(
                _render_final_report_md(
                    ctx.run_id,
                    verdict,
                    exit_code=exit_code,
                    findings_doc=findings_doc,
                    block_texts=block_texts,
                    coverage=coverage,
                )
            )
        )
        md_ref: ArtifactRef = ctx.write_text(REPORT_MD_ARTIFACT, md_text)
        return StageResult(
            stage=STAGE_NAME,
            artifacts=(json_ref, md_ref),
            summary={
                "probes": counts["total"],
                "verdict": verdict,
                "exit_code": exit_code,
                "confirmed": len(confirmed),
                "unique_confirmed": unique_signatures,
            },
        )


def compute_finding_signature(item: Mapping[str, Any]) -> str:
    """Compute a stable hash signature for cross-run comparison and overlap grouping."""
    raw = "|".join(
        [
            str(item.get("category") or "").strip().upper(),
            str(item.get("http_method") or "").strip().upper(),
            str(item.get("http_path") or "").strip(),
            str(item.get("actor_account") or "").strip().lower(),
        ]
    )
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:_SIGNATURE_LEN]
    return f"F-{digest}"


def _compact_confirmed(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "scenario_id": item.get("scenario_id"),
        "finding_signature": compute_finding_signature(item),
        "title": item.get("title"),
        "severity": item.get("severity"),
        "category": item.get("category"),
        "sub_check": item.get("sub_check"),
        "actor_account": item.get("actor_account"),
        "victim_account": item.get("victim_account"),
        "http": (
            f"{item.get('http_method', '')} {item.get('http_path', '')} ({item.get('http_status')})"
        ),
        "evidence_summary": item.get("evidence_summary"),
        "remediation": item.get("remediation"),
        "claim_refs": item.get("claim_refs") or [],
        "block_ids": item.get("block_ids") or [],
    }


def _build_coverage(
    findings_doc: Mapping[str, Any],
    objectives_doc: Mapping[str, Any] | None,
    system_map_doc: Mapping[str, Any] | None,
) -> dict[str, Any]:
    obj_summary = (objectives_doc or {}).get("summary")
    obj_stats = obj_summary if isinstance(obj_summary, dict) else {}
    smap_summary = (system_map_doc or {}).get("summary")
    smap_stats = smap_summary if isinstance(smap_summary, dict) else {}
    all_findings = [f for f in findings_doc.get("findings") or () if isinstance(f, dict)]
    blocked_ids = [
        str(f.get("scenario_id"))
        for f in all_findings
        if f.get("reason") == "blocked_by_safety" and f.get("scenario_id")
    ]
    unmapped_ids = [
        str(f.get("scenario_id"))
        for f in all_findings
        if str(f.get("reason") or "").startswith("binding:unmapped") and f.get("scenario_id")
    ]
    return {
        "sub_checks_covered": obj_stats.get("sub_checks_covered"),
        "sub_checks_not_applicable": obj_stats.get("sub_checks_not_applicable"),
        "sub_checks_missing": obj_stats.get("sub_checks_missing"),
        "claims_total": obj_stats.get("claims_total"),
        "claims_uncovered": obj_stats.get("claims_uncovered"),
        "bound_to_api": obj_stats.get("bound_to_api"),
        "policy_blocked": obj_stats.get("policy_blocked"),
        "dropped_scenarios": obj_stats.get("dropped_total"),
        "operations_unmapped": smap_stats.get("operations_unmapped"),
        "roles_unmapped": smap_stats.get("roles_unmapped"),
        "blocked_by_safety_scenarios": blocked_ids,
        "unmapped_scenarios": unmapped_ids,
    }


def _render_final_report_md(
    run_id: str,
    verdict: str,
    *,
    exit_code: int | None,
    findings_doc: dict[str, Any],
    block_texts: Mapping[str, str],
    coverage: Mapping[str, Any],
) -> str:
    stats = findings_doc.get("summary") or {}
    findings = [f for f in findings_doc.get("findings") or () if isinstance(f, dict)]
    confirmed = [f for f in findings if f.get("verdict") == "confirmed"]
    suspected = [f for f in findings if f.get("verdict") == "suspected"]
    unique_signatures = len({compute_finding_signature(item) for item in confirmed})
    lines = [
        "# گزارش نهایی ارزیابی امنیتی (مرحله‌ی 10)",
        "",
        f"- **شناسه‌ی اجرا:** `{run_id}`",
        f"- **وضعیت نهایی گیت (Gate Verdict):** `{verdict}`",
        f"- **کد خروج CI/CD (`exit_code`):** `{exit_code}`",
        (
            f"- **آسیب‌پذیری‌های قطعی (Confirmed):** "
            f"{stats.get('confirmed', len(confirmed))} ({unique_signatures} امضای یکتا)"
        ),
        f"- **موارد مشکوک (Suspected):** {stats.get('suspected', len(suspected))}",
        f"- **تاییدنشده / کنترل‌شده (Not Reproduced):** {stats.get('not_reproduced', 0)}",
        f"- **مثبت کاذب حذف‌شده (False Positive):** {stats.get('false_positive', 0)}",
        f"- **نامشخص / اجرا نشده:** {stats.get('inconclusive', 0)} / {stats.get('not_tested', 0)}",
    ]
    if verdict == "PASS":
        lines.extend(["", f"> {PASS_DISCLAIMER}"])
    if confirmed:
        lines.extend(["", "## یافته‌های قطعی (Confirmed Findings)", ""])
        seen_sigs: set[str] = set()
        for item in confirmed:
            sig = compute_finding_signature(item)
            is_duplicate = sig in seen_sigs
            seen_sigs.add(sig)
            lines.extend(_render_confirmed_item(item, sig, block_texts, is_duplicate=is_duplicate))
    if suspected:
        lines.extend(["", "## موارد مشکوک نیازمند بررسی (Suspected)", ""])
        lines.extend(
            f"- **{item.get('scenario_id')}** (`{item.get('http_method')} "
            f"{item.get('http_path')}` -> `{item.get('http_status')}`): "
            f"{item.get('title')} - {item.get('evidence_summary')}"
            for item in suspected
        )
    cov_lines = _render_coverage_md(coverage)
    if cov_lines:
        lines.extend(["", "## گزارش پوشش و محدودیتها (Coverage)", "", *cov_lines])
    return "\n".join(lines) + "\n"


def _render_confirmed_item(
    item: dict[str, Any],
    signature: str,
    block_texts: Mapping[str, str],
    *,
    is_duplicate: bool,
) -> list[str]:
    dup_note = " (هم‌پوشان با امضای قبلی)" if is_duplicate else ""
    lines = [
        f"### {item.get('scenario_id')} [{item.get('severity')}] - {item.get('title')}",
        f"- **امضای پایدار (`finding_signature`):** `{signature}`{dup_note}",
        f"- **دسته / زیرمحور:** `{item.get('category')}/{item.get('sub_check')}`",
        f"- **حساب مهاجم:** `{item.get('actor_account')}`",
    ]
    if item.get("victim_account"):
        lines.append(f"- **حساب هدف (Victim):** `{item.get('victim_account')}`")
    lines.extend(
        [
            (
                f"- **درخواست:** `{item.get('http_method')} "
                f"{item.get('http_path')}` -> `HTTP {item.get('http_status')}`"
            ),
            f"- **شاهد فنی:** {item.get('evidence_summary')}",
            f"- **پیشنهاد اصلاح:** {item.get('remediation')}",
        ]
    )
    claims = [str(c) for c in item.get("claim_refs") or () if c]
    blocks = [str(b) for b in item.get("block_ids") or () if b]
    if claims or blocks:
        refs = ", ".join([*claims, *blocks])
        lines.append(f"- **ارجاع سند BA:** `{refs}`")
    for block_id in blocks:
        text = block_texts.get(block_id)
        if text:
            lines.append(f"  - متن بند `{block_id}`: «{_truncate(text, _BLOCK_QUOTE_CAP)}»")
    lines.append("")
    return lines


def _render_coverage_md(coverage: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    if coverage.get("sub_checks_covered") is not None:
        lines.append(
            f"- **زیرمحورهای امنیتی (از 17):** {coverage.get('sub_checks_covered')} پوشش‌داده‌شده، "
            f"{coverage.get('sub_checks_not_applicable', 0)} غیرقابل‌اعمال، "
            f"{coverage.get('sub_checks_missing', 0)} پوشش‌داده‌نشده"
        )
    if coverage.get("claims_total") is not None:
        lines.append(
            f"- **قواعد ماتریس:** {coverage.get('claims_total')} کل "
            f"({coverage.get('claims_uncovered', 0)} پوشش‌داده‌نشده)"
        )
    if coverage.get("operations_unmapped") is not None:
        lines.append(
            f"- **نگاشت API / نقش:** {coverage.get('operations_unmapped')} عملیات مپ‌نشده، "
            f"{coverage.get('roles_unmapped', 0)} نقش مپ‌نشده"
        )
    blocked = coverage.get("blocked_by_safety_scenarios") or []
    if blocked:
        lines.append(f"- **تست‌های مسدودشده با سیاست ایمنی:** `{', '.join(blocked)}`")
    unmapped = coverage.get("unmapped_scenarios") or []
    if unmapped:
        lines.append(f"- **سناریوهای بدون نگاشت API:** `{', '.join(unmapped)}`")
    return lines


def _index_block_texts(blocks_doc: Mapping[str, Any] | None) -> dict[str, str]:
    raw_blocks = (blocks_doc or {}).get("blocks")
    if not isinstance(raw_blocks, list):
        return {}
    return {
        str(b["id"]): str(b.get("text") or "").strip()
        for b in raw_blocks
        if isinstance(b, dict) and isinstance(b.get("id"), str) and b["id"]
    }


def _truncate(text: str, limit: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return f"{cleaned[:limit]}..."


def _read_optional_json(ctx: StageContext, name: str) -> dict[str, Any] | None:
    try:
        raw = ctx.store.read_text(ctx.run_id, name)
    except RunNotFoundError:
        return None
    decoded = json.loads(raw)
    return decoded if isinstance(decoded, dict) else None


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
