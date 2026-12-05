"""Extract bounded protocol diagnostics without retaining a provider error body."""

import json
from typing import Any

_MAX_ERROR_BYTES = 64 * 1024
_QUOTA_FAILURE = "type.googleapis.com/google.rpc.QuotaFailure"
_QUOTA_PREFIXES = (
    ("GenerateRequestsPerMinute", "rpm"),
    ("GenerateRequestsPerDay", "rpd"),
    ("GenerateContentInputTokensPerModelPerMinute", "tpm"),
)


def _object(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _items(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def _category(quota_id: object) -> str:
    if isinstance(quota_id, str):
        for prefix, category in _QUOTA_PREFIXES:
            if quota_id.startswith(prefix):
                return category
    return "unknown"


def quota_categories(body: bytes) -> str | None:
    """Return only normalized quota categories from a small structured error body."""
    if len(body) > _MAX_ERROR_BYTES:
        return None
    try:
        payload = _object(json.loads(body))
    except (ValueError, RecursionError):
        return None
    categories = {
        _category(_object(violation).get("quotaId"))
        for detail in _items(_object(payload.get("error")).get("details"))
        if _object(detail).get("@type") == _QUOTA_FAILURE
        for violation in _items(_object(detail).get("violations"))
    }
    return ",".join(sorted(categories)) if categories else None
