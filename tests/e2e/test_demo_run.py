"""End-to-end: ``bast run-demo`` on the built-in sample, compared with reviewed golden files.

The clock and the id source are fakes, so the trace and the blocks are byte-for-byte
deterministic. A golden file changes only together with a reviewed change to the behaviour.
"""

from pathlib import Path

import pytest

from bast_agent.entrypoints.cli import main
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
    actual = (run_folder / name).read_text(encoding="utf-8")
    expected = (GOLDEN / name).read_text(encoding="utf-8")
    assert actual == expected


def test_every_stage_has_exactly_one_terminal_event(run_folder: Path) -> None:
    lines = (run_folder / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    events = [line.split('"event":"')[1].split('"')[0] for line in lines]
    assert events[0] == "run.started"
    assert events[-1] == "run.completed"
    assert events.count("stage.started") == 4
    assert events.count("stage.completed") == 4
    assert events.count("stage.skipped") == 6
