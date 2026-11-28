"""Live smoke test of the NVIDIA adapter with the key from the local .env (run by hand).

Usage: ``uv run python tools/check_nvidia.py``. Prints the model and a short answer only;
the key is never printed. Costs a few tokens of the configured model.
"""

from pydantic import BaseModel

from bast_agent.adapters.llm.nvidia import NvidiaProvider
from bast_agent.entrypoints.settings import Settings
from bast_agent.ports.llm_provider import LlmRequest


class Item(BaseModel):
    """One counted item."""

    name: str
    count: int


class Answer(BaseModel):
    """Answer schema of the smoke test."""

    items: list[Item]


def main() -> int:
    """Run one structured call with the configured model and print the result."""
    settings = Settings()
    if settings.nvidia_api_key is None:
        print("BAST_NVIDIA_API_KEY is not set in .env")
        return 2
    provider = NvidiaProvider(
        api_key=settings.nvidia_api_key.get_secret_value(), model=settings.nvidia_model
    )
    try:
        response = provider.generate_structured(
            LlmRequest(
                system_prompt="Return only JSON that matches the schema.",
                user_prompt="Extract items from: two apples and one pear.",
                response_schema=Answer,
            )
        )
    finally:
        provider.close()
    print(f"model: {response.model} ({response.model_version}), {response.duration_ms} ms")
    print(response.parsed.model_dump_json())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
