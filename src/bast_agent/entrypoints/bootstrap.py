"""Composition root: the only place that builds adapters and wires them into ports.

``build_runtime`` creates the shared objects (store, clock, id source); ``build_runner``
assembles the pipeline with a sink that writes each run's ``trace.jsonl``.
"""

import importlib.metadata
from collections.abc import Callable
from dataclasses import dataclass

from bast_agent.adapters.markdown.parser import MarkdownDocumentParser
from bast_agent.adapters.observability.jsonl_sink import JsonlSink
from bast_agent.adapters.storage.fs_run_store import FsRunStore
from bast_agent.adapters.system import SecureIdSource, SystemClock
from bast_agent.domain.run import RunConfig
from bast_agent.entrypoints.settings import Settings
from bast_agent.kernel.redaction import redact
from bast_agent.modules.default_stages import build_default_stages
from bast_agent.modules.doc_analysis.s01_ingest import IngestLimits
from bast_agent.modules.pipeline import PipelineRunner, RunnerDeps
from bast_agent.ports.clock import Clock
from bast_agent.ports.id_source import IdSource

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


def build_runner(runtime: Runtime) -> PipelineRunner:
    """Assemble the pipeline runner for ``runtime``.

    Args:
        runtime: Shared objects.

    Returns:
        A runner whose every run writes ``trace.jsonl`` into the run folder.
    """

    def sink_for(run_id: str) -> JsonlSink:
        return JsonlSink(runtime.store.path_for(run_id, TRACE_ARTIFACT))

    deps = RunnerDeps(
        store=runtime.store,
        clock=runtime.clock,
        ids=runtime.ids,
        sink_factory=sink_for,
        config=RunConfig(
            code_version=code_version(),
            settings=runtime.settings.model_dump(
                mode="json", exclude={"runs_root", "gemini_api_key", "nvidia_api_key"}
            ),
        ),
    )
    stages = build_default_stages(
        parser=MarkdownDocumentParser(),
        limits=IngestLimits(
            max_document_bytes=runtime.settings.max_document_bytes,
            max_block_bytes=runtime.settings.max_block_bytes,
        ),
        redact=_redactor(runtime.settings),
    )
    return PipelineRunner(stages, deps)


def _redactor(settings: Settings) -> Callable[[object], object]:
    secrets = settings.secret_values()
    return lambda value: redact(value, secrets)


def code_version() -> str:
    """Return the installed ``bast-agent`` version (``unknown`` outside an installation)."""
    try:
        return importlib.metadata.version("bast-agent")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"
