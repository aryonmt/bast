"""Turn a model's text answer into a validated payload, keeping the raw text on failure.

Shared by every ``LlmProvider`` adapter, so each failed answer carries its full validation
errors and the raw text the model returned. When only some items of a list are invalid, the valid
items are kept and the dropped ones are reported.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, get_args, get_origin

from pydantic import TypeAdapter, ValidationError

from bast_agent.ports.llm_provider import LlmOutputInvalidError

if TYPE_CHECKING:
    from pydantic import BaseModel

_MAX_REPORTED_ERRORS = 20


def format_validation_error(exc: Exception | None) -> str:
    """Describe why an answer failed: every field error (up to 20), or only 'not JSON'."""
    if isinstance(exc, ValidationError):
        parts: list[str] = []
        for err in exc.errors()[:_MAX_REPORTED_ERRORS]:
            loc = ".".join(str(p) for p in err.get("loc", ()))
            detail = err.get("msg", "invalid")
            parts.append(f"{loc}: {detail}" if loc else str(detail))
        summary = "; ".join(parts)
        return f"answer does not match the schema ({exc.error_count()} error(s)): {summary}"
    return "answer does not match the schema or is not JSON"


def parse_answer[T: BaseModel](schema: type[T], text: str) -> tuple[T, list[str]]:
    """Validate the answer; return the payload and the notes about items that were dropped.

    Prose or code fences around one JSON object are tolerated. When the whole answer fails, each
    item of its list fields is checked on its own and only the invalid ones are dropped. An answer
    that is not JSON, or whose top level is still invalid, is rejected.
    """
    start, end = text.find("{"), text.rfind("}")
    candidates = [text] if start == -1 or end <= start else [text, text[start : end + 1]]
    error: Exception | None = None
    for candidate in candidates:
        try:
            return schema.model_validate_json(candidate), []
        except ValidationError as exc:
            error = exc
            salvaged = _salvage(schema, candidate)
            if salvaged is not None:
                return salvaged
        except ValueError as exc:
            error = exc
    msg = format_validation_error(error)
    raise LlmOutputInvalidError(msg, raw_text=text) from error


_TEXT_ONLY_KEYS = (
    "type",
    "local_id",
    "source_blocks",
    "source_links",
    "uncertainties",
    "unmapped_terms",
    "effect",
    "transition_effect",
)


def _as_text_only(adapter: TypeAdapter[Any], item: object) -> dict[str, Any] | None:
    """The item as a ``text_only`` card, when the card type allows that and the item validates."""
    if not isinstance(item, dict) or item.get("representation", "structured") != "structured":
        return None
    summary = item.get("unstructured_summary") or item.get("title") or item.get("statement")
    if not summary:
        # A card without any statement text would be a placeholder; let it drop instead.
        return None
    flags = [*item.get("review_flags", []), "VALIDATION_DOWNGRADED"]
    # Only the fields every card has: the structured fields are what failed.
    candidate = {key: item[key] for key in _TEXT_ONLY_KEYS if key in item}
    candidate.update(
        representation="text_only",
        unstructured_summary=str(summary),
        review_flags=flags,
    )
    try:
        adapter.validate_python(candidate)
    except ValidationError:
        return None
    return candidate


def _salvage[T: BaseModel](schema: type[T], candidate: str) -> tuple[T, list[str]] | None:
    try:
        data = json.loads(candidate)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    dropped: list[str] = []
    for name, field in schema.model_fields.items():
        items = data.get(name)
        if not isinstance(items, list) or get_origin(field.annotation) is not list:
            continue
        adapter: TypeAdapter[Any] = TypeAdapter(get_args(field.annotation)[0])
        kept: list[Any] = []
        for index, item in enumerate(items):
            try:
                adapter.validate_python(item)
            except ValidationError as exc:
                first = exc.errors()[0]
                where = ".".join(str(part) for part in first.get("loc", ()))
                text_only = _as_text_only(adapter, item)
                if text_only is not None:
                    # The rule is kept as text: its structure is incomplete, its statement is not.
                    kept.append(text_only)
                    dropped.append(f"{name}[{index}] kept as text_only: {where}")
                else:
                    dropped.append(
                        f"{name}[{index}] dropped: {where} {first.get('msg', '')}".strip()
                    )
            else:
                kept.append(item)
        data[name] = kept
    try:
        return schema.model_validate(data), dropped
    except ValidationError:
        return None
