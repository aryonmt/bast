"""Stage 2 (``s02_extract``): two-pass business model extraction from ``blocks.json``.

Pass 1 sends each batch of blocks to Model A and keeps its structured output, with ids prefixed
by the batch id. Pass 2 consolidates those outputs when there is more than one successful batch
or an oversized block. Every call is recorded in ``model.raw.json``; failures become unresolved
items, never a PASS.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from bast_agent.domain.blocks import DocumentBlocks
from bast_agent.domain.business_model import (
    BusinessModel,
    ExtractionMetadata,
    ExtractionRawLog,
    RawCallRecord,
    SectionExtractionPayload,
)
from bast_agent.domain.run import StageResult
from bast_agent.modules.doc_analysis.call_progress import CallProgress
from bast_agent.modules.doc_analysis.card_links import run_card_link_patch
from bast_agent.modules.doc_analysis.chunking import (
    ExtractionBatch,
    build_extraction_batches,
)
from bast_agent.modules.doc_analysis.consolidation import (
    PatchError,
    concatenate,
    merge_sections,
    run_patch,
)
from bast_agent.modules.doc_analysis.fallbacks import merge_prefixed_fallback
from bast_agent.modules.doc_analysis.finalize import finalize_payload, strip_unknown_blocks
from bast_agent.modules.doc_analysis.llm_calls import BatchCaller
from bast_agent.modules.doc_analysis.model_report import render_model_report_fa
from bast_agent.modules.doc_analysis.pass1 import PASS1_WORKERS, BatchResult, extract_batch
from bast_agent.modules.doc_analysis.patch_apply import apply_patch
from bast_agent.modules.doc_analysis.prompts import (
    PROMPT_VERSION,
)
from bast_agent.modules.doc_analysis.stage_state import Collected
from bast_agent.modules.doc_analysis.validation import normalize_and_validate_payload
from bast_agent.modules.doc_analysis.vocabulary import VOCABULARY_ORDER, run_vocabulary_patch
from bast_agent.ports.llm_provider import (
    LlmFailureLimitError,
    LlmProvider,
    LlmUnavailableError,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from bast_agent.domain.request import RunRequest
    from bast_agent.modules.doc_analysis.extract_limits import ExtractLimits
    from bast_agent.modules.stage import StageContext


PARTIAL_RAW_ARTIFACT = "model.raw.partial.json"


class ExtractStage:
    """Stage 2 implementation: writes ``model.raw.json``, ``model.json`` and ``model_report.md``.

    Args:
        llm: Vendor-neutral ``LlmProvider`` port for Model A.
        limits: Chunking, retry and temperature configuration.
        redact: Secret redactor applied to every artifact before it is written.
    """

    name: str = "s02_extract"

    def __init__(
        self,
        llm: LlmProvider,
        limits: ExtractLimits,
        redact: Callable[[object], object],
        model_name: str = "unknown",
    ) -> None:
        """Store the collaborators; ``model_name`` labels calls that produced no answer."""
        self._model_name = model_name
        self._llm = llm
        self._limits = limits
        self._redact = redact

    def run(self, request: RunRequest, ctx: StageContext) -> StageResult:
        """Run the two passes on ``blocks.json`` and store the outputs.

        Args:
            request: Run request; unused, because the blocks come from ``blocks.json``.
            ctx: Run-scoped storage context.

        Returns:
            ``StageResult`` referencing ``model.raw.json``, ``model.json`` and ``model_report.md``.

        Raises:
            LlmUnavailableError: If every Pass 1 batch fails because the model is unavailable.
        """
        del request
        doc_blocks = DocumentBlocks.model_validate_json(
            ctx.store.read_text(ctx.run_id, "blocks.json")
        )
        batches = build_extraction_batches(list(doc_blocks.blocks), self._limits.chunking)

        self._caller = BatchCaller(
            self._llm,
            self._limits,
            CallProgress(ctx.store, ctx.run_id, lambda text: str(self._redact(text))),
            ctx.is_cancelled,
            self._model_name,
        )
        raw_calls: list[RawCallRecord] = []
        try:
            return self._run_passes(ctx, doc_blocks, batches, raw_calls)
        except (LlmFailureLimitError, LlmUnavailableError):
            # Keep every answer received so far, so a stopped run can still be diagnosed.
            partial = ExtractionRawLog(
                run_id=doc_blocks.run_id,
                document_hash=doc_blocks.document_hash,
                calls=raw_calls,
            )
            ctx.write_json(PARTIAL_RAW_ARTIFACT, self._redact(partial.model_dump(mode="json")))
            raise

    def _extract_all(self, batches: list[ExtractionBatch]) -> list[BatchResult]:
        """Run Pass 1 on every batch, ``PASS1_WORKERS`` at a time, results in batch order."""
        with ThreadPoolExecutor(max_workers=PASS1_WORKERS) as pool:
            futures = [pool.submit(extract_batch, self._caller, batch) for batch in batches]
            try:
                return [future.result() for future in futures]
            except BaseException:
                for future in futures:
                    future.cancel()
                raise

    def _run_passes(
        self,
        ctx: StageContext,
        doc_blocks: DocumentBlocks,
        batches: list[ExtractionBatch],
        raw_calls: list[RawCallRecord],
    ) -> StageResult:
        prefixed: list[tuple[str, SectionExtractionPayload]] = []
        errors: list[str] = []
        last_meta: tuple[str, str, str] = ("unknown", "unknown", "")
        unavailable = 0
        ok_batches = 0

        results = self._extract_all(batches)
        for result in results:
            raw_calls.extend(result.records)
            errors.extend(result.errors)
            if result.meta is not None:
                ok_batches += 1
                last_meta = result.meta
            else:
                unavailable += int(result.unavailable)
            if result.section is None:  # every batch sets a section; kept for the type checker
                continue
            prefixed.append(result.section)

        if batches and unavailable == len(batches):
            msg = "LLM provider unavailable for all extraction batches"
            raise LlmUnavailableError(msg)

        final_payload, last_meta = self._consolidate(
            doc_blocks=doc_blocks,
            prefixed=prefixed,
            raw_calls=raw_calls,
            errors=errors,
            last_meta=last_meta,
            ok_batches=ok_batches,
        )
        validated_final = normalize_and_validate_payload(final_payload, list(doc_blocks.blocks))
        errors.extend(validated_final.errors)
        collected = Collected(
            payload=finalize_payload(
                strip_unknown_blocks(validated_final.payload, {b.id for b in doc_blocks.blocks})
            ),
            raw_calls=raw_calls,
            errors=errors,
            last_meta=last_meta,
            batch_count=len(batches),
        )
        return self._store(doc_blocks, ctx, collected, ok_batches=ok_batches)

    def _consolidate(
        self,
        *,
        doc_blocks: DocumentBlocks,
        prefixed: list[tuple[str, SectionExtractionPayload]],
        raw_calls: list[RawCallRecord],
        errors: list[str],
        last_meta: tuple[str, str, str],
        ok_batches: int,
    ) -> tuple[SectionExtractionPayload, tuple[str, str, str]]:
        blocks = list(doc_blocks.blocks)
        needs_pass2 = ok_batches >= 1
        if not needs_pass2:
            if len(prefixed) == 1:
                return prefixed[0][1], last_meta
            return merge_prefixed_fallback(prefixed, blocks), last_meta
        # The model returns a small patch (merges and links); code applies it. When no valid
        # patch comes back, the sections are merged by name without the model.
        patch, meta = run_patch(self._caller, doc_blocks, prefixed, raw_calls, errors)
        combined = concatenate(prefixed)
        if patch is not None:
            # Fields and limit links have their own calls; this patch must not touch them.
            patch = patch.model_copy(update={"field_merges": [], "card_links": []})
            try:
                combined, skipped = apply_patch(combined, patch)
                errors.extend(f"pass 2: {message}" for message in skipped)
            except PatchError as exc:
                errors.append(f"pass 2 patch rejected: {exc}")
                combined = concatenate(prefixed)
                meta = last_meta
        else:
            meta = last_meta
        # Vocabulary passes: one small call per kind merges duplicates document-wide. Each call
        # sees the result of the previous one, so a field merge follows the entity merges.
        # Same-name entities and roles are one item by definition; merging them first lets the
        # field pass see the merged entities.
        combined = merge_sections([("all", combined)])
        for kind in VOCABULARY_ORDER:
            vocab = run_vocabulary_patch(
                self._caller, doc_blocks, [("all", combined)], raw_calls, errors, kind
            )
            if vocab is None:
                continue
            try:
                combined, skipped = apply_patch(combined, vocab)
                errors.extend(f"vocabulary {kind}: {message}" for message in skipped)
            except PatchError as exc:
                errors.append(f"vocabulary {kind} patch rejected: {exc}")
        # Limit links get their own small call: in the big patch they were often left empty.
        links = run_card_link_patch(self._caller, doc_blocks, combined, raw_calls, errors)
        if links is not None:
            try:
                combined, skipped = apply_patch(combined, links)
                errors.extend(f"card links: {message}" for message in skipped)
            except PatchError as exc:
                errors.append(f"card links patch rejected: {exc}")
        return merge_sections([("all", combined)]), meta

    def _store(
        self,
        doc_blocks: DocumentBlocks,
        ctx: StageContext,
        collected: Collected,
        *,
        ok_batches: int,
    ) -> StageResult:
        payload, last_meta = collected.payload, collected.last_meta
        model = BusinessModel(
            run_id=doc_blocks.run_id,
            document_hash=doc_blocks.document_hash,
            entities=payload.entities,
            business_roles=payload.business_roles,
            business_fields=payload.business_fields,
            cards=payload.cards,
            explicit_principles=payload.explicit_principles,
            block_coverage=payload.block_coverage,
            unresolved_items=payload.unresolved_items,
            extraction_metadata=ExtractionMetadata(
                model=last_meta[0],
                model_version=last_meta[1],
                prompt_hash=last_meta[2],
                temperature=self._limits.temperature,
                prompt_version=PROMPT_VERSION,
            ),
        )
        raw_log = ExtractionRawLog(
            run_id=doc_blocks.run_id,
            document_hash=doc_blocks.document_hash,
            calls=collected.raw_calls,
        )
        report = str(self._redact(render_model_report_fa(model, collected.errors)))
        raw_ref = ctx.write_json("model.raw.json", self._redact(raw_log.model_dump(mode="json")))
        model_ref = ctx.write_json("model.json", self._redact(model.model_dump(mode="json")))
        report_ref = ctx.write_text("model_report.md", report)
        unresolved_blocks = sum(
            1 for cov in model.block_coverage if cov.disposition == "unresolved"
        )
        return StageResult(
            stage=self.name,
            artifacts=(raw_ref, model_ref, report_ref),
            summary={
                "batches": collected.batch_count,
                "ok_batches": ok_batches,
                "failed_batches": collected.batch_count - ok_batches,
                "entities": len(model.entities),
                "roles": len(model.business_roles),
                "cards": len(model.cards),
                "explicit_principles": len(model.explicit_principles),
                "unresolved_blocks": unresolved_blocks,
                "validation_errors": len(collected.errors),
            },
        )
