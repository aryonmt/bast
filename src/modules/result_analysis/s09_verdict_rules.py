"""Stage 9 verdict rules: map one observed exchange to a finding verdict (T15)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.modules.result_analysis.s09_evidence_helpers import (
    SENSITIVE_RESPONSE_KEYS,
    eval_repeat_write_oracle,
    eval_state_oracle,
    extract_owner,
    find_exposed_sensitive_key,
    first_json_dict,
    first_json_value,
    hits_known_world_record,
    is_empty_collection,
    regex_hit,
    sensitive_key_status,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from src.domain.findings import FindingVerdict


_HTTP_OK_MIN = 200
_HTTP_OK_MAX = 299
_AUTH_DENIED_STATUSES = frozenset({401, 403})
_WORKFLOW_CATEGORIES = frozenset({"C", "D"})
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


def decide_verdict(
    result: Mapping[str, Any],
    scenario: Mapping[str, Any],
    exchanges: list[dict[str, Any]],
    known_users: frozenset[str],
    *,
    known_ids: frozenset[str] = frozenset(),
) -> tuple[FindingVerdict, str, str]:
    """Return the verdict, its reason code and a Persian explanation for one result."""
    status = str(result.get("status") or "")
    if status == "blocked_by_safety":
        return "not_tested", "blocked_by_safety", "عملیات توسط کنترل ایمنی اجرا نشد."
    if status != "executed":
        note = str(result.get("notes") or status or "setup_failed")
        return "inconclusive", note, f"اجرا کامل نشد: {note}"

    ok_exchanges = [e for e in exchanges if _is_2xx(e.get("status"))]
    if not ok_exchanges:
        return _decide_non_2xx(exchanges, str(scenario.get("category") or ""), known_ids)
    return _decide_2xx(result, scenario, ok_exchanges, known_users)


def _decide_non_2xx(
    exchanges: list[dict[str, Any]],
    category: str = "",
    known_ids: frozenset[str] = frozenset(),
) -> tuple[FindingVerdict, str, str]:
    statuses = [st for e in exchanges if (st := opt_int(e.get("status"))) is not None]
    if any(st in _AUTH_DENIED_STATUSES for st in statuses):
        code = next(st for st in statuses if st in _AUTH_DENIED_STATUSES)
        return "not_reproduced", f"http_{code}_enforced", f"سرور درخواست را با کد {code} رد کرد."
    if 409 in statuses:  # noqa: PLR2004 - HTTP 409 Conflict
        if category in _WORKFLOW_CATEGORIES:
            return "not_reproduced", "http_409_enforced", "سرور درخواست را با کد 409 رد کرد."
        return ("inconclusive", "http_409_state_conflict", "تضاد وضعیت (409) پیش از کنترل دسترسی.")
    if (
        404 in statuses  # noqa: PLR2004 - HTTP 404 Not Found
        and category in {"A", "B"}
        and hits_known_world_record(exchanges, known_ids)
    ):
        return ("not_reproduced", "http_404_scope_enforced", "سرور دسترسی را با 404 مسدود کرد.")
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
            return eval_repeat_write_oracle(writes)

    state_decision = _check_state_or_field(
        ev_type,
        evidence,
        sub_check=sub,
        category=str(scenario.get("category") or ""),
        before=before,
        after=after,
        ok_exchanges=ok_exchanges,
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


def _check_state_or_field(  # noqa: PLR0913 - explicit state-check context
    ev_type: str,
    evidence: Mapping[str, Any],
    *,
    sub_check: str,
    category: str,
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
        is_write = any(str(e.get("method") or "").upper() in _WRITE_METHODS for e in ok_exchanges)
        state_hit = eval_state_oracle(
            field_path or "status", expected, before, payload, is_write=is_write, category=category
        )
        if state_hit is not None:
            return state_hit
    if field_path and payload and field_path in payload:
        return _eval_field_oracle(
            field_path, expected, sub_check=sub_check, before=before, payload=payload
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


def _check_explicit_sensitive_field(
    parsed: object, raw_preview: str, field_path: str
) -> tuple[FindingVerdict, str, str] | None:
    status = sensitive_key_status(parsed, raw_preview, field_path)
    if status == "exposed":
        return ("confirmed", f"sensitive_field_exposed:{field_path}", f"فیلد {field_path} افشا شد.")
    if status == "masked":
        return (
            "false_positive",
            f"sensitive_field_masked:{field_path}",
            f"فیلد {field_path} ماسک‌شده است.",
        )
    if parsed is not None:
        return (
            "false_positive",
            f"sensitive_field_absent:{field_path}",
            f"فیلد {field_path} وجود نداشت.",
        )
    return None


def _check_sensitive_body(
    scenario: Mapping[str, Any],
    evidence: Mapping[str, Any],
    parsed: object,
    raw_preview: str,
) -> tuple[FindingVerdict, str, str] | None:
    field_path = str(evidence.get("field_path") or "").strip()
    marker = str(evidence.get("marker_pattern") or "").strip()
    if field_path and field_path.lower() in SENSITIVE_RESPONSE_KEYS:
        return _check_explicit_sensitive_field(parsed, raw_preview, field_path)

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


def primary_exchange(exchanges: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return the first 2xx exchange, or the first exchange when none succeeded."""
    for ex in exchanges:
        if _is_2xx(ex.get("status")):
            return ex
    return exchanges[0] if exchanges else None


def _is_2xx(status: object) -> bool:
    code = opt_int(status)
    return code is not None and _HTTP_OK_MIN <= code <= _HTTP_OK_MAX


def opt_int(value: object) -> int | None:
    """Return ``value`` when it is a real integer (booleans excluded), else ``None``."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def opt_str(value: object) -> str | None:
    """Return ``value`` when it is a non-empty string, else ``None``."""
    return value if isinstance(value, str) and value else None
