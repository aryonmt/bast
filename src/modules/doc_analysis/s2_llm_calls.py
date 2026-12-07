"""Calls of stage 2 to the model: retries of invalid answers and timeouts, and raw records."""

from __future__ import annotations

import threading
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

from src.domain.business_model import RawCallRecord
from src.modules.doc_analysis.s2_prompts import compute_prompt_hash
from src.modules.stage import RunCancelled
from src.ports.llm_provider import (
    LlmFailureLimitError,
    LlmOutputInvalidError,
    LlmRequest,
    LlmUnavailableError,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from pydantic import BaseModel

    from src.modules.doc_analysis.call_progress import CallProgress
    from src.modules.doc_analysis.s2_extract_limits import ExtractLimits
    from src.modules.doc_analysis.s2_stage_state import CallPlan
    from src.ports.llm_provider import LlmProvider, LlmResponse


_MAX_DROP_NOTES = 8


def _clean_references(
    resp: LlmResponse[Any],
    post_validate: Callable[[Any], tuple[Any, list[str]]] | None,
) -> tuple[LlmResponse[Any], list[str]]:
    """Drop the items whose references do not resolve; return the cleaned answer and the notes."""
    if post_validate is None:
        return resp, []
    cleaned, notes = post_validate(resp.parsed)
    return replace(resp, parsed=cleaned), notes


class BatchCaller:
    """Sends the batches of one run; keeps the attempts of each call in ``call_progress``."""

    def __init__(  # noqa: PLR0917 - constructor of one caller, every argument is needed
        self,
        llm: LlmProvider,
        limits: ExtractLimits,
        progress: CallProgress,
        is_cancelled: Callable[[], bool] | None = None,
        model_name: str = "unknown",
    ) -> None:
        """Bind the model, the limits, the live progress log and the cancel signal of one run."""
        self._llm = llm
        self._limits = limits
        self._progress = progress
        self._is_cancelled = is_cancelled
        self._failed_attempts = 0
        self._aborted = False
        self._lock = threading.Lock()
        self._model_name = model_name
        self._completed_records: list[RawCallRecord] = []

    @property
    def completed_records(self) -> tuple[RawCallRecord, ...]:
        """Return terminal logical-call records, including calls stopped by the failure budget."""
        with self._lock:
            return tuple(self._completed_records)

    def _complete(self, record: RawCallRecord) -> RawCallRecord:
        with self._lock:
            self._completed_records.append(record)
        return record

    def _count_failure(self, record: RawCallRecord) -> None:
        with self._lock:
            self._failed_attempts += 1
            failed = self._failed_attempts
        if failed >= self._limits.max_failed_attempts:
            with self._lock:
                self._aborted = True
                self._completed_records.append(record)
            msg = f"stopped after {failed} failed model attempts"
            raise LlmFailureLimitError(msg)

    def call[T: BaseModel](
        self,
        plan: CallPlan,
        schema: type[T],
        *,
        post_validate: Callable[[T], tuple[T, list[str]]] | None = None,
    ) -> tuple[LlmResponse[T] | None, RawCallRecord]:
        """Send one batch, retrying invalid answers and timeouts within their own budgets."""
        errors: list[str] = []
        invalid_left = self._limits.max_retries + 1
        unavailable_left = self._limits.unavailable_retries + 1
        raw: str | None = None
        last_invalid_error: str | None = None
        attempts = 0
        while True:
            if self._is_cancelled is not None and self._is_cancelled():
                raise RunCancelled
            if self._aborted:
                # Another batch hit the failure limit; do not start more calls.
                msg = "stopped: the failure limit was reached by another batch"
                raise LlmFailureLimitError(msg)
            attempts += 1
            index, call_ref = self._progress.start(plan.batch_id, plan.pass_name, attempts)
            request = self._build_request(plan, schema, attempts, last_invalid_error)
            try:
                resp = self._llm.generate_structured(
                    replace(
                        request,
                        call_ref=call_ref,
                        on_key_error=partial(self._progress.key_error, index),
                    )
                )
                resp, notes = _clean_references(resp, post_validate)
                errors.extend(notes)
                errors.extend(resp.dropped)
            except LlmOutputInvalidError as exc:
                raw = exc.raw_text or raw
                last_invalid_error = str(exc)
                errors.append(f"attempt {attempts}: {exc}")
                self._progress.finish(index, "invalid", str(exc), raw_output=exc.raw_text)
                self._count_failure(
                    self._record(
                        plan,
                        attempts=attempts,
                        outcome="invalid_output",
                        errors=errors,
                        raw_output=raw,
                    )
                )
                invalid_left -= 1
                if invalid_left == 0:
                    return None, self._complete(
                        self._record(
                            plan,
                            attempts=attempts,
                            outcome="invalid_output",
                            errors=errors,
                            raw_output=raw,
                        )
                    )
            except LlmUnavailableError as exc:
                errors.append(f"attempt {attempts}: {exc}")
                self._progress.finish(index, "unavailable", str(exc))
                self._count_failure(
                    self._record(
                        plan,
                        attempts=attempts,
                        outcome="unavailable",
                        errors=errors,
                    )
                )
                unavailable_left -= 1
                if unavailable_left == 0:
                    return None, self._complete(
                        self._record(plan, attempts=attempts, outcome="unavailable", errors=errors)
                    )
            else:
                self._progress.finish(index, "ok")
                with self._lock:
                    self._failed_attempts = 0
                return resp, self._complete(
                    self._record(plan, attempts=attempts, outcome="ok", errors=errors, resp=resp)
                )

    def _build_request[T: BaseModel](
        self,
        plan: CallPlan,
        schema: type[T],
        attempts: int,
        last_invalid_error: str | None,
    ) -> LlmRequest[T]:
        user_prompt = plan.user_prompt
        if last_invalid_error is not None:
            user_prompt = (
                f"{plan.user_prompt}\n\n"
                f"[Retry attempt {attempts}: your previous JSON failed validation: "
                f"{last_invalid_error}. Fix those exact fields without dropping valid rules "
                f"and return one valid JSON object matching the schema.]"
            )
        return LlmRequest(
            system_prompt=plan.system_prompt,
            user_prompt=user_prompt,
            response_schema=schema,
            temperature=self._limits.temperature,
            purpose=plan.pass_name,
        )

    def _record(
        self,
        plan: CallPlan,
        *,
        attempts: int,
        outcome: Literal["ok", "invalid_output", "unavailable"],
        errors: list[str],
        resp: LlmResponse[Any] | None = None,
        raw_output: str | None = None,
    ) -> RawCallRecord:
        return RawCallRecord(
            pass_name=plan.pass_name,
            batch_id=plan.batch_id,
            block_ids=plan.block_ids,
            oversized_chunk_counts=plan.oversized_counts,
            prompt_hash=plan.prompt_hash,
            temperature=self._limits.temperature,
            model=resp.model if resp else self._model_name,
            model_version=resp.model_version if resp else None,
            attempts=attempts,
            duration_ms=resp.duration_ms if resp else 0,
            outcome=outcome,
            raw_output=resp.raw_text if resp else raw_output,
            validation_errors=errors,
        )


def targeted_plan(
    plan: CallPlan, unresolved: list[tuple[str, str]], dropped: Sequence[str] = ()
) -> CallPlan:
    """Plan for the one targeted re-extraction of blocks left unresolved in a batch.

    Args:
        plan: The plan of the call whose answer left blocks unresolved.
        unresolved: ``(block_id, reason)`` pairs of those blocks.
        dropped: Notes of the previous call; the ``dropped:`` ones say which reference failed.
    """
    lines = "\n".join(f"- {block_id}: {reason}" for block_id, reason in unresolved)
    why = [note.removeprefix("dropped: ") for note in dropped if note.startswith("dropped: ")]
    reasons = "".join(f"\n- {note}" for note in why[:_MAX_DROP_NOTES])
    user_prompt = (
        f"{plan.user_prompt}\n\n"
        "[Targeted retry: your previous answer left these blocks unresolved. Extract the rules "
        "they state (or use text_only for complex rules), or mark each one unresolved again "
        "with a precise reason.]\n"
        f"{lines}" + (f"\n[Dropped rules and why:]{reasons}" if reasons else "")
    )
    return replace(
        plan,
        user_prompt=user_prompt,
        prompt_hash=compute_prompt_hash(plan.system_prompt, user_prompt),
    )
