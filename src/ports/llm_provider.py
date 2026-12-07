"""``LlmProvider`` port: structured LLM invocation behind a vendor-neutral boundary."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

from pydantic import BaseModel

if TYPE_CHECKING:
    from collections.abc import Callable

STAGE4_PURPOSES = frozenset(
    {
        "review_business_document_source",
        "reconcile_candidates",
        "encode_document_policies",
        "review_global_inventory",
        "propose_semantic_repair",
        "review_semantic_repair",
    }
)


class LlmError(Exception):
    """Base error raised by an ``LlmProvider`` implementation."""


class LlmUnavailableError(LlmError):
    """Raised when the LLM service cannot be reached, times out, or rejects auth."""


class LlmModelNotFoundError(LlmUnavailableError):
    """Raised when the configured model id does not exist for the API (HTTP 404).

    The key is fine in this case, so a key pool must not rotate to another key for it.
    """


class LlmFailureLimitError(LlmError):
    """Raised when a stage stops because too many model attempts failed in a row of the run."""


class LlmOutputInvalidError(LlmError):
    """Raised when the model returns output that fails JSON or Pydantic validation.

    Attributes:
        raw_text: The text the model returned, when there was one, kept for diagnosis.
    """

    def __init__(self, message: str, *, raw_text: str | None = None) -> None:
        """Keep the message and the raw answer of the failed call."""
        super().__init__(message)
        self.raw_text = raw_text


@dataclass(frozen=True, slots=True)
class LlmRequest[T: BaseModel]:
    """Input to a structured LLM call.

    Attributes:
        system_prompt: System instructions for the model.
        user_prompt: Task-specific payload sent to the model.
        response_schema: Pydantic model class validating the structured output.
        temperature: Sampling temperature (``0.0`` for deterministic extraction).
        purpose: Short machine-readable tag such as ``extract_section``.
        call_ref: Local correlation identifier for logs, never sent to the model.
        on_key_error: Optional local callback for a safe key label and failure description.
    """

    system_prompt: str
    user_prompt: str
    response_schema: type[T]
    temperature: float = 0.0
    purpose: str = "extract"
    call_ref: str | None = None
    on_key_error: Callable[[str], None] | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class LlmResponse[T: BaseModel]:
    """Validated output and audit metadata from one LLM call."""

    parsed: T
    raw_text: str
    model: str
    model_version: str
    duration_ms: int
    attempts: int = 1
    dropped: tuple[str, ...] = ()


class LlmProvider(Protocol):
    """Port for calling Model A (or Model B in later stages) with structured output."""

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        """Execute a structured generation call and validate against ``response_schema``.

        Args:
            request: Prompt, target Pydantic schema, and temperature.

        Returns:
            Parsed model instance alongside raw text and model version metadata.

        Raises:
            LlmUnavailableError: If the provider is unreachable or rate-limited.
            LlmOutputInvalidError: If the response does not match ``response_schema``.
        """
        ...
