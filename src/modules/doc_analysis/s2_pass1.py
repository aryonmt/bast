"""Pass 1 for one batch: one model call, one targeted re-extraction of unresolved blocks at most.

Batches are independent of each other, so the stage runs them in parallel (see ``PASS1_WORKERS``).
Each batch returns its own records and section output; the stage puts them together in batch order.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from src.domain.business_model import RawCallRecord, SectionExtractionPayload
from src.domain.s2_dropped_items import dropped_source_blocks
from src.modules.doc_analysis.s2_consolidation import _normal_name, _replace_refs
from src.modules.doc_analysis.s2_fallbacks import failed_batch_payload
from src.modules.doc_analysis.s2_llm_calls import targeted_plan
from src.modules.doc_analysis.s2_prefixing import prefix_section_payload
from src.modules.doc_analysis.s2_prompts import (
    PASS1_SYSTEM_PROMPT,
    build_pass1_user_prompt,
    compute_prompt_hash,
)
from src.modules.doc_analysis.s2_reference_salvage import (
    drop_invalid_references,
    mark_blocks_with_lost_rules,
)
from src.modules.doc_analysis.s2_stage_state import CallPlan
from src.modules.doc_analysis.s2_validation import normalize_and_validate_payload

if TYPE_CHECKING:
    from collections.abc import Callable

    from src.modules.doc_analysis.s2_chunking import ExtractionBatch
    from src.modules.doc_analysis.s2_llm_calls import BatchCaller

PASS1_WORKERS = 3
RETRY_PREFIX = "r1"


@dataclass
class BatchResult:
    """What one batch contributed to the stage.

    Attributes:
        records: Raw call records of this batch (first call and any targeted retry).
        errors: Validation and call errors of this batch.
        section: ``(batch_id, payload)``; the failed-batch payload when the batch got no answer.
        meta: ``(model, model_version, prompt_hash)`` of the answer used, or ``None``.
        unavailable: True when the batch ended because the model was unavailable.
    """

    records: list[RawCallRecord] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    section: tuple[str, SectionExtractionPayload] | None = None
    meta: tuple[str, str, str] | None = None
    unavailable: bool = False


def _claimed_blocks(payload: SectionExtractionPayload) -> set[str]:
    """The blocks the answer says carry rules; the marking keeps those that no card cites."""
    return {c.block_id for c in payload.block_coverage if c.disposition == "has_rules"}


def _strings_in(value: object) -> set[str]:
    """Every string inside a JSON tree (used to find the ids a card refers to)."""
    if isinstance(value, str):
        return {value}
    if isinstance(value, list):
        return set().union(*(_strings_in(item) for item in value)) if value else set()
    if isinstance(value, dict):
        return set().union(*(_strings_in(item) for item in value.values())) if value else set()
    return set()


def _merge_retry_payload(
    base: SectionExtractionPayload,
    retry: SectionExtractionPayload,
    retried_blocks: set[str],
) -> SectionExtractionPayload:
    """Add the cards the targeted retry wrote for the unresolved blocks, without touching ``base``.

    The retry numbers its ids from the start again, so its ids are namespaced with ``r1`` first:
    they cannot collide with the base answer. Entities, roles and fields that have the same name as
    a base item are mapped onto that item; new ones are added. Base cards and coverage stay as they
    are, except that a retried block takes the retry's coverage when the retry resolved it.
    """
    namespaced = prefix_section_payload(retry, RETRY_PREFIX).model_dump(mode="json")
    base_dump = base.model_dump(mode="json")
    remap: dict[str, str] = {}
    for key in ("entities", "business_roles"):
        base_ids = {_normal_name(str(i["name"])): str(i["local_id"]) for i in base_dump[key]}
        for item in namespaced[key]:
            match = base_ids.get(_normal_name(str(item["name"])))
            if match is not None:
                remap[str(item["local_id"])] = match
    # A field is the same field only on the same entity: two "مبلغ" fields never merge.
    base_fields = {
        (str(f["entity_ref"]), _normal_name(str(f["name"]))): str(f["local_id"])
        for f in base_dump["business_fields"]
    }
    for item in namespaced["business_fields"]:
        entity = remap.get(str(item["entity_ref"]), str(item["entity_ref"]))
        match = base_fields.get((entity, _normal_name(str(item["name"]))))
        if match is not None:
            remap[str(item["local_id"])] = match
    cards = [c for c in namespaced["cards"] if set(c["source_blocks"]) & retried_blocks]
    principles = [
        p for p in namespaced["explicit_principles"] if set(p["source_blocks"]) & retried_blocks
    ]
    if not cards and not principles:
        return base
    # Keep items referenced directly by kept cards/principles, plus entities owned by kept fields.
    referenced = _strings_in(cards) | _strings_in(principles)
    kept_fields = [
        item
        for item in namespaced["business_fields"]
        if str(item["local_id"]) not in remap and str(item["local_id"]) in referenced
    ]
    referenced |= {
        str(item["entity_ref"]) for item in kept_fields if isinstance(item.get("entity_ref"), str)
    }
    new_items = {
        key: [
            i
            for i in namespaced[key]
            if str(i["local_id"]) not in remap and str(i["local_id"]) in referenced
        ]
        for key in ("entities", "business_roles", "business_fields")
    }
    retry_cov = {c["block_id"]: c for c in namespaced["block_coverage"]}
    coverage = []
    for entry in base_dump["block_coverage"]:
        new = retry_cov.get(entry["block_id"])
        takes_retry = entry["block_id"] in retried_blocks and new is not None
        if takes_retry and new["disposition"] != "unresolved":  # type: ignore[index]
            coverage.append(_replace_refs(new, remap))
        else:
            coverage.append(entry)
    merged = {
        **base_dump,
        **{key: base_dump[key] + _replace_refs(new_items[key], remap) for key in new_items},
        "cards": base_dump["cards"] + _replace_refs(cards, remap),
        "explicit_principles": base_dump["explicit_principles"] + _replace_refs(principles, remap),
        "block_coverage": coverage,
    }
    return SectionExtractionPayload.model_validate(merged)


def extract_batches(
    caller: BatchCaller,
    batches: list[ExtractionBatch],
    document_roles: tuple[str, ...],
    *,
    on_record: Callable[[RawCallRecord], None] | None = None,
) -> list[BatchResult]:
    """Extract batches with bounded concurrency, returning results in batch order."""
    lock = threading.Lock()

    def _emit(rec: RawCallRecord) -> None:
        if on_record is not None:
            with lock:
                on_record(rec)

    with ThreadPoolExecutor(max_workers=PASS1_WORKERS) as pool:
        futures = [
            pool.submit(extract_batch, caller, batch, document_roles, on_record=_emit)
            for batch in batches
        ]
        try:
            return [future.result() for future in futures]
        except BaseException:
            for future in futures:
                future.cancel()
            raise


def extract_batch(
    caller: BatchCaller,
    batch: ExtractionBatch,
    document_roles: tuple[str, ...] = (),
    *,
    on_record: Callable[[RawCallRecord], None] | None = None,
) -> BatchResult:
    """Send one batch to the model and validate its answer; retry only unresolved blocks once."""
    result = BatchResult()
    user_prompt = build_pass1_user_prompt(batch, document_roles=document_roles)
    plan = CallPlan(
        pass_name="pass1_section",  # noqa: S106 - pass name, not a credential
        batch_id=batch.batch_id,
        block_ids=list(batch.block_ids),
        oversized_counts={k: len(v) for k, v in batch.oversized_chunks.items()},
        system_prompt=PASS1_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        prompt_hash=compute_prompt_hash(PASS1_SYSTEM_PROMPT, user_prompt),
    )
    resp, record = caller.call(
        plan, SectionExtractionPayload, post_validate=drop_invalid_references
    )
    result.records.append(record)
    if on_record is not None:
        on_record(record)
    if resp is None:
        result.unavailable = record.outcome == "unavailable"
        result.errors.extend(record.validation_errors)
        result.section = (batch.batch_id, failed_batch_payload(batch))
        return result

    result.meta = (resp.model, resp.model_version, plan.prompt_hash)
    validated = normalize_and_validate_payload(
        mark_blocks_with_lost_rules(
            resp.parsed,
            dropped_source_blocks(resp.raw_text, resp.dropped) | _claimed_blocks(resp.parsed),
        ),
        list(batch.blocks),
        section_id=batch.batch_id,
    )
    unresolved = [
        (item.block_id, item.reason or str(item.reason_code or "no reason given"))
        for item in validated.payload.block_coverage
        if item.disposition == "unresolved"
    ]
    if unresolved:
        # One targeted re-extraction of those blocks, with the previous reasons.
        resp2, record2 = caller.call(
            targeted_plan(plan, unresolved, record.validation_errors),
            SectionExtractionPayload,
            post_validate=drop_invalid_references,
        )
        result.records.append(record2)
        if on_record is not None:
            on_record(record2)
        if resp2 is not None:
            retried_ids = {block_id for block_id, _ in unresolved}
            retry_payload = mark_blocks_with_lost_rules(
                resp2.parsed,
                dropped_source_blocks(resp2.raw_text, resp2.dropped)
                | _claimed_blocks(resp2.parsed),
            )
            merged = _merge_retry_payload(validated.payload, retry_payload, retried_ids)
            validated = normalize_and_validate_payload(
                merged, list(batch.blocks), section_id=batch.batch_id
            )
            result.meta = (resp2.model, resp2.model_version, plan.prompt_hash)
    result.errors.extend(validated.errors)
    result.section = (batch.batch_id, prefix_section_payload(validated.payload, batch.batch_id))
    return result
