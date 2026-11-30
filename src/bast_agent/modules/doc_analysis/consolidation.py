"""Pass 2: the model proposes merges and links as a small patch; code applies it.

The model never rewrites the whole model. It returns only the duplicates it finds (which ids
mean the same thing) and the links it can see (a numeric limit to the rule it limits). Code
applies those decisions, rewrites every reference, and then merges items with the same name.
``block_coverage`` is not part of pass 2: it comes from pass 1 and is remapped by code.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from bast_agent.domain.business_model import SectionExtractionPayload
from bast_agent.modules.doc_analysis.prompts import (
    build_pass2_user_prompt,
    compute_prompt_hash,
)
from bast_agent.modules.doc_analysis.stage_state import CallPlan

if TYPE_CHECKING:
    from bast_agent.domain.blocks import DocumentBlocks
    from bast_agent.domain.business_model import RawCallRecord
    from bast_agent.modules.doc_analysis.llm_calls import BatchCaller

_FIELDS = (
    "entities",
    "business_roles",
    "business_fields",
    "cards",
    "explicit_principles",
    "block_coverage",
    "unresolved_items",
)
# Arabic letters that Persian text often uses instead, plus zero-width joiners.
_ARABIC_TO_PERSIAN = str.maketrans(
    {"\u064a": "\u06cc", "\u0643": "\u06a9", "\u200c": " ", "\u200f": " "}
)


class PatchError(ValueError):
    """The model's patch names an id that does not exist, or contradicts itself."""


class MergeAction(BaseModel):
    """Keep one item and drop its duplicates (all ids come from the sections)."""

    model_config = ConfigDict(extra="forbid")

    keep: str
    drop: list[str] = Field(default_factory=list)


class CardLink(BaseModel):
    """Attach a card to the rule cards it limits (``applies_to_rule_refs``)."""

    model_config = ConfigDict(extra="forbid")

    card_id: str
    applies_to_rule_refs: list[str] = Field(default_factory=list)


class ConsolidationPatch(BaseModel):
    """What pass 2 returns: merges per kind, and links between cards."""

    model_config = ConfigDict(extra="forbid")

    entity_merges: list[MergeAction] = Field(default_factory=list)
    role_merges: list[MergeAction] = Field(default_factory=list)
    field_merges: list[MergeAction] = Field(default_factory=list)
    card_merges: list[MergeAction] = Field(default_factory=list)
    principle_merges: list[MergeAction] = Field(default_factory=list)
    card_links: list[CardLink] = Field(default_factory=list)


PATCH_SYSTEM_PROMPT = """You consolidate the business-model extractions of ONE Persian business
analysis document. The extractions come in compact <section_output> blocks, one per section.
Your answer is a PATCH, not a model: do not copy any item back.

Return one JSON object with exactly these keys:
- "entity_merges", "role_merges", "principle_merges": lists of
  {"keep": "<id>", "drop": ["<id>", ...]}.
  - Merge synonymous entities (e.g. two names of one object that differ only by a qualifier,
    when they refer to the same lifecycle object).
  - Canonicalize roles against the document's core roles (e.g. a shorthand name merges into
    the fuller name of the same role, when the document uses them interchangeably).
- "card_merges": lists of {"keep": "<card id>", "drop": ["<card id>", ...]}. Merge two cards
  when they state the exact same rule (same type, actor, action, resource, and conditions), even
  if extracted from different sections (such as an overview section and a matrix section).
- Do not output "field_merges" or "card_links": fields and limit links have their own calls.

Rules:
- Every id you mention must appear in the input. Never invent an id.
- A dropped id must not also be a kept id, and no id may be dropped twice.
- Do not include cards, principles, or any field other than the keys above.
- When you are not sure two items are the same, do not merge them.
- Output only the JSON object.
"""


def _normal_name(name: str) -> str:
    return " ".join(name.translate(_ARABIC_TO_PERSIAN).split()).casefold()


def _as_list(value: object) -> list[str]:
    return [str(item) for item in value] if isinstance(value, list) else []


def _replace_refs(value: Any, remap: dict[str, str]) -> Any:  # noqa: ANN401 - JSON tree
    if isinstance(value, str):
        return remap.get(value, value)
    if isinstance(value, list):
        return [_replace_refs(item, remap) for item in value]
    if isinstance(value, dict):
        return {key: _replace_refs(item, remap) for key, item in value.items()}
    return value


def concatenate(sections: list[tuple[str, SectionExtractionPayload]]) -> SectionExtractionPayload:
    """Join the section outputs field by field, without changing any item."""
    payloads = [payload for _, payload in sections]
    return SectionExtractionPayload(
        **{field: [x for p in payloads for x in getattr(p, field)] for field in _FIELDS}
    )


def _merge_by_key(
    items: list[dict[str, Any]],
    key_fn: Any,  # noqa: ANN401 - callable returning hashable dedup key
    remap: dict[str, str],
) -> list[dict[str, Any]]:
    kept: dict[Any, dict[str, Any]] = {}
    order: list[dict[str, Any]] = []
    for item in items:
        key = key_fn(item)
        if key not in kept:
            kept[key] = item
            order.append(item)
            continue
        target = kept[key]
        remap[str(item["local_id"])] = str(target["local_id"])
        for list_field in ("source_blocks", "aliases"):
            values = _as_list(target.get(list_field)) + _as_list(item.get(list_field))
            target[list_field] = sorted(set(values))
    return order


def merge_sections(
    sections: list[tuple[str, SectionExtractionPayload]],
) -> SectionExtractionPayload:
    """Deterministic merge by name, without a model: the fallback and post-patch normalizer.

    Entities and roles with the same normalised name become one item. Business fields are merged
    only when BOTH their resolved ``entity_ref`` and normalised name match, preventing fields of
    different entities (e.g. "مبلغ" on two entities) from colliding.
    """
    dumps = [payload.model_dump(mode="json") for _, payload in sections]
    merged: dict[str, list[Any]] = {
        field: [item for dump in dumps for item in dump[field]] for field in _FIELDS
    }
    remap: dict[str, str] = {}
    for field in ("entities", "business_roles"):
        merged[field] = _merge_by_key(
            merged[field], lambda item: _normal_name(str(item.get("name", ""))), remap
        )
    # Remap entity_ref on business_fields BEFORE deduplicating fields by (entity_ref, name).
    merged["business_fields"] = _replace_refs(merged["business_fields"], remap)
    merged["business_fields"] = _merge_by_key(
        merged["business_fields"],
        lambda item: (str(item.get("entity_ref", "")), _normal_name(str(item.get("name", "")))),
        remap,
    )
    return SectionExtractionPayload.model_validate(_replace_refs(merged, remap))


def run_patch(  # noqa: PLR0917 - one patch request: all of its parts are needed
    caller: BatchCaller,
    doc_blocks: DocumentBlocks,
    sections: list[tuple[str, SectionExtractionPayload]],
    raw_calls: list[RawCallRecord],
    errors: list[str],
) -> tuple[ConsolidationPatch | None, tuple[str, str, str]]:
    """Ask the model for the patch once; ``None`` when no valid patch came back."""
    stripped = [
        (batch_id, payload.model_copy(update={"block_coverage": []}))
        for batch_id, payload in sections
    ]
    user_prompt = build_pass2_user_prompt(stripped)
    plan = CallPlan(
        pass_name="pass2_consolidation",  # noqa: S106 - pass name, not a credential
        batch_id="consolidation",
        block_ids=[b.id for b in doc_blocks.blocks],
        oversized_counts={},
        system_prompt=PATCH_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        prompt_hash=compute_prompt_hash(PATCH_SYSTEM_PROMPT, user_prompt),
    )
    resp, record = caller.call(plan, ConsolidationPatch)
    raw_calls.append(record)
    if resp is not None:
        return resp.parsed, (resp.model, resp.model_version, plan.prompt_hash)
    errors.extend(record.validation_errors)
    return None, ("unknown", "unknown", "")
