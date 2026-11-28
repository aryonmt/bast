"""Unit tests for ``adapters.storage.atomic_write``."""

from pathlib import Path

import pytest

from bast_agent.adapters.storage.atomic_write import (
    REPLACE_ATTEMPTS,
    REPLACE_PAUSE_SECONDS,
    atomic_write_bytes,
)

pytestmark = pytest.mark.unit


def leftovers(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir() if p.name.startswith(".tmp-"))


def test_write_creates_parent_folders_and_leaves_no_temp_files(tmp_path):
    target = tmp_path / "run" / "evidence" / "a.json"
    atomic_write_bytes(target, b"hello")
    assert target.read_bytes() == b"hello"
    assert leftovers(target.parent) == []


def test_write_replaces_existing_content(tmp_path):
    target = tmp_path / "a.json"
    atomic_write_bytes(target, b"old")
    atomic_write_bytes(target, b"new")
    assert target.read_bytes() == b"new"


def test_crash_before_replace_keeps_the_old_file_and_removes_the_temp_file(tmp_path, monkeypatch):
    target = tmp_path / "a.json"
    atomic_write_bytes(target, b"old")

    def crash(self, destination):
        msg = "power loss"
        raise OSError(msg)

    monkeypatch.setattr(Path, "replace", crash)
    with pytest.raises(OSError, match="power loss"):
        atomic_write_bytes(target, b"new")
    monkeypatch.undo()
    assert target.read_bytes() == b"old"
    assert leftovers(tmp_path) == []


def test_windows_style_permission_error_is_retried_with_growing_pauses(tmp_path, monkeypatch):
    original = Path.replace
    failures = {"left": 2}

    def flaky(self, destination):
        if failures["left"]:
            failures["left"] -= 1
            msg = "file in use"
            raise PermissionError(msg)
        return original(self, destination)

    pauses: list[float] = []
    monkeypatch.setattr(Path, "replace", flaky)
    target = tmp_path / "a.json"
    atomic_write_bytes(target, b"data", sleep=pauses.append)
    monkeypatch.undo()
    assert target.read_bytes() == b"data"
    assert pauses == [REPLACE_PAUSE_SECONDS, REPLACE_PAUSE_SECONDS * 2]


def test_permission_error_is_raised_after_the_last_attempt_and_cleaned_up(tmp_path, monkeypatch):
    def locked(self, destination):
        msg = "file in use"
        raise PermissionError(msg)

    pauses: list[float] = []
    monkeypatch.setattr(Path, "replace", locked)
    with pytest.raises(PermissionError):
        atomic_write_bytes(tmp_path / "a.json", b"data", sleep=pauses.append)
    monkeypatch.undo()
    assert len(pauses) == REPLACE_ATTEMPTS - 1
    assert leftovers(tmp_path) == []
    assert not (tmp_path / "a.json").exists()
