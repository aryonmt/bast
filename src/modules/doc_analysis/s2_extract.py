"""Stage 2 (``s02_extract``): two-pass business model extraction from ``blocks.json``.

Pass 1 sends each batch of blocks to Model A and keeps its structured output, with ids prefixed
by the batch id. Pass 2 consolidates those outputs when there is more than one successful batch
or an oversized block. Every call is recorded in ``model.raw.json``; failures become unresolved
items, never a PASS.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.domain.blocks import DocumentBlocks
from src.domain.business_model import (
    BusinessModel,
    ExtractionMetadata,
    ExtractionRawLog,
    RawCallRecord,
    SectionExtractionPayload,
)
from src.domain.run import StageResult
from src.kernel.errors import Stage2DocumentMismatchError
from src.modules.doc_analysis.call_progress import CallProgress
from src.modules.doc_analysis.model_report import render_model_report_fa
from src.modules.doc_analysis.s2_card_links import run_card_link_patch
from src.modules.doc_analysis.s2_chunking import (
    ExtractionBatch,
    build_extraction_batches,
)
from src.modules.doc_analysis.s2_consolidation import (
    PatchError,
    concatenate,
    merge_sections,
    run_patch,
)
from src.modules.doc_analysis.s2_fallbacks import merge_prefixed_fallback
from src.modules.doc_analysis.s2_finalize import finalize_extraction
from src.modules.doc_analysis.s2_llm_calls import BatchCaller
from src.modules.doc_analysis.s2_pass1 import extract_batches
from src.modules.doc_analysis.s2_patch_apply import apply_patch
from src.modules.doc_analysis.s2_prompts import (
    PROMPT_VERSION,
)
from src.modules.doc_analysis.s2_role_hints import declared_role_names
from src.modules.doc_analysis.s2_stage_state import Collected
from src.modules.doc_analysis.s2_validation import normalize_and_validate_payload
from src.modules.doc_analysis.s2_vocabulary_concurrent import consolidate_vocabulary
from src.modules.stage import RunCancelled
from src.ports.llm_provider import (
    LlmFailureLimitError,
    LlmProvider,
    LlmUnavailableError,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from src.domain.request import RunRequest
    from src.modules.doc_analysis.s2_extract_limits import ExtractLimits
    from src.modules.stage import StageContext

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
        if doc_blocks.run_id != ctx.run_id:
            msg = "blocks.json belongs to a different run"
            raise Stage2DocumentMismatchError(msg)
        batches = build_extraction_batches(list(doc_blocks.blocks), self._limits.chunking)
        ctx.log(
            self.name,
            f"سند به {len(batches)} دسته تقسیم شد؛ شروع گذر 1 (استخراج اولیه کارتها)...",
            level="running",
            details={"blocks": len(doc_blocks.blocks), "batches": len(batches)},
        )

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
        except (LlmFailureLimitError, LlmUnavailableError, RunCancelled):
            # Keep every answer received so far, so a stopped run can still be diagnosed.
            partial = ExtractionRawLog(
                run_id=doc_blocks.run_id,
                document_hash=doc_blocks.document_hash,
                calls=list(self._caller.completed_records),
            )
            ctx.write_json(PARTIAL_RAW_ARTIFACT, self._redact(partial.model_dump(mode="json")))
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

        results = extract_batches(
            self._caller,
            batches,
            declared_role_names(doc_blocks.blocks),
            on_record=raw_calls.append,
        )
        for result in results:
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
            payload=finalize_extraction(validated_final.payload, doc_blocks.blocks, errors),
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
        combined = merge_sections([("all", combined)])
        combined = consolidate_vocabulary(
            self._caller, doc_blocks, combined, raw_calls=raw_calls, errors=errors
        )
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
