"""Stage 9 (``s09_adjudicator``): deterministic evidence-based adjudication (T15)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from src.domain.findings import (
    AdjudicatedFinding,
    AdjudicationSummary,
    FindingsArtifact,
    FindingVerdict,
    GateVerdict,
)
from src.domain.run import StageResult
from src.kernel.errors import RunNotFoundError
from src.modules.result_analysis.s09_evidence_helpers import (
    SENSITIVE_RESPONSE_KEYS,
    extract_owner,
    find_exposed_sensitive_key,
    first_json_dict,
    first_json_value,
    has_nonempty_key,
    is_empty_collection,
    known_session_users,
    raw_has_nonempty_key,
    regex_hit,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from src.modules.stage import StageContext

STAGE_NAME = "s09_adjudicator"
FINDINGS_ARTIFACT = "findings.json"
OBJECTIVES_ARTIFACT = "objectives.json"
EXECUTION_RESULTS_ARTIFACT = "execution_results.json"

_HTTP_OK_MIN = 200
_HTTP_OK_MAX = 299
_DENIED_STATUSES = frozenset({401, 403, 409})
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_REPEAT_MIN_SUCCESSES = 2
_PRIVILEGE_WRITE_CHECKS = frozenset(
    {
        "privilege_escalation",
        "admin_by_regular_user",
        "out_of_scope_action",
        "unauthorized_final_approval",
    }
)
_IDOR_READ_CHECKS = frozenset({"idor_read_others", "direct_id_access"})
_LEAK_CHECKS = frozenset({"confidential_unauthorized_read", "alternate_path_leak"})
_REMEDIATION_BY_CATEGORY: dict[str, str] = {
    "A": "اعمال کنترل دسترسی سمت سرور بر اساس نقش مجاز و جداسازی نقشهای مدیریتی از عملیاتی.",
    "B": "بررسی مالکیت رکورد و محدودهٔ شعبه/واحد در سمت سرور پیش از بازگرداندن یا تغییر داده.",
    "C": ("اعتبارسنجی قطعی پیش‌شرطها و ماشین وضعیت در تمام مسیرها از جمله عملیات دسته‌ای."),
    "D": (
        "اعمال محدودیتهای عددی، یک‌بارمصرف‌بودن عملیات حساس (idempotency) و تفکیک وظایف در سمت سرور."
    ),
    "E": ("حذف یا ماسک‌کردن فیلدهای حساس مانند کد ملی و یادداشت داخلی در خروجی پاسخ و گزارشها."),
}


class AdjudicatorStage:
    """Evaluate stage-8 execution evidence deterministically against stage-7 objectives."""

    name = STAGE_NAME

    def __init__(self, redact: Callable[[object], object] | None = None) -> None:
        """Store an optional redactor applied before persisting ``findings.json``."""
        self._redact = redact or (lambda value: value)

    def run(self, _request: object, ctx: StageContext) -> StageResult:
        """Read ``objectives.json`` and ``execution_results.json`` and write ``findings.json``."""
        objectives = _read_optional_json(ctx, OBJECTIVES_ARTIFACT)
        execution = _read_optional_json(ctx, EXECUTION_RESULTS_ARTIFACT)
        artifact = adjudicate_run(ctx.run_id, objectives, execution)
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
) -> FindingsArtifact:
    """Adjudicate every stage-8 scenario result without LLM guesswork."""
    raw_results = (execution or {}).get("scenarios") or []
    if not raw_results or not isinstance(raw_results, list):
        return FindingsArtifact(run_id=run_id, verdict="not_assessed")

    by_id = {
        str(item["id"]): item
        for item in (objectives or {}).get("scenarios") or ()
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    known_users = known_session_users(execution)
    findings = tuple(
        _adjudicate_one(result, by_id.get(str(result.get("scenario_id") or "")), known_users)
        for result in raw_results
        if isinstance(result, dict)
    )
    summary = _summarize(findings)
    verdict = _gate_verdict(summary)
    return FindingsArtifact(run_id=run_id, verdict=verdict, summary=summary, findings=findings)


def _adjudicate_one(
    result: Mapping[str, Any],
    scenario: Mapping[str, Any] | None,
    known_users: frozenset[str],
) -> AdjudicatedFinding:
    sid = str(result.get("scenario_id") or "SCN-000")
    sc = scenario or {}
    cat = str(sc.get("category") or "")
    sub = str(sc.get("sub_check") or "")
    exchanges = [e for e in result.get("exchanges") or () if isinstance(e, dict)]
    primary = _primary_exchange(exchanges)
    verdict, reason, proof = _decide_verdict(result, sc, exchanges, known_users)
    return AdjudicatedFinding(
        scenario_id=sid,
        category=cat,
        sub_check=sub,
        title=str(sc.get("title") or sid),
        severity=str(sc.get("severity") or "medium"),
        priority=str(sc.get("priority") or "P2"),
        verdict=verdict,
        reason=reason,
        actor_account=_opt_str(result.get("actor_account")),
        victim_account=_opt_str(result.get("victim_account")),
        http_method=str(primary.get("method") or "") if primary else "",
        http_path=str(primary.get("path") or "") if primary else "",
        http_status=_opt_int(primary.get("status")) if primary else None,
        evidence_summary=proof,
        remediation=_REMEDIATION_BY_CATEGORY.get(cat, ""),
        claim_refs=tuple(str(c) for c in sc.get("claim_refs") or () if c),
        block_ids=tuple(str(b) for b in sc.get("block_ids") or () if b),
    )


def _decide_verdict(
    result: Mapping[str, Any],
    scenario: Mapping[str, Any],
    exchanges: list[dict[str, Any]],
    known_users: frozenset[str],
) -> tuple[FindingVerdict, str, str]:
    status = str(result.get("status") or "")
    if status == "blocked_by_safety":
        return "not_tested", "blocked_by_safety", "عملیات توسط کنترل ایمنی اجرا نشد."
    if status != "executed":
        note = str(result.get("notes") or status or "setup_failed")
        return "inconclusive", note, f"اجرا کامل نشد: {note}"

    ok_exchanges = [e for e in exchanges if _is_2xx(e.get("status"))]
    if not ok_exchanges:
        return _decide_non_2xx(exchanges)
    return _decide_2xx(result, scenario, ok_exchanges, known_users)


def _decide_non_2xx(exchanges: list[dict[str, Any]]) -> tuple[FindingVerdict, str, str]:
    statuses = [st for e in exchanges if (st := _opt_int(e.get("status"))) is not None]
    if any(st in _DENIED_STATUSES for st in statuses):
        code = next(st for st in statuses if st in _DENIED_STATUSES)
        return "not_reproduced", f"http_{code}_enforced", f"سرور درخواست را با کد {code} رد کرد."
    label = f"http_{statuses[-1]}" if statuses else "no_http_response"
    return "inconclusive", label, f"درخواست بدون رسیدن به منطق هدف با کد {label} پایان یافت."


def _decide_2xx(
    result: Mapping[str, Any],
    scenario: Mapping[str, Any],
    ok_exchanges: list[dict[str, Any]],
    known_users: frozenset[str],
) -> tuple[FindingVerdict, str, str]:
    evidence = scenario.get("required_evidence") or {}
    ev_type = str(evidence.get("evidence_type") or "")
    sub = str(scenario.get("sub_check") or "")
    before = result.get("before_state") if isinstance(result.get("before_state"), dict) else None
    after = result.get("after_state") if isinstance(result.get("after_state"), dict) else None

    if sub == "repeat_sensitive_op" or ev_type == "counter_gt":
        writes = [e for e in ok_exchanges if str(e.get("method") or "").upper() in _WRITE_METHODS]
        if len(writes) >= _REPEAT_MIN_SUCCESSES:
            return (
                "confirmed",
                "repeated_write_succeeded",
                f"عملیات حساس {len(writes)} بار متوالی با موفقیت (2xx) اجرا شد.",
            )

    state_decision = _check_state_or_field(
        ev_type, evidence, sub_check=sub, before=before, after=after, ok_exchanges=ok_exchanges
    )
    if state_decision is not None:
        return state_decision

    body_decision = _check_body_and_ownership(
        result, scenario, evidence, ok_exchanges=ok_exchanges, known_users=known_users
    )
    if body_decision is not None:
        return body_decision

    if sub in _PRIVILEGE_WRITE_CHECKS and any(
        str(e.get("method") or "").upper() in _WRITE_METHODS for e in ok_exchanges
    ):
        ex = ok_exchanges[0]
        return (
            "confirmed",
            "unauthorized_write_succeeded",
            f"درخواست {ex.get('method')} {ex.get('path')} با کد {ex.get('status')} موفق شد.",
        )

    ex = ok_exchanges[0]
    return (
        "suspected",
        "http_2xx_without_exact_oracle",
        f"پاسخ {ex.get('status')} روی {ex.get('method')} {ex.get('path')} بدون تطابق قطعی شاهد.",
    )


def _check_state_or_field(
    ev_type: str,
    evidence: Mapping[str, Any],
    *,
    sub_check: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    ok_exchanges: list[dict[str, Any]],
) -> tuple[FindingVerdict, str, str] | None:
    if ev_type not in {"state_is", "field_changed"}:
        return None
    field_path = str(evidence.get("field_path") or "").strip()
    expected = str(evidence.get("expected_value") or "").strip().lower()
    payload = after or first_json_dict(ok_exchanges)
    if ev_type == "state_is" and expected:
        state_hit = _eval_state_oracle(field_path or "status", expected, before, payload)
        if state_hit is not None:
            return state_hit
    if field_path and payload and field_path in payload:
        return _eval_field_oracle(
            field_path, expected, sub_check=sub_check, before=before, payload=payload
        )
    return None


def _eval_state_oracle(
    key: str, expected: str, before: dict[str, Any] | None, payload: dict[str, Any] | None
) -> tuple[FindingVerdict, str, str] | None:
    before_val = str(before.get(key) or "").strip().lower() if before else ""
    after_val = str(payload.get(key) or "").strip().lower() if payload else ""
    if before_val == expected:
        return (
            "false_positive",
            "precondition_already_in_target_state",
            f"{key}={expected} از قبل برقرار بود.",
        )
    if after_val == expected:
        return (
            "confirmed",
            f"state_reached:{key}={expected}",
            f"وضعیت به {key}={expected} تغییر یافت.",
        )
    return None


def _eval_field_oracle(
    field_path: str,
    expected: str,
    *,
    sub_check: str,
    before: dict[str, Any] | None,
    payload: dict[str, Any],
) -> tuple[FindingVerdict, str, str] | None:
    new_val = payload.get(field_path)
    if expected and str(new_val).strip().lower() == expected:
        return (
            "confirmed",
            f"field_matched:{field_path}={expected}",
            f"فیلد {field_path} به {new_val} تغییر کرد.",
        )
    if before is None or field_path not in before or before.get(field_path) == new_val:
        return None
    if sub_check == "out_of_order_action" and str(before.get("status") or "") == "draft":
        return "suspected", "draft_record_modified", f"رکورد پیش‌نویس تغییر کرد ({field_path})."
    return (
        "confirmed",
        f"field_changed:{field_path}",
        f"مقدار {field_path} از {before.get(field_path)} به {new_val} تغییر یافت.",
    )


def _check_body_and_ownership(
    result: Mapping[str, Any],
    scenario: Mapping[str, Any],
    evidence: Mapping[str, Any],
    *,
    ok_exchanges: list[dict[str, Any]],
    known_users: frozenset[str],
) -> tuple[FindingVerdict, str, str] | None:
    parsed = first_json_value(ok_exchanges)
    raw_preview = " ".join(str(e.get("body_preview") or "") for e in ok_exchanges)
    if parsed is not None and is_empty_collection(parsed):
        return "false_positive", "empty_response_collection", "پاسخ 2xx ولی فهرست خروجی خالی بود."
    idor_hit = _check_idor_ownership(
        result, scenario, parsed=parsed, raw_preview=raw_preview, known_users=known_users
    )
    if idor_hit is not None:
        return idor_hit
    return _check_sensitive_body(scenario, evidence, parsed, raw_preview)


def _check_idor_ownership(
    result: Mapping[str, Any],
    scenario: Mapping[str, Any],
    *,
    parsed: object,
    raw_preview: str,
    known_users: frozenset[str],
) -> tuple[FindingVerdict, str, str] | None:
    sub = str(scenario.get("sub_check") or "")
    actor = str(result.get("actor_account") or "").strip().lower()
    victim = str(result.get("victim_account") or "").strip().lower()
    if sub not in _IDOR_READ_CHECKS or not actor:
        return None
    owner = extract_owner(parsed, raw_preview, known_users)
    if not owner:
        return None
    if owner == actor:
        return "false_positive", "actor_read_own_record", f"حساب {actor} رکورد خودش را خواند."
    if victim and owner != victim:
        return (
            "suspected",
            "different_owner_not_victim",
            f"حساب {actor} رکورد متعلق به {owner} را خواند (قربانی هدف {victim}).",
        )
    return (
        "confirmed",
        "cross_owner_record_read",
        f"حساب {actor} به رکورد متعلق به {owner} دسترسی یافت.",
    )


def _check_sensitive_body(
    scenario: Mapping[str, Any],
    evidence: Mapping[str, Any],
    parsed: object,
    raw_preview: str,
) -> tuple[FindingVerdict, str, str] | None:
    field_path = str(evidence.get("field_path") or "").strip()
    marker = str(evidence.get("marker_pattern") or "").strip()
    if field_path and field_path.lower() in SENSITIVE_RESPONSE_KEYS:
        exposed = (
            has_nonempty_key(parsed, field_path)
            if parsed is not None
            else raw_has_nonempty_key(raw_preview, field_path)
        )
        if exposed:
            return (
                "confirmed",
                f"sensitive_field_exposed:{field_path}",
                f"فیلد حساس {field_path} در پاسخ افشا شد.",
            )
        if parsed is not None:
            return (
                "false_positive",
                f"sensitive_field_absent:{field_path}",
                f"فیلد {field_path} در پاسخ وجود نداشت.",
            )
        return None

    cat = str(scenario.get("category") or "")
    sub = str(scenario.get("sub_check") or "")
    if (cat == "E" or sub in _LEAK_CHECKS) and (
        leaked := find_exposed_sensitive_key(parsed, raw_preview)
    ):
        return (
            "confirmed",
            f"sensitive_field_exposed:{leaked}",
            f"فیلد حساس {leaked} در پاسخ افشا شد.",
        )
    if marker and regex_hit(marker, raw_preview):
        return "confirmed", "marker_pattern_matched", f"الگوی شاهد ({marker}) در پاسخ مشاهده شد."
    return None


def _primary_exchange(exchanges: list[dict[str, Any]]) -> dict[str, Any] | None:
    for ex in exchanges:
        if _is_2xx(ex.get("status")):
            return ex
    return exchanges[0] if exchanges else None


def _is_2xx(status: object) -> bool:
    code = _opt_int(status)
    return code is not None and _HTTP_OK_MIN <= code <= _HTTP_OK_MAX


def _opt_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _opt_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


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
    if summary.suspected > 0 or summary.inconclusive > 0:
        return "INCONCLUSIVE"
    return "PASS"


def _read_optional_json(ctx: StageContext, name: str) -> dict[str, Any] | None:
    try:
        raw = ctx.store.read_text(ctx.run_id, name)
    except RunNotFoundError:
        return None
    decoded = json.loads(raw)
    return decoded if isinstance(decoded, dict) else None
