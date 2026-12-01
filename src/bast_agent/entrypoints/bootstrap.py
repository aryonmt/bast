"""Composition root: the only place that builds adapters and wires them into ports.

``build_runtime`` creates the shared objects (store, clock, id source); ``build_runner``
assembles the pipeline with a sink that writes each run's ``trace.jsonl``.
"""

import importlib.metadata
from collections.abc import Callable
from dataclasses import dataclass

from bast_agent.adapters.llm.gemini import GeminiProvider
from bast_agent.adapters.llm.openai_compatible import OpenAICompatibleProvider
from bast_agent.adapters.llm.throttled import KeyPool, ThrottledProvider
from bast_agent.adapters.markdown.parser import MarkdownDocumentParser
from bast_agent.adapters.observability.jsonl_sink import JsonlSink
from bast_agent.adapters.storage.fs_run_store import FsRunStore
from bast_agent.adapters.system import SecureIdSource, SystemClock
from bast_agent.domain.run import RunConfig
from bast_agent.entrypoints.settings import Settings
from bast_agent.kernel.errors import PipelineConfigurationError
from bast_agent.kernel.redaction import redact
from bast_agent.modules.default_stages import TargetInputs, build_default_stages
from bast_agent.modules.doc_analysis.s01_ingest import IngestLimits
from bast_agent.modules.pipeline import PipelineRunner, RunnerDeps
from bast_agent.ports.clock import Clock
from bast_agent.ports.id_source import IdSource
from bast_agent.ports.llm_provider import LlmProvider

TRACE_ARTIFACT = "trace.jsonl"


@dataclass(frozen=True, slots=True)
class Runtime:
    """Shared, long-lived objects built once per process."""

    settings: Settings
    store: FsRunStore
    clock: Clock
    ids: IdSource


def build_runtime(
    settings: Settings, *, clock: Clock | None = None, ids: IdSource | None = None
) -> Runtime:
    """Create the shared objects from ``settings``.

    Args:
        settings: Loaded configuration.
        clock: Replacement clock (tests); defaults to the system clock.
        ids: Replacement id source (tests); defaults to OS randomness.

    Returns:
        The runtime.
    """
    return Runtime(
        settings=settings,
        store=FsRunStore(settings.runs_root),
        clock=clock or SystemClock(),
        ids=ids or SecureIdSource(),
    )


def build_runner(
    runtime: Runtime,
    llm: LlmProvider | None = None,
    target: TargetInputs | None = None,
    reviewer: LlmProvider | None = None,
) -> PipelineRunner:
    """Assemble the pipeline runner for ``runtime``.

    Args:
        runtime: Shared objects.
        llm: Model A provider; defaults to Gemini with the key from the settings. Tests pass a
            scripted provider here, so they run without a key and without network.
        target: Stage-8 inputs of this run (probe and OpenAPI document); ``None`` when the run
            has no test system.
        reviewer: Independent semantic reviewer. Production defaults to Gemini; an explicit
            Model A override is reused only when callers do not inject a reviewer.

    Raises:
        PipelineConfigurationError: If no ``llm`` is given and no Gemini key is configured.

    Returns:
        A runner whose every run writes ``trace.jsonl`` into the run folder.
    """

    def sink_for(run_id: str) -> JsonlSink:
        """Create the JSONL trace sink for one run folder."""
        return JsonlSink(runtime.store.path_for(run_id, TRACE_ARTIFACT))

    deps = RunnerDeps(
        store=runtime.store,
        clock=runtime.clock,
        ids=runtime.ids,
        sink_factory=sink_for,
        config=RunConfig(
            code_version=code_version(),
            settings=runtime.settings.model_dump(
                mode="json",
                exclude={"runs_root", "gemini_api_key", "nvidia_api_key", "service_token"},
            ),
        ),
    )
    model_a = llm or _model_a_provider(runtime.settings)
    review_model = reviewer or (_reviewer_provider(runtime.settings) if llm is None else model_a)
    stages = build_default_stages(
        parser=MarkdownDocumentParser(),
        limits=IngestLimits(
            max_document_bytes=runtime.settings.max_document_bytes,
            max_block_bytes=runtime.settings.max_block_bytes,
        ),
        redact=_redactor(runtime.settings),
        llm=model_a,
        reviewer=review_model,
        clock=runtime.clock,
        target=target,
        model_name=_model_a_name(runtime.settings),
    )
    return PipelineRunner(stages, deps)


def _model_a_provider(settings: Settings) -> LlmProvider:
    """Model A: the OpenAI-compatible gateway when it is configured, else Gemini.

    Either way the calls are spaced out and backed off (see ``adapters/llm/throttled.py``).
    Gemini alternates between every configured key in turn.
    """
    if settings.gateway_base_url and settings.gateway_api_key is not None:
        return ThrottledProvider(
            OpenAICompatibleProvider(
                base_url=settings.gateway_base_url,
                api_key=settings.gateway_api_key.get_secret_value(),
                model=settings.model_a,
            )
        )
    keys = _gemini_keys(settings)
    return ThrottledProvider(KeyPool([_gemini_provider(settings, key) for key in keys]))


def _model_a_name(settings: Settings) -> str:
    """Name of the model Model A calls, as recorded when a call produces no answer."""
    if settings.gateway_base_url and settings.gateway_api_key is not None:
        return settings.model_a
    return settings.gemini_model


def _reviewer_provider(settings: Settings) -> LlmProvider:
    """Use Gemini explicitly for document review, regardless of extractor configuration."""
    keys = _gemini_keys(settings)
    return ThrottledProvider(KeyPool([_gemini_provider(settings, key) for key in keys]))


def _gemini_keys(settings: Settings) -> list[str]:
    keys = [
        secret.get_secret_value()
        for secret in (
            settings.gemini_api_key,
            settings.gemini_api_key_2,
            settings.gemini_api_key_3,
        )
        if secret is not None and secret.get_secret_value()
    ]
    if not keys:
        msg = "BAST_GEMINI_API_KEY is not set in .env: stage s02_extract needs Model A"
        raise PipelineConfigurationError(msg)
    return keys


def _gemini_provider(settings: Settings, api_key: str) -> GeminiProvider:
    return GeminiProvider(api_key=api_key, model=settings.gemini_model)


def _redactor(settings: Settings) -> Callable[[object], object]:
    secrets = settings.secret_values()
    return lambda value: redact(value, secrets)


def code_version() -> str:
    """Return the installed ``bast-agent`` version (``unknown`` outside an installation)."""
    try:
        return importlib.metadata.version("bast-agent")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"
