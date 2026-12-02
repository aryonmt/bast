"""Unit tests for ``FsRunStore`` behaviour that is specific to the file system."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from bast_agent.adapters.storage.fs_run_store import FsRunStore
from bast_agent.kernel.errors import InvalidIdentifierError, RunNotFoundError

pytestmark = pytest.mark.unit

RUN_ID = "20261125T101500Z-000001"


def test_read_bytes_preserves_exact_artifact_bytes(tmp_path):
    store = FsRunStore(tmp_path / "runs")
    store.write_text(RUN_ID, "source.json", "{\r\n}\r\n")
    assert store.read_bytes(RUN_ID, "source.json") == b"{\r\n}\r\n"


def test_outputs_are_numbered_in_write_order_and_rewrites_keep_the_number(tmp_path):
    store = FsRunStore(tmp_path / "runs")
    folder = tmp_path / "runs" / RUN_ID
    store.write_text(RUN_ID, "document.md", "doc")
    store.write_json(RUN_ID, "status.json", {"state": "RUNNING"})
    ref = store.write_json(RUN_ID, "a/x.json", {"a": 1})
    store.write_json(RUN_ID, "a/x.json", {"a": 2})
    store.write_json(RUN_ID, "model.json", {})

    assert ref.name == "a/x.json"
    assert (folder / "outputs" / "1-document.md").is_file()
    assert (folder / "console" / "status.json").is_file()
    assert store.path_for(RUN_ID, "a/x.json") == folder / "outputs" / "a" / "2-x.json"
    assert '"a": 2' in store.read_text(RUN_ID, "a/x.json")
    assert (folder / "outputs" / "3-model.json").is_file()


def test_store_reads_and_updates_old_runs_by_the_same_logical_name(tmp_path):
    folder = tmp_path / RUN_ID
    folder.mkdir()
    old = folder / "document.md"
    old.write_text("before", encoding="utf-8")
    store = FsRunStore(tmp_path)

    assert store.read_text(RUN_ID, "document.md") == "before"
    store.write_text(RUN_ID, "document.md", "after")
    assert old.read_text(encoding="utf-8") == "after"
    assert not (folder / "outputs").exists()


def test_concurrent_writers_in_the_same_process_receive_unique_numbers(tmp_path):
    names = [f"output-{index}.json" for index in range(12)]

    def write(name: str) -> None:
        FsRunStore(tmp_path).write_json(RUN_ID, name, {})

    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(write, names))

    outputs = tmp_path / RUN_ID / "outputs"
    assert {int(path.name.split("-", 1)[0]) for path in outputs.iterdir()} == set(range(1, 13))
    assert {path.name.split("-", 1)[1] for path in outputs.iterdir()} == set(names)


def test_run_folder_is_not_created_until_something_is_written(tmp_path):
    FsRunStore(tmp_path / "runs")
    assert not (tmp_path / "runs").exists()


def test_reading_a_missing_artifact_raises_run_not_found(tmp_path):
    store = FsRunStore(tmp_path / "runs")
    with pytest.raises(RunNotFoundError):
        store.read_text(RUN_ID, "missing.json")


@pytest.mark.parametrize("name", ["../escape.json", "/abs.json", "a\\b.json"])
def test_path_traversal_is_impossible(tmp_path, name):
    store = FsRunStore(tmp_path / "runs")
    with pytest.raises(InvalidIdentifierError):
        store.write_text(RUN_ID, name, "x")
    with pytest.raises(InvalidIdentifierError):
        store.path_for("../other", "a.json")
    assert not (tmp_path / "escape.json").exists()


def test_read_retries_a_transient_permission_error_while_a_writer_replaces_the_file(
    tmp_path, monkeypatch
):
    """A reader that races the atomic replace on Windows gets PermissionError; it must retry."""
    pauses: list[float] = []
    store = FsRunStore(tmp_path / "runs", sleep=pauses.append)
    store.write_text(RUN_ID, "status.json", "{}")
    original = Path.read_text
    failures = {"left": 2}

    def flaky(self, *args, **kwargs):
        if failures["left"]:
            failures["left"] -= 1
            msg = "file in use by writer"
            raise PermissionError(msg)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", flaky)
    assert store.read_text(RUN_ID, "status.json") == "{}"
    monkeypatch.undo()
    assert len(pauses) == 2


def test_read_raises_permission_error_when_the_file_stays_locked(tmp_path, monkeypatch):
    store = FsRunStore(tmp_path / "runs", sleep=lambda _s: None)
    store.write_text(RUN_ID, "status.json", "{}")

    def locked(self, *args, **kwargs):
        msg = "locked for good"
        raise PermissionError(msg)

    monkeypatch.setattr(Path, "read_text", locked)
    with pytest.raises(PermissionError):
        store.read_text(RUN_ID, "status.json")
    monkeypatch.undo()


def test_a_failing_writer_leaves_no_artifact(tmp_path):
    def broken(path, data):
        msg = "disk full"
        raise OSError(msg)

    store = FsRunStore(tmp_path / "runs", writer=broken)
    with pytest.raises(OSError, match="disk full"):
        store.write_json(RUN_ID, "a.json", {})
    assert not store.path_for(RUN_ID, "a.json").exists()
