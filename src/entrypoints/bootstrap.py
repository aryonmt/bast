"""Composition root: the only place that builds adapters and wires them into ports.

``build_runtime`` creates the shared objects (store, clock, id source); ``build_runner``
assembles the pipeline with a sink that writes each run's ``trace.jsonl``.
"""

import importlib.metadata
from collections.abc import Callable
from dataclasses import dataclass

from src.adapters.llm.gemini import GeminiProvider
from src.adapters.llm.throttled import KeyPool, ThrottledProvider
from src.adapters.markdown.s1_parser import MarkdownDocumentParser
from src.adapters.observability.jsonl_sink import JsonlSink
from src.adapters.storage.fs_run_store import FsRunStore
from src.adapters.system import SecureIdSource, SystemClock
from src.domain.run import RunConfig
from src.entrypoints.settings import Settings
from src.kernel.errors import PipelineConfigurationError
from src.kernel.redaction import redact
from src.modules.default_stages import TargetInputs, build_default_stages
from src.modules.doc_analysis.s1_ingest import IngestLimits
from src.modules.doc_analysis.s2_extract_limits import ExtractLimits
from src.modules.pipeline import PipelineRunner, RunnerDeps
from src.ports.clock import Clock
from src.ports.id_source import IdSource
from src.ports.llm_provider import LlmProvider

TRACE_ARTIFACT = "trace.jsonl"
_SINGLE_KEY_COUNT = 1
_POOL_MIN_INTERVAL_SECONDS = 3.0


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
        reviewer: Optional override for the semantic review pass. By default it shares the
            extraction provider and its key and request limits.

    Raises:
        PipelineConfigurationError: If no ``llm`` is given and no Gemini key is configured.

    Returns:
        A runner whose every run writes ``trace.jsonl`` into the run folder.
    """

    def sink_for(run_id: str) -> JsonlSink:
        """Create the JSONL trace sink for one run folder."""
        return JsonlSink(runtime.store.path_for(run_id, TRACE_ARTIFACT))

    redactor = _redactor(runtime.settings)
    deps = RunnerDeps(
        store=runtime.store,
        clock=runtime.clock,
        ids=runtime.ids,
        sink_factory=sink_for,
        redactor=redactor,
        config=RunConfig(
            code_version=code_version(),
            settings=runtime.settings.model_dump(
                mode="json",
                exclude={
                    "runs_root",
                    "gemini_api_key",
                    "gemini_api_key_2",
                    "gemini_api_key_3",
                    "gemini_api_key_4",
                    "gemini_api_key_5",
                    "gemini_api_key_6",
                    "gemini_api_key_7",
                    "gemini_api_key_8",
                    "gemini_api_key_9",
                    "service_token",
                },
            ),
        ),
    )
    provider = llm or _gemini_pool(runtime.settings)
    review_model = runtime.settings.gemini_review_model
    if reviewer is not None:
        review_provider = reviewer
    elif llm is None and review_model and review_model != runtime.settings.gemini_model:
        review_settings = runtime.settings.model_copy(update={"gemini_model": review_model})
        review_provider = _gemini_pool(review_settings)
    else:
        review_provider = provider
    stages = build_default_stages(
        parser=MarkdownDocumentParser(),
        limits=IngestLimits(
            max_document_bytes=runtime.settings.max_document_bytes,
            max_block_bytes=runtime.settings.max_block_bytes,
        ),
        redact=redactor,
        llm=provider,
        reviewer=review_provider,
        clock=runtime.clock,
        target=target,
        extract_limits=ExtractLimits(unavailable_retries=5, max_failed_attempts=12),
        model_name=runtime.settings.gemini_model,
    )
    return PipelineRunner(stages, deps)


def _gemini_pool(settings: Settings) -> LlmProvider:
    keys = _gemini_keys(settings)
    providers: list[LlmProvider] = [
        _gemini_provider(settings, key, key_label=label) for key, label in keys.items()
    ]
    if len(providers) > _SINGLE_KEY_COUNT:
        for provider in providers:
            if isinstance(provider, GeminiProvider):
                provider.disable_rate_limit_retries()
    # KeyPool enforces per-key spacing and 62s cooldown; outer throttle prevents burst collisions.
    return ThrottledProvider(KeyPool(providers), min_interval_seconds=_POOL_MIN_INTERVAL_SECONDS)


def _gemini_keys(settings: Settings) -> dict[str, str]:
    keys: dict[str, str] = {}
    for field in (
        "gemini_api_key",
        "gemini_api_key_2",
        "gemini_api_key_3",
        "gemini_api_key_4",
        "gemini_api_key_5",
        "gemini_api_key_6",
        "gemini_api_key_7",
        "gemini_api_key_8",
        "gemini_api_key_9",
    ):
        secret = getattr(settings, field)
        if secret is not None and (key := secret.get_secret_value()):
            keys.setdefault(key, f"BAST_{field.upper()}")
    if not keys:
        msg = "Configure BAST_GEMINI_API_KEY or another Gemini key for extraction and review"
        raise PipelineConfigurationError(msg)
    return keys


def _gemini_provider(settings: Settings, api_key: str, *, key_label: str) -> GeminiProvider:
    return GeminiProvider(api_key=api_key, model=settings.gemini_model, key_label=key_label)


def _redactor(settings: Settings) -> Callable[[object], object]:
    secrets = settings.secret_values()
    return lambda value: redact(value, secrets)


def code_version() -> str:
    """Return the installed ``bast-agent`` version (``unknown`` outside an installation)."""
    try:
        return importlib.metadata.version("bast-agent")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"
