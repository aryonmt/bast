"""Shared fixtures for all test layers.

Every test starts in an empty temporary working directory with no ``BAST_*`` environment
variables, so a developer's real ``.env`` or shell never influences a result.
"""

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from bast_agent.adapters.markdown.parser import MarkdownDocumentParser
from bast_agent.domain.request import DocumentInput, RunRequest
from bast_agent.modules.default_stages import build_default_stages
from bast_agent.modules.doc_analysis.s01_ingest import IngestLimits
from bast_agent.modules.pipeline import PipelineRunner, RunnerDeps
from bast_agent.ports.trace import TraceSink
from tests.fakes.llm import ScriptedLlm
from tests.fakes.run_store import InMemoryRunStore
from tests.fakes.time_and_ids import FakeClock, FakeIdSource
from tests.fakes.trace_sink import InMemoryTraceSink

SAMPLE_MARKDOWN = (
    "# Orders\n\nA customer sees only their own orders.\n\n- An admin sees all orders.\n"
)


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for key in [k for k in os.environ if k.startswith("BAST_")]:
        monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def ids() -> FakeIdSource:
    return FakeIdSource()


@pytest.fixture
def store() -> InMemoryRunStore:
    return InMemoryRunStore()


@pytest.fixture
def sink() -> InMemoryTraceSink:
    return InMemoryTraceSink()


@pytest.fixture
def run_request() -> RunRequest:
    document = DocumentInput(doc_id="doc-1", version="1", markdown=SAMPLE_MARKDOWN)
    return RunRequest(document=document)


@pytest.fixture
def make_runner(
    store: InMemoryRunStore, clock: FakeClock, ids: FakeIdSource, sink: InMemoryTraceSink
) -> Callable[..., PipelineRunner]:
    """Build a runner over fakes; ``sink_factory`` and ``max_document_bytes`` are overridable."""

    def factory(
        *,
        sink_factory: Callable[[str], TraceSink] | None = None,
        max_document_bytes: int = 2_000_000,
    ) -> PipelineRunner:
        deps = RunnerDeps(
            store=store,
            clock=clock,
            ids=ids,
            sink_factory=sink_factory or (lambda _run_id: sink),
        )
        stages = build_default_stages(
            parser=MarkdownDocumentParser(),
            limits=IngestLimits(max_document_bytes=max_document_bytes, max_block_bytes=6_000),
            redact=lambda value: value,
            llm=ScriptedLlm(),
            reviewer=ScriptedLlm(),
            clock=clock,
        )
        return PipelineRunner(stages, deps)

    return factory
