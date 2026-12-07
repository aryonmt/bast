"""Stage-8 call journal: log every HTTP and LLM call before it is sent, then its outcome.

Each call writes a ``request`` line before it leaves the process and a ``response`` line after
it returns (or fails). Both lines share one ``seq``, so a request without a response means the
run stopped during that call. Lines are masked with the kernel ``Redactor`` before writing.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from src.kernel.hashing import sha256_hex
from src.ports.llm_provider import LlmError, LlmOutputInvalidError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from pydantic import BaseModel

    from src.ports.llm_provider import LlmProvider, LlmRequest, LlmResponse
    from src.ports.s08_http_client import TargetHttpClient, TargetHttpRequest, TargetHttpResponse

CALL_JOURNAL_ARTIFACT = "s08_calls.jsonl"
_PREVIEW_LIMIT = 2000
_ERROR_MESSAGE_LIMIT = 500


class CallJournal:
    """Append-only JSON-lines journal shared by the HTTP and LLM wrappers of one run.

    Args:
        append: Receives one complete line (with its trailing newline) per call.
        redact: Masks secrets in every value before it is written (for example
            ``kernel.redaction.Redactor``).
    """

    def __init__(
        self, append: Callable[[str], None], *, redact: Callable[[object], object]
    ) -> None:
        """Store the sink and the redactor; nothing is written yet."""
        self._append = append
        self._redact = redact
        self._seq = 0

    def begin(self, kind: str, data: Mapping[str, object]) -> int:
        """Write the ``request`` line for a call that is about to be sent.

        Args:
            kind: ``http`` or ``llm``.
            data: Request facts; masked before writing.

        Returns:
            The sequence number that the matching ``response`` line must reuse.
        """
        self._seq += 1
        self._write(self._seq, kind, "request", data)
        return self._seq

    def end(self, seq: int, kind: str, data: Mapping[str, object]) -> None:
        """Write the ``response`` line for the call with sequence number ``seq``."""
        self._write(seq, kind, "response", data)

    def preview(self, value: object) -> str:
        """Return a masked, bounded text preview of a response body.

        Masking happens before truncation, so a secret cannot be cut in half and survive.

        Args:
            value: Parsed JSON value or raw response text.

        Returns:
            At most ``_PREVIEW_LIMIT`` characters of the redacted value.
        """
        masked = self._redact(value)
        text = (
            masked
            if isinstance(masked, str)
            else json.dumps(masked, ensure_ascii=False, default=str)
        )
        return text[:_PREVIEW_LIMIT]

    def _write(self, seq: int, kind: str, phase: str, data: Mapping[str, object]) -> None:
        line = {"seq": seq, "kind": kind, "phase": phase, "data": self._redact(dict(data))}
        self._append(json.dumps(line, ensure_ascii=False, default=str) + "\n")


class RecordingHttpClient:
    """``TargetHttpClient`` wrapper that journals each request before delegating to ``inner``.

    Args:
        inner: The real (safety-gated) HTTP client.
        journal: Shared journal of the run.
    """

    def __init__(self, inner: TargetHttpClient, journal: CallJournal) -> None:
        """Keep the wrapped client and the journal."""
        self._inner = inner
        self._journal = journal

    def send(self, request: TargetHttpRequest) -> TargetHttpResponse:
        """Journal the request, send it through ``inner`` and journal the outcome.

        Args:
            request: The request; the bearer token is recorded only as a flag.

        Returns:
            The response returned by ``inner``.

        Raises:
            Exception: Whatever ``inner`` raises; the failure is journaled first.
        """
        seq = self._journal.begin(
            "http",
            {
                "method": request.method,
                "path": request.path,
                "query": request.query,
                "body": request.json_body,
                "auth": bool(request.bearer_token),
            },
        )
        try:
            response = self._inner.send(request)
        except Exception as exc:
            self._journal.end(seq, "http", {"error": type(exc).__name__})
            raise
        self._journal.end(
            seq,
            "http",
            {
                "status": response.status,
                "content_type": response.content_type,
                "duration_ms": response.duration_ms,
                "blocked_by_safety": response.blocked_reason,
                "error": response.error,
                "body_preview": self._journal.preview(
                    response.json_data if response.json_data is not None else response.text
                ),
            },
        )
        return response

    def stats(self) -> dict[str, int]:
        """Return the counters of ``inner``."""
        return self._inner.stats()

    def close(self) -> None:
        """Close ``inner``."""
        self._inner.close()


class RecordingLlmProvider:
    """``LlmProvider`` wrapper that journals each structured call before delegating.

    Args:
        inner: The real LLM provider.
        journal: Shared journal of the run.
    """

    def __init__(self, inner: LlmProvider, journal: CallJournal) -> None:
        """Keep the wrapped provider and the journal."""
        self._inner = inner
        self._journal = journal

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        """Journal the prompt, call ``inner`` and journal the parsed answer or the failure.

        Args:
            request: The structured request. The system prompt is stored as a hash only.

        Returns:
            The response returned by ``inner``.

        Raises:
            LlmError: Whatever ``inner`` raises; the failure and raw text are journaled first.
        """
        seq = self._journal.begin(
            "llm",
            {
                "purpose": request.purpose,
                "call_ref": request.call_ref,
                "schema": request.response_schema.__name__,
                "system_prompt_sha256": sha256_hex(request.system_prompt),
                "user_prompt": request.user_prompt,
            },
        )
        try:
            response = self._inner.generate_structured(request)
        except LlmError as exc:
            self._journal.end(seq, "llm", _llm_error_data(exc))
            raise
        self._journal.end(
            seq,
            "llm",
            {
                "parsed": response.parsed.model_dump(mode="json"),
                "raw_text": response.raw_text,
                "model": response.model,
                "attempts": response.attempts,
                "duration_ms": response.duration_ms,
                "dropped": list(response.dropped),
            },
        )
        return response


def _llm_error_data(exc: LlmError) -> dict[str, Any]:
    data: dict[str, Any] = {
        "error_class": type(exc).__name__,
        "error_message": str(exc)[:_ERROR_MESSAGE_LIMIT],
    }
    if isinstance(exc, LlmOutputInvalidError):
        data["raw_text"] = exc.raw_text
    return data
