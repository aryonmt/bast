"""Unit tests for ``FsRunStore`` behaviour that is specific to the file system."""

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


def test_artifacts_land_in_root_run_id_name(tmp_path):
    store = FsRunStore(tmp_path / "runs")
    store.write_json(RUN_ID, "a/x.json", {"a": 1})
    assert (tmp_path / "runs" / RUN_ID / "a" / "x.json").is_file()
    assert store.path_for(RUN_ID, "a/x.json") == (tmp_path / "runs" / RUN_ID / "a" / "x.json")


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
    assert not (tmp_path / "runs" / RUN_ID / "a.json").exists()
