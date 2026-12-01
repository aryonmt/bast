"""Repair of a raw role_permission card before validation: roles stated as a condition move up."""

from __future__ import annotations

from typing import Any


def hoist_role_conditions(data: Any) -> Any:  # noqa: ANN401 - raw JSON before validation
    """Move roles written as a ``role_in`` condition into ``actor_roles``.

    The model sometimes states the acting roles as a condition and leaves ``actor_roles`` empty.
    That is the same information in the wrong place, so it is moved before validation.

    Args:
        data: The raw card mapping, or any other value (returned unchanged).

    Returns:
        The mapping with the roles moved, or the input unchanged when there is nothing to move.
    """
    if not isinstance(data, dict) or data.get("actor_roles"):
        return data
    conditions = data.get("conditions")
    if not isinstance(conditions, dict):
        return data
    items = conditions.get("items") or []
    role_items = [i for i in items if isinstance(i, dict) and i.get("kind") == "role_in"]
    roles = [r for item in role_items for r in item.get("actor_roles") or []]
    if not roles:
        return data
    rest = [i for i in items if not (isinstance(i, dict) and i.get("kind") == "role_in")]
    return {
        **data,
        "actor_roles": list(dict.fromkeys(roles)),
        "conditions": {**conditions, "items": rest},
    }
