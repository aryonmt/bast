"""Contract suite for ``RunStore``: the in-memory fake and the file-system store behave alike."""

from pathlib import Path

import pytest

from bast_agent.adapters.storage.fs_run_store import FsRunStore
from bast_agent.domain.run import ArtifactRef
from bast_agent.kernel.errors import InvalidIdentifierError, RunNotFoundError
from bast_agent.kernel.hashing import HASH_PREFIX, dump_artifact_json, sha256_hex
from bast_agent.ports.run_store import RunStore
from tests.fakes.run_store import InMemoryRunStore

pytestmark = pytest.mark.integration

RUN = "20261125T101500Z-000001"


@pytest.fixture(params=["fake", "fs"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> RunStore:
    if request.param == "fake":
        return InMemoryRunStore()
    return FsRunStore(tmp_path / "runs")


def test_json_round_trip_and_reference(store):
    ref = store.write_json(RUN, "a/b.json", {"k": "سلام"})
    assert isinstance(ref, ArtifactRef)
    assert ref.name == "a/b.json"
    assert ref.sha256 == f"{HASH_PREFIX}{sha256_hex(dump_artifact_json({'k': 'سلام'}))}"
    assert ref.size_bytes == len(dump_artifact_json({"k": "سلام"}))
    assert '"k": "سلام"' in store.read_text(RUN, "a/b.json")


def test_text_round_trip(store):
    store.write_text(RUN, "note.md", "متن")
    assert store.read_text(RUN, "note.md") == "متن"


def test_missing_artifact_raises_run_not_found(store):
    with pytest.raises(RunNotFoundError):
        store.read_text(RUN, "missing.json")


@pytest.mark.parametrize("name", ["../x.json", "/x.json", "a\\b.json"])
def test_unsafe_names_are_rejected(store, name):
    with pytest.raises(InvalidIdentifierError):
        store.write_text(RUN, name, "x")
