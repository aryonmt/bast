"""Vocabulary pass: one small model call per kind (entities, fields, roles) that merges duplicates.

Pass 1 extracts roles, entities and fields section by section, so the same item often appears under
several ids and names. Each call here sees the items of one kind across the whole document and
returns only merge decisions (a canonical item and the items that name the same concept). Code
applies them. Entities go first, because a field merge depends on which entity a field belongs to.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Literal

from bast_agent.modules.doc_analysis.consolidation import ConsolidationPatch
from bast_agent.modules.doc_analysis.prompts import (
    PASS2_DATA_PREAMBLE,
    _fence_for,
    compute_prompt_hash,
)
from bast_agent.modules.doc_analysis.stage_state import CallPlan

if TYPE_CHECKING:
    from bast_agent.domain.blocks import DocumentBlocks
    from bast_agent.domain.business_model import RawCallRecord, SectionExtractionPayload
    from bast_agent.modules.doc_analysis.llm_calls import BatchCaller

VocabularyKind = Literal["entity", "field", "role"]
# Order matters: entity merges come first, so field merges see the merged entities.
VOCABULARY_ORDER: tuple[VocabularyKind, ...] = ("entity", "field", "role")

_KIND_NOUN: dict[VocabularyKind, str] = {
    "entity": "business entity",
    "field": "business field",
    "role": "business role",
}

_KIND_KEY: dict[VocabularyKind, str] = {
    "entity": "entity_merges",
    "field": "field_merges",
    "role": "role_merges",
}

VOCABULARY_SYSTEM_PROMPT = """You merge the {noun} list of ONE business analysis document.
The input lists every {noun} that earlier passes extracted from the document, each with its id,
name, description, aliases and source blocks. The same concept is often listed several times under
different ids and slightly different names.

Return ONE JSON object with exactly this key:
- "{key}": a list of {{"keep": "<id>", "drop": ["<id>", ...]}}.

Rules:
- Merge two items only when they name the same concept in the document. Different concepts are
  never merged, even when they share a department or a word.
- Items that cite the same source blocks often name the same concept; check that before merging.
- A field is merged only with a field of the same entity (same entity_id). Fields of different
  entities are never merged, even with the same name.
- Generic words that stand for no specific item are not merged into a specific one.
- Group words (staff, employees, customers, users) are never an alias of one specific item.
- One business object named once generically and once specifically (for example 'file' and
  'loan file' for the same record) is one entity: merge them into the specific name.
- When one item's name appears in another item's aliases, and they cite the same source blocks,
  they name the same concept: merge them.
- For each merged group, keep the id whose name is the document's own wording and most specific.
- Every id you mention must appear in the input. Never invent an id.
- Do not output cards, principles, coverage or other kinds. Output only the JSON object.
"""


def _item(  # noqa: PLR0917 - one vocabulary item: all of its fields are needed
    local_id: str,
    name: str,
    description: str,
    aliases: list[str] | None,
    source_blocks: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "id": local_id,
        "name": name,
        "description": description,
        "aliases": aliases or [],
        "source_blocks": source_blocks or [],
    }


def _items_of(
    sections: list[tuple[str, SectionExtractionPayload]],
    kind: VocabularyKind,
) -> list[dict[str, Any]]:
    """The items of one kind, across all sections; fields also name the entity they belong to."""
    items: list[dict[str, Any]] = []
    for _, payload in sections:
        if kind == "role":
            items.extend(
                _item(r.local_id, r.name, r.description, r.aliases, r.source_blocks)
                for r in payload.business_roles
            )
        elif kind == "entity":
            items.extend(
                _item(e.local_id, e.name, e.description, e.aliases, e.source_blocks)
                for e in payload.entities
            )
        else:
            entity_names = {e.local_id: e.name for _, p in sections for e in p.entities}
            for f in payload.business_fields:
                item = _item(f.local_id, f.name, f.description, f.aliases, f.source_blocks)
                item["entity_id"] = f.entity_ref
                item["entity_name"] = entity_names.get(f.entity_ref, "")
                items.append(item)
    return items


def _render(sections: list[tuple[str, SectionExtractionPayload]], kind: VocabularyKind) -> str:
    """Compact JSON list of the items of one kind."""
    return json.dumps({f"{kind}s": _items_of(sections, kind)}, ensure_ascii=False)


def run_vocabulary_patch(  # noqa: PLR0917 - one vocabulary request: all of its parts are needed
    caller: BatchCaller,
    doc_blocks: DocumentBlocks,
    sections: list[tuple[str, SectionExtractionPayload]],
    raw_calls: list[RawCallRecord],
    errors: list[str],
    kind: VocabularyKind,
) -> ConsolidationPatch | None:
    """Ask for the merges of one kind once; ``None`` when no valid answer came back."""
    system_prompt = VOCABULARY_SYSTEM_PROMPT.format(noun=_KIND_NOUN[kind], key=_KIND_KEY[kind])
    body = _render(sections, kind)
    fence = _fence_for(body)
    user_prompt = "\n".join(
        [
            PASS2_DATA_PREAMBLE,
            f"Data fence: {fence}",
            f'<vocabulary_data fence="{fence}">',
            body,
            f'</vocabulary_data fence="{fence}">',
        ]
    )
    plan = CallPlan(
        pass_name="pass2_consolidation",  # noqa: S106 - pass name, not a credential
        batch_id=f"vocabulary_{kind}",
        block_ids=[b.id for b in doc_blocks.blocks],
        oversized_counts={},
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        prompt_hash=compute_prompt_hash(system_prompt, user_prompt),
    )
    resp, record = caller.call(plan, ConsolidationPatch)
    raw_calls.append(record)
    if resp is None:
        errors.extend(record.validation_errors)
        return None
    return resp.parsed
