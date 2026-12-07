"""Stage-9 pure evidence helpers: JSON parsing, generic owner extraction and body checks."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from collections.abc import Mapping

    from src.domain.findings import FindingVerdict

_GENERIC_OWNER_KEYS = (
    "owner",
    "owner_id",
    "owner_username",
    "user_id",
    "created_by",
    "creator",
    "account_id",
    "customer_id",
    "username",
)
SENSITIVE_RESPONSE_KEYS = frozenset(
    {
        "national_id",
        "ssn",
        "iban",
        "bank_account",
        "phone",
        "mobile",
        "internal_notes",
        "risk_score",
        "salary",
        "credit_score",
        "password",
        "secret",
    }
)
_MIN_WRAPPED_MARKER_LEN = 2
_TRIVIAL_MARKERS = frozenset(
    {
        "",
        "*",
        "+",
        ".",
        ".*",
        ".+",
        "^.*$",
        "^.+$",
        "^$",
        r"\d+",
        r"\d*",
        r"\w+",
        r"\w*",
        r"\S+",
        r"[^\s]+",
        "[0-9]+",
        "[a-z]+",
        "[a-zA-Z]+",
        "[a-zA-Z0-9]+",
    }
)


def is_meaningful_marker(pattern: str) -> bool:
    """Return ``False`` for catch-all or overly generic regex markers that match any JSON."""
    cleaned = pattern.strip()
    while (
        cleaned.startswith("(") and cleaned.endswith(")") and len(cleaned) > _MIN_WRAPPED_MARKER_LEN
    ):
        cleaned = cleaned[1:-1].strip()
    if cleaned.startswith("^") and cleaned.endswith("$") and len(cleaned) > _MIN_WRAPPED_MARKER_LEN:
        cleaned = cleaned[1:-1].strip()
    return cleaned not in _TRIVIAL_MARKERS and len(cleaned) > 1


def regex_hit(pattern: str, text: str) -> bool:
    """Match a meaningful regex (or literal fallback) against response preview text."""
    if not is_meaningful_marker(pattern):
        return False
    try:
        return bool(re.search(pattern, text))
    except re.error:
        return pattern in text


def extract_owner(parsed: object, raw_preview: str, known_users: frozenset[str]) -> str | None:
    """Identify the record owner from standard owner keys first, then known session usernames."""
    if isinstance(parsed, dict):
        for key in _GENERIC_OWNER_KEYS:
            val = parsed.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip().lower()
        for val in parsed.values():
            if isinstance(val, str) and val.strip().lower() in known_users:
                return val.strip().lower()
        return None
    return _extract_owner_raw(raw_preview, known_users)


def _extract_owner_raw(raw: str, known_users: frozenset[str]) -> str | None:
    for key in _GENERIC_OWNER_KEYS:
        key_match = re.search(rf'"{re.escape(key)}"\s*:\s*"([^"]+)"', raw)
        if key_match is not None and key_match.group(1).strip():
            return key_match.group(1).strip().lower()
    if known_users:
        for val_match in re.finditer(r':\s*"([^"]+)"', raw):
            candidate = val_match.group(1).strip().lower()
            if candidate in known_users:
                return candidate
    return None


def has_nonempty_key(parsed: object, key: str) -> bool:
    """Return ``True`` if ``key`` exists with a non-empty value in a JSON object or list."""
    if isinstance(parsed, dict):
        val = parsed.get(key)
        if val is not None and str(val).strip() != "":
            return True
        items = parsed.get("items")
        if isinstance(items, list):
            return any(has_nonempty_key(item, key) for item in items)
    if isinstance(parsed, list):
        return any(has_nonempty_key(item, key) for item in parsed)
    return False


def raw_has_nonempty_key(raw: str, key: str) -> bool:
    """Fallback regex check for a non-empty JSON key in a truncated response preview."""
    str_hit = re.search(rf'"{re.escape(key)}"\s*:\s*"([^"]+)"', raw)
    if str_hit is not None and str_hit.group(1).strip():
        return True
    num_hit = re.search(rf'"{re.escape(key)}"\s*:\s*(-?\d+(?:\.\d+)?)', raw)
    return num_hit is not None


_MASKED_VALUE_RE = re.compile(r"(?:\*{2,}|•{2,}|●{2,}|[xX]{3,})")
_MASKED_LITERALS = frozenset({"[redacted]", "<redacted>", "redacted", "[masked]", "masked"})


def is_masked_value(value: object) -> bool:
    """Return ``True`` when a string value is visibly masked or redacted."""
    if not isinstance(value, str):
        return False
    cleaned = value.strip()
    if not cleaned:
        return False
    return cleaned.lower() in _MASKED_LITERALS or bool(_MASKED_VALUE_RE.search(cleaned))


def _collect_key_values(parsed: object, key: str, out: list[object]) -> None:
    if isinstance(parsed, dict):
        val = parsed.get(key)
        if val is not None and str(val).strip() != "":
            out.append(val)
        items = parsed.get("items")
        if isinstance(items, list):
            for item in items:
                _collect_key_values(item, key, out)
    elif isinstance(parsed, list):
        for item in parsed:
            _collect_key_values(item, key, out)


def _raw_sensitive_key_status(raw_preview: str, key: str) -> Literal["exposed", "masked", "absent"]:
    if re.search(rf'"{re.escape(key)}"\s*:\s*(-?\d+(?:\.\d+)?)', raw_preview):
        return "exposed"
    matches = [
        m.group(1).strip()
        for m in re.finditer(rf'"{re.escape(key)}"\s*:\s*"([^"]+)"', raw_preview)
        if m.group(1).strip()
    ]
    if not matches:
        return "absent"
    return "exposed" if any(not is_masked_value(v) for v in matches) else "masked"


def sensitive_key_status(
    parsed: object, raw_preview: str, key: str
) -> Literal["exposed", "masked", "absent"]:
    """Classify a sensitive field in a response as unmasked (exposed), masked, or absent."""
    if parsed is None:
        return _raw_sensitive_key_status(raw_preview, key)
    values: list[object] = []
    _collect_key_values(parsed, key, values)
    if not values:
        return "absent"
    return "exposed" if any(not is_masked_value(v) for v in values) else "masked"


def find_exposed_sensitive_key(parsed: object, raw_preview: str) -> str | None:
    """Return the first sensitive response key with a non-empty unmasked value, if any."""
    for key in sorted(SENSITIVE_RESPONSE_KEYS):
        if sensitive_key_status(parsed, raw_preview, key) == "exposed":
            return key
    return None


def is_empty_collection(parsed: object) -> bool:
    """Return ``True`` when a JSON payload is an empty list or ``{"items": []}``."""
    if isinstance(parsed, list):
        return len(parsed) == 0
    if isinstance(parsed, dict):
        items = parsed.get("items")
        return isinstance(items, list) and len(items) == 0
    return False


def first_json_value(exchanges: list[dict[str, Any]]) -> object:
    """Decode and return the first valid JSON value found across exchange body previews."""
    for ex in exchanges:
        raw = str(ex.get("body_preview") or "").strip()
        if not raw:
            continue
        try:
            return json.loads(raw)
        except ValueError:
            continue
    return None


def first_json_dict(exchanges: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return the first decoded JSON object (dict) from exchange body previews."""
    parsed = first_json_value(exchanges)
    return parsed if isinstance(parsed, dict) else None


def known_session_users(execution: Mapping[str, Any] | None) -> frozenset[str]:
    """Extract lowercase usernames from ``execution_results.json`` session records."""
    sessions = (execution or {}).get("sessions") or ()
    return frozenset(
        str(s["username"]).strip().lower()
        for s in sessions
        if isinstance(s, dict) and isinstance(s.get("username"), str) and s["username"].strip()
    )


def known_world_record_ids(execution: Mapping[str, Any] | None) -> frozenset[str]:
    """Extract all discovered record IDs from ``execution_results.json`` world_state."""
    ws = (execution or {}).get("world_state")
    if not isinstance(ws, dict):
        return frozenset()
    return frozenset(
        str(rec["record_id"])
        for rec in ws.get("records") or ()
        if isinstance(rec, dict) and rec.get("record_id") is not None and str(rec["record_id"])
    )


def hits_known_world_record(exchanges: list[dict[str, Any]], known_ids: frozenset[str]) -> bool:
    """Return ``True`` if any exchange path targets a record ID known to exist in world_state."""
    if not known_ids:
        return False
    for ex in exchanges:
        path = str(ex.get("path") or "").split("?", 1)[0]
        if any(seg in known_ids for seg in path.split("/") if seg):
            return True
    return False


def has_write_side_effect(
    before: Mapping[str, Any] | None, payload: Mapping[str, Any] | None, state_key: str
) -> bool:
    """Return ``True`` if a 2xx write response mutated or generated fields beyond ``state_key``."""
    if not isinstance(before, dict) or not isinstance(payload, dict):
        return False
    return any(
        k != state_key and payload.get(k) is not None and payload.get(k) != before.get(k)
        for k in payload
    )


def _created_ids(writes: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    for item in writes:
        payload = first_json_dict([item])
        raw_id = payload.get("id") if isinstance(payload, dict) else None
        if raw_id is not None and not isinstance(raw_id, bool):
            out.append(str(raw_id))
    return out


def eval_repeat_write_oracle(
    writes: list[dict[str, Any]],
) -> tuple[FindingVerdict, str, str]:
    """Evaluate repeated 2xx writes: route 201 creates to policy check, confirm 200 duplicates."""
    ids = _created_ids(writes)
    statuses = [int(w["status"]) for w in writes if isinstance(w.get("status"), int)]
    if statuses and all(st == 201 for st in statuses):  # noqa: PLR2004 - HTTP 201 Created
        return (
            "suspected",
            "repeated_create_needs_policy_check",
            "درخواست ایجاد تکراری با 201 پذیرفته شد؛ نیاز به تطبیق با قاعده سند دارد.",
        )
    if len(set(ids)) >= 2:  # noqa: PLR2004 - two distinct generated IDs
        return (
            "confirmed",
            "repeated_write_distinct_ids",
            f"عملیات حساس {len(writes)} بار متوالی رکورد جدید ایجاد کرد ({', '.join(ids[:3])}).",
        )
    return (
        "confirmed",
        "repeated_write_succeeded",
        f"عملیات حساس {len(writes)} بار متوالی با موفقیت (2xx) اجرا شد.",
    )


def eval_state_oracle(
    key: str,
    expected: str,
    before: dict[str, Any] | None,
    payload: dict[str, Any] | None,
    *,
    is_write: bool = False,
    category: str = "",
) -> tuple[FindingVerdict, str, str] | None:
    """Evaluate a state_is oracle, routing authz/side-effect 2xx writes to suspected."""
    before_val = str(before.get(key) or "").strip().lower() if before else ""
    after_val = str(payload.get(key) or "").strip().lower() if payload else ""
    if before_val == expected:
        if is_write and (category == "A" or has_write_side_effect(before, payload, key)):
            return (
                "suspected",
                f"repeated_state_write:{key}={expected}",
                f"عملیات نوشتن روی {key}={expected} پذیرفته شد و نیاز به بررسی دسترسی/اثر دارد.",
            )
        return ("false_positive", "precondition_already_in_target_state", f"{key}={expected} بود.")
    if after_val == expected:
        if before_val:
            return (
                "confirmed",
                f"state_reached:{key}={expected}",
                f"وضعیت به {key}={expected} تغییر یافت.",
            )
        return (
            "suspected",
            f"state_observed_without_before:{key}={expected}",
            f"مقدار {key}={expected} در پاسخ دیده شد اما وضعیت پیشین ثبت نشده بود.",
        )
    return None
