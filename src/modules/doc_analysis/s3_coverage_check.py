"""One-to-one block coverage reconciliation and summary metrics for stage 3."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from src.domain.business_model import (
    BlockCoverage,
    Disposition,
    ReasonCode,
    UnresolvedItem,
)
from src.domain.structural_model import (
    CoverageSummary,
    StructuralError,
)
from src.modules.doc_analysis.s3_coverage_summary import (
    _VALID_DISPOSITIONS,
    _build_coverage_summary,
)

if TYPE_CHECKING:
    from src.domain.blocks import Block

_ACTIVE_CARD_STATUSES = frozenset({"valid", "valid_text_only"})
_UNRESOLVED_REASON = "پوشش این بند در مرحله‌ی ۲ حل‌نشده گزارش شده است."
_VALID_REASON_CODES: set[str] = {
    "OUT_OF_SCOPE_UI",
    "OUT_OF_SCOPE_INFRA",
    "GENERAL_OVERVIEW",
    "GLOSSARY_OR_EXAMPLE",
    "AMBIGUOUS_MEANING",
    "EXTRACTION_FAILED",
    "INSUFFICIENT_CONTEXT",
    "MISSING_FROM_EXTRACTION",
    "ALL_CARDS_REJECTED",
}


@dataclass(frozen=True, slots=True)
class CoverageResult:
    """Reconciled block coverage, added unresolved items, summary, and warnings."""

    block_coverage: list[BlockCoverage]
    unresolved_items: list[UnresolvedItem]
    summary: CoverageSummary
    warnings: list[StructuralError]


def _err(code: str, message: str) -> StructuralError:
    return StructuralError(code=code, message=message, field="block_coverage")


def _index_block_refs(
    cards: list[dict[str, Any]], principles: list[dict[str, Any]]
) -> tuple[dict[str, list[str]], dict[str, list[str]], set[str]]:
    valid_cards_by_block: dict[str, list[str]] = defaultdict(list)
    valid_principles_by_block: dict[str, list[str]] = defaultdict(list)
    rejected_card_blocks: set[str] = set()
    for card in cards:
        lid = str(card.get("local_id", ""))
        status = card.get("validation_status")
        source = card.get("source_blocks")
        blocks = [b for b in source if isinstance(b, str)] if isinstance(source, list) else []
        if status in _ACTIVE_CARD_STATUSES:
            for bid in blocks:
                valid_cards_by_block[bid].append(lid)
        else:
            rejected_card_blocks.update(blocks)
    for principle in principles:
        pid = str(principle.get("local_id", ""))
        source = principle.get("source_blocks")
        blocks = [b for b in source if isinstance(b, str)] if isinstance(source, list) else []
        if principle.get("validation_status") == "valid":
            for bid in blocks:
                valid_principles_by_block[bid].append(pid)
    return valid_cards_by_block, valid_principles_by_block, rejected_card_blocks


def _parse_reason_code(raw: object, fallback: ReasonCode) -> ReasonCode:
    if isinstance(raw, str) and raw in _VALID_REASON_CODES:
        return cast("ReasonCode", raw)  # checked against the closed set above
    return fallback


def _reconcile_linked_entry(  # noqa: PLR0913, PLR0917 - explicit reconciliation context
    bid: str,
    disp: str,
    valid_cards: list[str],
    valid_principles: list[str],
    had_rejected_card: bool,  # noqa: FBT001 - the flag is part of the function's contract
    new_unresolved: list[UnresolvedItem],
    warnings: list[StructuralError],
) -> tuple[BlockCoverage, bool]:
    if valid_cards or valid_principles:
        return (
            BlockCoverage(
                block_id=bid,
                disposition=cast("Disposition", disp),  # validated in the caller
                rule_refs=valid_cards,
                principle_refs=valid_principles,
                semantic_review="not_required",
            ),
            False,
        )
    if disp == "has_rules" or had_rejected_card:
        if had_rejected_card:
            code: ReasonCode = "ALL_CARDS_REJECTED"
            reason = "همه‌ی کارت‌های متصل به این بند در چک ساختاری رد یا غیرفعال شدند."
        else:
            code = "MISSING_FROM_EXTRACTION"
            reason = "با وجود برچسب has_rules، هیچ کارتی به این بند متصل نبود."
        new_unresolved.append(
            UnresolvedItem(block_ids=[bid], section_id=None, reason_code=code, reason=reason)
        )
        return (
            BlockCoverage(
                block_id=bid,
                disposition="unresolved",
                reason_code=code,
                reason=reason,
                semantic_review="not_required",
            ),
            had_rejected_card,
        )
    warnings.append(
        _err(
            "SUPPORTING_WITHOUT_VALID_REFS",
            f"Block {bid!r} marked supporting_only had no valid rule/principle refs; "
            "demoted to context_only",
        )
    )
    return BlockCoverage(block_id=bid, disposition="context_only"), False


def _reconcile_non_security(
    bid: str, raw: dict[str, Any], new_unresolved: list[UnresolvedItem]
) -> BlockCoverage:
    rcode = raw.get("reason_code")
    reason = raw.get("reason")
    has_valid_reason = (
        isinstance(rcode, str)
        and rcode in _VALID_REASON_CODES
        and isinstance(reason, str)
        and bool(reason.strip())
    )
    if has_valid_reason and isinstance(reason, str):
        return BlockCoverage(
            block_id=bid,
            disposition="non_security",
            reason_code=_parse_reason_code(rcode, "GENERAL_OVERVIEW"),
            reason=reason.strip()[:300],
            semantic_review="pending",
        )
    fallback_reason = "بند غیرامنیتی بدون کد دلیل یا توضیح معتبر بود و حل‌نشده ثبت شد."
    new_unresolved.append(
        UnresolvedItem(
            block_ids=[bid],
            section_id=None,
            reason_code="INSUFFICIENT_CONTEXT",
            reason=fallback_reason,
        )
    )
    return BlockCoverage(
        block_id=bid,
        disposition="unresolved",
        reason_code="INSUFFICIENT_CONTEXT",
        reason=fallback_reason,
    )


def _reconcile_existing_entry(  # noqa: PLR0917 - explicit reconciliation context
    raw: dict[str, Any],
    valid_cards: list[str],
    valid_principles: list[str],
    had_rejected_card: bool,  # noqa: FBT001 - the flag is part of the function's contract
    new_unresolved: list[UnresolvedItem],
    warnings: list[StructuralError],
) -> tuple[BlockCoverage, bool]:
    bid = str(raw["block_id"])
    disp = str(raw.get("disposition", "unresolved"))
    if disp not in _VALID_DISPOSITIONS:
        disp = "unresolved"
    if disp in {"has_rules", "supporting_only"}:
        return _reconcile_linked_entry(
            bid, disp, valid_cards, valid_principles, had_rejected_card, new_unresolved, warnings
        )
    if disp == "context_only":
        return BlockCoverage(block_id=bid, disposition="context_only"), False
    if disp == "non_security":
        return _reconcile_non_security(bid, raw, new_unresolved), False
    reason_text = str(raw.get("reason") or "").strip() or _UNRESOLVED_REASON
    cov = BlockCoverage(
        block_id=bid,
        disposition="unresolved",
        reason_code=_parse_reason_code(raw.get("reason_code"), "INSUFFICIENT_CONTEXT"),
        reason=reason_text.strip()[:300],
        semantic_review="not_required",
    )
    return cov, False


def _dedupe_raw_coverage(
    raw_coverage: list[Any], allowed: set[str]
) -> tuple[dict[str, dict[str, Any]], list[StructuralError]]:
    warnings: list[StructuralError] = []
    by_block: dict[str, dict[str, Any]] = {}
    for entry in raw_coverage:
        if not isinstance(entry, dict):
            warnings.append(_err("INVALID_COVERAGE_ENTRY", "Coverage entry must be an object"))
            continue
        bid = entry.get("block_id")
        if not isinstance(bid, str) or bid not in allowed:
            warnings.append(_err("UNKNOWN_BLOCK_ID", f"Coverage unknown block_id ignored: {bid!r}"))
            continue
        if bid in by_block:
            warnings.append(_err("DUPLICATE_COVERAGE_BLOCK", f"Duplicate coverage for {bid}"))
            continue
        by_block[bid] = entry
    return by_block, warnings


def _handle_missing_block(
    block: Block, new_unresolved: list[UnresolvedItem]
) -> tuple[BlockCoverage, int, int]:
    if block.structural:
        return BlockCoverage(block_id=block.id, disposition="context_only"), 1, 0
    reason = "این بند غیرساختاری در خروجی مرحله‌ی ۲ جا افتاده بود."
    new_unresolved.append(
        UnresolvedItem(
            block_ids=[block.id],
            section_id=None,
            reason_code="MISSING_FROM_EXTRACTION",
            reason=reason,
        )
    )
    cov = BlockCoverage(
        block_id=block.id,
        disposition="unresolved",
        reason_code="MISSING_FROM_EXTRACTION",
        reason=reason,
    )
    return cov, 0, 1


def reconcile_coverage(  # noqa: PLR0917 - every positional argument is needed
    blocks: list[Block],
    raw_coverage: list[dict[str, Any]],
    cards: list[dict[str, Any]],
    principles: list[dict[str, Any]],
    existing_unresolved: list[UnresolvedItem],
) -> CoverageResult:
    """Ensure 1-to-1 coverage with ``blocks.json`` and compute ``CoverageSummary``."""
    by_block, warnings = _dedupe_raw_coverage(raw_coverage, {b.id for b in blocks})
    valid_cards_map, valid_princ_map, rejected_blocks = _index_block_refs(cards, principles)
    unresolved_by_block: dict[str, UnresolvedItem] = {}
    for item in existing_unresolved:
        for block_id in item.block_ids:
            unresolved_by_block.setdefault(block_id, item)
    reconciled: list[BlockCoverage] = []
    new_unresolved: list[UnresolvedItem] = []
    auto_structural = 0
    missing_non_structural = 0
    demoted_rejected = 0

    for block in blocks:
        raw_entry = by_block.get(block.id)
        if raw_entry is None:
            cov, add_struct, add_non_struct = _handle_missing_block(block, new_unresolved)
            auto_structural += add_struct
            missing_non_structural += add_non_struct
            reconciled.append(cov)
            continue
        cov, was_demoted = _reconcile_existing_entry(
            raw_entry,
            valid_cards_map.get(block.id, []),
            valid_princ_map.get(block.id, []),
            block.id in rejected_blocks,
            new_unresolved,
            warnings,
        )
        unresolved = unresolved_by_block.get(block.id)
        if unresolved is not None and not block.structural and cov.disposition == "context_only":
            cov = BlockCoverage(
                block_id=block.id,
                disposition="unresolved",
                reason_code=unresolved.reason_code,
                reason=unresolved.reason.strip() or _UNRESOLVED_REASON,
            )
        demoted_rejected += int(was_demoted)
        reconciled.append(cov)

    summary = _build_coverage_summary(
        reconciled, auto_structural, missing_non_structural, demoted_rejected
    )
    return CoverageResult(
        block_coverage=reconciled,
        unresolved_items=[*existing_unresolved, *new_unresolved],
        summary=summary,
        warnings=warnings,
    )
