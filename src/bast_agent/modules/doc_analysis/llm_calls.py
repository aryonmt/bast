"""Calls of stage 2 to the model: retries of invalid answers and timeouts, and raw records."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from bast_agent.domain.business_model import RawCallRecord, SectionExtractionPayload
from bast_agent.modules.stage import RunCancelled
from bast_agent.ports.llm_provider import (
    LlmOutputInvalidError,
    LlmRequest,
    LlmUnavailableError,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from bast_agent.modules.doc_analysis.call_progress import CallProgress
    from bast_agent.modules.doc_analysis.s02_extract import ExtractLimits
    from bast_agent.modules.doc_analysis.stage_state import CallPlan
    from bast_agent.ports.llm_provider import LlmProvider, LlmResponse


class BatchCaller:
    """Sends the batches of one run; keeps the attempts of each call in ``call_progress``."""

    def __init__(
        self,
        llm: LlmProvider,
        limits: ExtractLimits,
        progress: CallProgress,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> None:
        """Bind the model, the limits, the live progress log and the cancel signal of one run."""
        self._llm = llm
        self._limits = limits
        self._progress = progress
        self._is_cancelled = is_cancelled

    def call(
        self, plan: CallPlan
    ) -> tuple[LlmResponse[SectionExtractionPayload] | None, RawCallRecord]:
        """Send one batch, retrying invalid answers and timeouts within their own budgets."""
        errors: list[str] = []
        invalid_left = self._limits.max_retries + 1
        unavailable_left = self._limits.unavailable_retries + 1
        raw: str | None = None
        attempts = 0
        while True:
            if self._is_cancelled is not None and self._is_cancelled():
                raise RunCancelled
            attempts += 1
            index = self._progress.start(plan.batch_id, plan.pass_name, attempts)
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
                raw = exc.raw_text or raw
                errors.append(f"attempt {attempts}: {exc}")
                self._progress.finish(index, "invalid", str(exc))
                invalid_left -= 1
                if invalid_left == 0:
                    return None, self._record(
                        plan,
                        attempts=attempts,
                        outcome="invalid_output",
                        errors=errors,
                        raw_output=raw,
                    )
            except LlmUnavailableError as exc:
                errors.append(f"attempt {attempts}: {exc}")
                self._progress.finish(index, "unavailable", str(exc))
                unavailable_left -= 1
                if unavailable_left == 0:
                    return None, self._record(
                        plan, attempts=attempts, outcome="unavailable", errors=errors
                    )
            else:
                self._progress.finish(index, "ok")
                return resp, self._record(
                    plan, attempts=attempts, outcome="ok", errors=errors, resp=resp
                )

    def _record(
        self,
        plan: CallPlan,
        *,
        attempts: int,
        outcome: Literal["ok", "invalid_output", "unavailable"],
        errors: list[str],
        resp: LlmResponse[SectionExtractionPayload] | None = None,
        raw_output: str | None = None,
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
            raw_output=resp.raw_text if resp else raw_output,
            validation_errors=errors,
        )
