"""Build the immutable input inventory for document analysis."""

import json
from typing import Any

from pydantic import TypeAdapter, ValidationError

from bast_agent.domain.analysis_intake import AnalysisIntake, IntakeBlock, IntakeCandidate
from bast_agent.domain.business_model import (
    BlockCoverage,
    BusinessField,
    BusinessRole,
    Entity,
    ExplicitPrinciple,
    UnresolvedItem,
)
from bast_agent.domain.cards import RuleCard
from bast_agent.kernel.errors import Stage3DocumentMismatchError
from bast_agent.kernel.hashing import sha256_hex

_KINDS = (
    "entities",
    "business_roles",
    "business_fields",
    "cards",
    "explicit_principles",
    "block_coverage",
    "unresolved_items",
)
_VALIDATORS: dict[str, TypeAdapter[Any]] = {
    "entities": TypeAdapter(Entity),
    "business_roles": TypeAdapter(BusinessRole),
    "business_fields": TypeAdapter(BusinessField),
    "cards": TypeAdapter(RuleCard),
    "explicit_principles": TypeAdapter(ExplicitPrinciple),
    "block_coverage": TypeAdapter(BlockCoverage),
    "unresolved_items": TypeAdapter(UnresolvedItem),
}


def build_intake(run_id: str, blocks_text: str, model_text: str) -> AnalysisIntake:
    """Validate input identity and preserve each candidate occurrence."""
    blocks = json.loads(blocks_text)
    model = json.loads(model_text)
    if not isinstance(blocks, dict) or not isinstance(model, dict):
        msg = "Invalid source envelope"
        raise Stage3DocumentMismatchError(msg)
    if (
        blocks.get("schema_version") != "1.1"
        or model.get("schema_version") != "1.0"
        or blocks.get("run_id") != run_id
        or model.get("run_id") != run_id
        or not blocks.get("document_hash")
        or blocks.get("document_hash") != model.get("document_hash")
    ):
        msg = "Input identity or schema mismatch"
        raise Stage3DocumentMismatchError(msg)
    source = blocks.get("blocks")
    if not isinstance(source, list) or any(
        not isinstance(b, dict)
        or not isinstance(b.get("id"), str)
        or not isinstance(b.get("type"), str)
        for b in source
    ):
        msg = "Invalid block inventory"
        raise Stage3DocumentMismatchError(msg)
    ids = [b["id"] for b in source]
    if len(set(ids)) != len(ids):
        msg = "Duplicate source block IDs"
        raise Stage3DocumentMismatchError(msg)
    candidates = _candidates(run_id, model, set(ids))
    ledger = tuple(
        IntakeBlock(
            block_id=b["id"],
            kind=b["type"],
            candidate_ids=tuple(c.candidate_id for c in candidates if b["id"] in c.source_blocks),
            coverage_hint_ids=tuple(
                c.candidate_id
                for c in candidates
                if c.kind == "block_coverage" and b["id"] in c.source_blocks
            ),
        )
        for b in source
    )
    return AnalysisIntake(
        run_id=run_id,
        document_hash=blocks["document_hash"],
        inputs={
            "blocks.json": f"sha256:{sha256_hex(blocks_text)}",
            "model.json": f"sha256:{sha256_hex(model_text)}",
        },
        blocks=ledger,
        candidates=tuple(candidates),
    )


def _candidates(run_id: str, model: dict[str, Any], known: set[str]) -> list[IntakeCandidate]:
    """Record every candidate occurrence and its diagnostics."""
    candidates: list[IntakeCandidate] = []
    for kind in _KINDS:
        seen: set[str] = set()
        items = model.get(kind, [])
        if not isinstance(items, list):
            msg = f"Invalid candidate collection: {kind}"
            raise Stage3DocumentMismatchError(msg)
        for index, item in enumerate(items):
            candidate_id = f"C-{sha256_hex(f'{run_id}:{kind}:{index}')[:24]}"
            refs: object = []
            if isinstance(item, dict):
                refs = item.get("source_blocks", item.get("block_ids", []))
                if kind == "block_coverage":
                    refs = [item.get("block_id")]
            valid_refs = isinstance(refs, list) and all(isinstance(x, str) for x in refs)
            refs_tuple: tuple[str, ...] = (
                tuple(x for x in refs if isinstance(x, str)) if isinstance(refs, list) else ()
            )
            local = item.get("local_id") if isinstance(item, dict) else None
            diagnostics = []
            try:
                _VALIDATORS[kind].validate_python(item)
            except ValidationError:
                diagnostics.append("invalid_candidate")
            identity = refs_tuple[0] if kind == "block_coverage" and refs_tuple else local
            if isinstance(identity, str):
                if identity in seen:
                    diagnostics.append(
                        "duplicate_coverage" if kind == "block_coverage" else "duplicate_local_id"
                    )
                seen.add(identity)
            if any(ref not in known for ref in refs_tuple):
                diagnostics.append("unknown_source_block")
            candidates.append(
                IntakeCandidate(
                    candidate_id=candidate_id,
                    kind=kind,
                    position=index,
                    local_id=local if isinstance(local, str) else None,
                    source_blocks=refs_tuple,
                    unknown_blocks=tuple(ref for ref in refs_tuple if ref not in known),
                    quarantined=bool(diagnostics) or not valid_refs,
                    diagnostics=tuple(diagnostics),
                )
            )
    return candidates
