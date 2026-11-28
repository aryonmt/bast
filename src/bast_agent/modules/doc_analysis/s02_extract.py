"""Stage 2 (``s02_extract``): two-pass business model extraction from ``blocks.json``.

Pass 1 sends each batch of blocks to Model A and keeps its structured output, with ids prefixed
by the batch id. Pass 2 consolidates those outputs when there is more than one batch or an
oversized block. Every call is recorded in ``model.raw.json``; failures become unresolved items,
never a PASS.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from bast_agent.domain.blocks import DocumentBlocks
from bast_agent.domain.business_model import (
    BusinessModel,
    ExtractionMetadata,
    ExtractionRawLog,
    RawCallRecord,
    SectionExtractionPayload,
)
from bast_agent.domain.run import StageResult
from bast_agent.modules.doc_analysis.chunking import (
    ChunkingConfig,
    ExtractionBatch,
    build_extraction_batches,
)
from bast_agent.modules.doc_analysis.fallbacks import failed_batch_payload, merge_prefixed_fallback
from bast_agent.modules.doc_analysis.model_report import render_model_report_fa
from bast_agent.modules.doc_analysis.prefixing import prefix_section_payload
from bast_agent.modules.doc_analysis.prompts import (
    PASS1_SYSTEM_PROMPT,
    PASS2_SYSTEM_PROMPT,
    PROMPT_VERSION,
    build_pass1_user_prompt,
    build_pass2_user_prompt,
    compute_prompt_hash,
)
from bast_agent.modules.doc_analysis.stage_state import CallPlan, Collected
from bast_agent.modules.doc_analysis.validation import normalize_and_validate_payload
from bast_agent.ports.llm_provider import (
    LlmOutputInvalidError,
    LlmProvider,
    LlmRequest,
    LlmResponse,
    LlmUnavailableError,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from bast_agent.domain.request import RunRequest
    from bast_agent.modules.stage import StageContext


@dataclass(frozen=True, slots=True)
class ExtractLimits:
    """Execution bounds for stage 2 extraction."""

    chunking: ChunkingConfig = field(default_factory=ChunkingConfig)
    max_retries: int = 2
    temperature: float = 0.0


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
    ) -> None:
        """Store the collaborators."""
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

        raw_calls: list[RawCallRecord] = []
        prefixed: list[tuple[str, SectionExtractionPayload]] = []
        errors: list[str] = []
        last_meta: tuple[str, str, str] = ("unknown", "unknown", "")
        unavailable = 0

        for batch in batches:
            user_prompt = build_pass1_user_prompt(batch)
            plan = CallPlan(
                pass_name="pass1_section",  # noqa: S106 - pass name, not a credential
                batch_id=batch.batch_id,
                block_ids=list(batch.block_ids),
                oversized_counts={k: len(v) for k, v in batch.oversized_chunks.items()},
                system_prompt=PASS1_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                prompt_hash=compute_prompt_hash(PASS1_SYSTEM_PROMPT, user_prompt),
            )
            resp, record = self._call(plan)
            raw_calls.append(record)
            if resp is None:
                if record.outcome == "unavailable":
                    unavailable += 1
                errors.extend(record.validation_errors)
                prefixed.append((batch.batch_id, failed_batch_payload(batch)))
                continue
            last_meta = (resp.model, resp.model_version, plan.prompt_hash)
            validated = normalize_and_validate_payload(
                resp.parsed, list(batch.blocks), section_id=batch.batch_id
            )
            errors.extend(validated.errors)
            prefixed.append(
                (batch.batch_id, prefix_section_payload(validated.payload, batch.batch_id))
            )

        if batches and unavailable == len(batches):
            msg = "LLM provider unavailable for all extraction batches"
            raise LlmUnavailableError(msg)

        final_payload, last_meta = self._consolidate(
            doc_blocks=doc_blocks,
            batches=batches,
            prefixed=prefixed,
            raw_calls=raw_calls,
            errors=errors,
            last_meta=last_meta,
        )
        validated_final = normalize_and_validate_payload(final_payload, list(doc_blocks.blocks))
        errors.extend(validated_final.errors)
        collected = Collected(
            payload=validated_final.payload,
            raw_calls=raw_calls,
            errors=errors,
            last_meta=last_meta,
            batch_count=len(batches),
        )
        return self._store(doc_blocks, ctx, collected)

    def _consolidate(
        self,
        *,
        doc_blocks: DocumentBlocks,
        batches: list[ExtractionBatch],
        prefixed: list[tuple[str, SectionExtractionPayload]],
        raw_calls: list[RawCallRecord],
        errors: list[str],
        last_meta: tuple[str, str, str],
    ) -> tuple[SectionExtractionPayload, tuple[str, str, str]]:
        needs_pass2 = len(batches) > 1 or any(b.oversized_chunks for b in batches)
        if not needs_pass2 and prefixed:
            return prefixed[0][1], last_meta
        user_prompt = build_pass2_user_prompt(prefixed)
        plan = CallPlan(
            pass_name="pass2_consolidation",  # noqa: S106 - pass name, not a credential
            batch_id="consolidation",
            block_ids=[b.id for b in doc_blocks.blocks],
            oversized_counts={},
            system_prompt=PASS2_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            prompt_hash=compute_prompt_hash(PASS2_SYSTEM_PROMPT, user_prompt),
        )
        resp, record = self._call(plan)
        raw_calls.append(record)
        if resp is not None:
            return resp.parsed, (resp.model, resp.model_version, plan.prompt_hash)
        errors.extend(record.validation_errors)
        return merge_prefixed_fallback(prefixed, list(doc_blocks.blocks)), last_meta

    def _call(
        self, plan: CallPlan
    ) -> tuple[LlmResponse[SectionExtractionPayload] | None, RawCallRecord]:
        errors: list[str] = []
        attempts = 0
        for attempts in range(1, 2 + self._limits.max_retries):
            request = LlmRequest(
                system_prompt=plan.system_prompt,
                user_prompt=plan.user_prompt,
                response_schema=SectionExtractionPayload,
                temperature=self._limits.temperature,
                purpose=plan.pass_name,
            )
            try:
                resp = self._llm.generate_structured(request)
            except LlmOutputInvalidError as exc:
                errors.append(f"attempt {attempts}: {exc}")
                continue
            except LlmUnavailableError as exc:
                errors.append(f"attempt {attempts}: {exc}")
                return None, self._record(
                    plan, attempts=attempts, outcome="unavailable", errors=errors
                )
            return resp, self._record(
                plan, attempts=attempts, outcome="ok", errors=errors, resp=resp
            )
        return None, self._record(plan, attempts=attempts, outcome="invalid_output", errors=errors)

    def _record(
        self,
        plan: CallPlan,
        *,
        attempts: int,
        outcome: Literal["ok", "invalid_output", "unavailable"],
        errors: list[str],
        resp: LlmResponse[SectionExtractionPayload] | None = None,
    ) -> RawCallRecord:
        return RawCallRecord(
            pass_name=plan.pass_name,
            batch_id=plan.batch_id,
            block_ids=plan.block_ids,
            oversized_chunk_counts=plan.oversized_counts,
            prompt_hash=plan.prompt_hash,
            temperature=self._limits.temperature,
            model=resp.model if resp else None,
            model_version=resp.model_version if resp else None,
            attempts=attempts,
            duration_ms=resp.duration_ms if resp else 0,
            outcome=outcome,
            raw_output=resp.raw_text if resp else None,
            validation_errors=errors,
        )

    def _store(
        self,
        doc_blocks: DocumentBlocks,
        ctx: StageContext,
        collected: Collected,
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
                "entities": len(model.entities),
                "roles": len(model.business_roles),
                "cards": len(model.cards),
                "explicit_principles": len(model.explicit_principles),
                "unresolved_blocks": unresolved_blocks,
                "validation_errors": len(collected.errors),
            },
        )
