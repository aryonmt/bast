"""Stage 10 (``s10_report``): ``summary.json`` and ``final_report.md`` built from run evidence.

When stage 9 (``findings.json``) has adjudicated executed scenarios, the gate verdict is
``PASS``, ``FAIL``, or ``INCONCLUSIVE`` backed by technical evidence. When no adjudication ran
(probes only or no target), the verdict remains ``not_assessed``.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from src.domain.run import StageResult
from src.kernel.errors import RunNotFoundError

if TYPE_CHECKING:
    from collections.abc import Callable

    from src.domain.request import RunRequest
    from src.domain.run import ArtifactRef
    from src.modules.stage import StageContext

SUMMARY_ARTIFACT = "summary.json"
REPORT_MD_ARTIFACT = "final_report.md"
PROBES_ARTIFACT = "probes.json"
FINDINGS_ARTIFACT = "findings.json"
STAGE_NAME = "s10_report"
NOT_ASSESSED = "not_assessed"
_HTTP_OK = 200
_HTTP_MULTIPLE_CHOICES = 300
NOTE = "no adjudication stage has run; probe counts are evidence, not a verdict"


class ReportStage:
    """Writes ``summary.json`` (and ``final_report.md`` when adjudicated findings exist)."""

    name = STAGE_NAME

    def __init__(self, redact: Callable[[object], object] | None = None) -> None:
        """Store an optional redactor applied before writing final summary and report files."""
        self._redact = redact or (lambda value: value)

    def run(self, _request: RunRequest, ctx: StageContext) -> StageResult:
        """Compile probe counts and optional stage-9 findings into the final report."""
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

        confirmed = [
            f
            for f in findings_doc.get("findings") or ()
            if isinstance(f, dict) and f.get("verdict") == "confirmed"
        ]
        summary = {
            "run_id": ctx.run_id,
            "verdict": verdict,
            "probes": counts,
            "findings_summary": findings_doc.get("summary") or {},
            "confirmed_findings": [_compact_confirmed(f) for f in confirmed],
            "note": f"adjudicated {len(confirmed)} confirmed finding(s); gate={verdict}",
        }
        json_ref: ArtifactRef = ctx.write_json(SUMMARY_ARTIFACT, self._redact(summary))
        md_text = str(self._redact(_render_final_report_md(ctx.run_id, verdict, findings_doc)))
        md_ref: ArtifactRef = ctx.write_text(REPORT_MD_ARTIFACT, md_text)
        return StageResult(
            stage=STAGE_NAME,
            artifacts=(json_ref, md_ref),
            summary={
                "probes": counts["total"],
                "verdict": verdict,
                "confirmed": len(confirmed),
            },
        )


def _compact_confirmed(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "scenario_id": item.get("scenario_id"),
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


def _render_final_report_md(run_id: str, verdict: str, findings_doc: dict[str, Any]) -> str:
    stats = findings_doc.get("summary") or {}
    findings = [f for f in findings_doc.get("findings") or () if isinstance(f, dict)]
    confirmed = [f for f in findings if f.get("verdict") == "confirmed"]
    suspected = [f for f in findings if f.get("verdict") == "suspected"]
    lines = [
        "# گزارش نهایی ارزیابی امنیتی (مرحله‌ی 10)",
        "",
        f"- **شناسه‌ی اجرا:** `{run_id}`",
        f"- **وضعیت نهایی گیت (Gate Verdict):** `{verdict}`",
        f"- **آسیب‌پذیری‌های قطعی (Confirmed):** {stats.get('confirmed', len(confirmed))}",
        f"- **موارد مشکوک (Suspected):** {stats.get('suspected', len(suspected))}",
        f"- **تاییدنشده / کنترل‌شده (Not Reproduced):** {stats.get('not_reproduced', 0)}",
        f"- **مثبت کاذب حذف‌شده (False Positive):** {stats.get('false_positive', 0)}",
        f"- **نامشخص / اجرا نشده:** {stats.get('inconclusive', 0)} / {stats.get('not_tested', 0)}",
    ]
    if confirmed:
        lines.extend(["", "## یافته‌های قطعی (Confirmed Findings)", ""])
        for item in confirmed:
            lines.extend(_render_confirmed_item(item))
    if suspected:
        lines.extend(["", "## موارد مشکوک نیازمند بررسی (Suspected)", ""])
        lines.extend(
            f"- **{item.get('scenario_id')}** (`{item.get('http_method')} "
            f"{item.get('http_path')}` -> `{item.get('http_status')}`): "
            f"{item.get('title')} - {item.get('evidence_summary')}"
            for item in suspected
        )
    return "\n".join(lines) + "\n"


def _render_confirmed_item(item: dict[str, Any]) -> list[str]:
    lines = [
        f"### {item.get('scenario_id')} [{item.get('severity')}] - {item.get('title')}",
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
    lines.append("")
    return lines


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
