"""Stage-9 pure evidence helpers: JSON parsing, generic owner extraction and body checks."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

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
_TRIVIAL_MARKERS = frozenset({"", "*", "+", ".", ".*", ".+", "^.*$", "^.+$", "^$"})


def is_meaningful_marker(pattern: str) -> bool:
    """Return ``False`` for catch-all or empty regex markers that would match any response."""
    cleaned = pattern.strip()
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
    """Identify the record owner generically from known session usernames or standard owner keys."""
    if isinstance(parsed, dict):
        for val in parsed.values():
            if isinstance(val, str) and val.strip().lower() in known_users:
                return val.strip().lower()
        for key in _GENERIC_OWNER_KEYS:
            val = parsed.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip().lower()
        return None
    return _extract_owner_raw(raw_preview, known_users)


def _extract_owner_raw(raw: str, known_users: frozenset[str]) -> str | None:
    if known_users:
        for val_match in re.finditer(r':\s*"([^"]+)"', raw):
            candidate = val_match.group(1).strip().lower()
            if candidate in known_users:
                return candidate
    for key in _GENERIC_OWNER_KEYS:
        key_match = re.search(rf'"{re.escape(key)}"\s*:\s*"([^"]+)"', raw)
        if key_match is not None and key_match.group(1).strip():
            return key_match.group(1).strip().lower()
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


def find_exposed_sensitive_key(parsed: object, raw_preview: str) -> str | None:
    """Return the first sensitive response key with a non-empty value, if any."""
    for key in sorted(SENSITIVE_RESPONSE_KEYS):
        exposed = (
            has_nonempty_key(parsed, key)
            if parsed is not None
            else raw_has_nonempty_key(raw_preview, key)
        )
        if exposed:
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
