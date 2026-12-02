"""End-to-end: ``bast run-demo`` on the built-in sample, compared with reviewed golden files.

The clock and the id source are fakes, so the trace and the blocks are byte-for-byte
deterministic. A golden file changes only together with a reviewed change to the behaviour.
"""

from pathlib import Path

import pytest

from bast_agent.adapters.storage.fs_run_store import FsRunStore
from bast_agent.entrypoints.cli import main
from bast_agent.modules.doc_analysis.analysis_package import load_package
from bast_agent.modules.stage import StageContext
from tests.fakes.llm import ScriptedLlm
from tests.fakes.time_and_ids import FakeClock, FakeIdSource

pytestmark = pytest.mark.e2e

GOLDEN = Path(__file__).resolve().parents[1] / "golden"
RUN_ID = "20261125T101500Z-000001"


@pytest.fixture
def run_folder(tmp_path: Path) -> Path:
    runs = tmp_path / "runs"
    assert (
        main(
            ["--runs-root", str(runs), "run-demo"],
            clock=FakeClock(),
            ids=FakeIdSource(),
            llm=ScriptedLlm(),
        )
        == 0
    )
    return runs / RUN_ID


@pytest.mark.parametrize("name", ["trace.jsonl", "blocks.json"])
def test_output_matches_the_reviewed_golden_file(run_folder: Path, name: str) -> None:
    actual = FsRunStore(run_folder.parent).read_text(RUN_ID, name)
    expected = (GOLDEN / name).read_text(encoding="utf-8")
    assert actual == expected


def test_every_stage_has_exactly_one_terminal_event(run_folder: Path) -> None:
    lines = (run_folder / "console" / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    events = [line.split('"event":"')[1].split('"')[0] for line in lines]
    assert events[0] == "run.started"
    assert events[-1] == "run.completed"
    assert events.count("stage.started") == 7
    assert events.count("stage.completed") == 7
    assert events.count("stage.skipped") == 3


def test_offline_consumer_can_read_and_verify_the_numbered_analysis_package(
    run_folder: Path,
) -> None:
    store = FsRunStore(run_folder.parent)
    package = load_package(StageContext(run_id=RUN_ID, store=store))
    marker = store.path_for(RUN_ID, "analysis_manifest.json")
    matrix = store.path_for(RUN_ID, "matrix.json")

    assert marker.parent == run_folder / "outputs"
    assert matrix.parent == marker.parent
    assert int(matrix.name.split("-", 1)[0]) < int(marker.name.split("-", 1)[0])
    assert package.artifacts["matrix.json"]["snapshot_id"] == package.manifest.snapshot_id
