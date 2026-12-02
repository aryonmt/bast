"""Concurrent vocabulary reviews for stage two."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from bast_agent.modules.doc_analysis.consolidation import ConsolidationPatch, PatchError
from bast_agent.modules.doc_analysis.patch_apply import apply_patch
from bast_agent.modules.doc_analysis.vocabulary import VocabularyKind, run_vocabulary_patch

if TYPE_CHECKING:
    from bast_agent.domain.blocks import DocumentBlocks
    from bast_agent.domain.business_model import RawCallRecord, SectionExtractionPayload
    from bast_agent.modules.doc_analysis.llm_calls import BatchCaller


def consolidate_vocabulary(
    caller: BatchCaller,
    doc_blocks: DocumentBlocks,
    combined: SectionExtractionPayload,
    *,
    raw_calls: list[RawCallRecord],
    errors: list[str],
) -> SectionExtractionPayload:
    """Review independent vocabularies and apply the field review after entity merges."""
    snapshot = combined

    def review(
        kind: VocabularyKind,
    ) -> tuple[ConsolidationPatch | None, list[RawCallRecord], list[str]]:
        records: list[RawCallRecord] = []
        notes: list[str] = []
        patch = run_vocabulary_patch(caller, doc_blocks, [("all", snapshot)], records, notes, kind)
        return patch, records, notes

    with ThreadPoolExecutor(max_workers=2) as pool:
        entity = pool.submit(review, "entity")
        role = pool.submit(review, "role")
        results = [("entity", entity.result()), ("role", role.result())]
    for kind, (patch, records, notes) in results:
        raw_calls.extend(records)
        errors.extend(notes)
        combined = _apply_vocabulary(combined, patch, kind, errors)
    field = run_vocabulary_patch(
        caller, doc_blocks, [("all", combined)], raw_calls, errors, "field"
    )
    return _apply_vocabulary(combined, field, "field", errors)


def _apply_vocabulary(
    combined: SectionExtractionPayload,
    patch: ConsolidationPatch | None,
    kind: str,
    errors: list[str],
) -> SectionExtractionPayload:
    if patch is None:
        return combined
    try:
        result, skipped = apply_patch(combined, patch)
    except PatchError as exc:
        errors.append(f"vocabulary {kind} patch rejected: {exc}")
        return combined
    errors.extend(f"vocabulary {kind}: {message}" for message in skipped)
    return result
