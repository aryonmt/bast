"""Scripted Model A provider for tests: answers with an empty, schema-valid payload.

No network and no key are needed. Every request is recorded in ``calls`` so a test can check
what the stage sent.
"""

from pydantic import BaseModel

from bast_agent.ports.llm_provider import LlmRequest, LlmResponse


class ScriptedLlm:
    """Answers every structured request with the response schema's default instance."""

    def __init__(self) -> None:
        """Start with no recorded calls."""
        self.calls: list[LlmRequest[BaseModel]] = []

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        """Return an empty payload of ``request.response_schema``.

        Args:
            request: The structured request; recorded in ``calls``.

        Returns:
            A default instance of the schema, so validation succeeds.
        """
        self.calls.append(request)
        defaults: dict[str, dict[str, object]] = {
            "review_business_document_source": {"items": []},
            "reconcile_candidates": {"assessments": []},
            "review_global_inventory": {"issues": []},
        }
        parsed = (
            request.response_schema.model_validate(defaults[request.purpose])
            if request.purpose in defaults
            else request.response_schema()
        )
        return LlmResponse(
            parsed=parsed,
            raw_text="{}",
            model="scripted",
            model_version="scripted-1",
            duration_ms=0,
        )
