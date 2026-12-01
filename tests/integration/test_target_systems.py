"""Integration tests for the console's local test-system process controls."""

import sys
from pathlib import Path
from typing import Any

import pytest

from bast_agent.entrypoints.debug import test_systems

pytestmark = pytest.mark.integration


class _Process:
    def __init__(self) -> None:
        self.exit_code: int | None = None
        self.terminated = False

    def poll(self) -> int | None:
        return self.exit_code

    def terminate(self) -> None:
        self.terminated = True
        self.exit_code = 0

    def wait(self, timeout: float | None = None) -> int:
        del timeout
        return self.exit_code or 0

    def kill(self) -> None:
        self.exit_code = 1


def test_manager_launches_a_fixed_loopback_service_and_stops_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service_dir = tmp_path / "01-bank-loans"
    service_dir.mkdir()
    process = _Process()
    calls: list[tuple[list[str], dict[str, Any]]] = []
    is_healthy = {"value": False}

    def fake_popen(command: list[str], **kwargs: Any) -> _Process:
        calls.append((command, kwargs))
        return process

    monkeypatch.setattr(test_systems, "_SYSTEMS_ROOT", tmp_path)
    manager = test_systems.TargetSystemManager(
        {"EXISTING_SETTING": "preserved"},
        popen_factory=fake_popen,
        healthcheck=lambda system: is_healthy["value"],
    )

    assert manager.start("bank-loans")["state"] == "starting"
    is_healthy["value"] = True
    assert manager.list()[0]["state"] == "running"
    command, options = calls[0]
    assert command == [
        sys.executable,
        "-m",
        "uvicorn",
        "--host",
        "127.0.0.1",
        "app.main:app",
        "--port",
        "8081",
    ]
    assert options["cwd"] == service_dir
    assert options["env"]["LOANSVC_TEST_MODE"] == "1"
    assert options["env"]["EXISTING_SETTING"] == "preserved"
    assert options["env"]["LOANSVC_DB"] == str(service_dir / "data" / "loans.db")

    assert manager.stop("bank-loans")["state"] == "stopped"
    assert process.terminated


def test_manager_reports_a_process_that_exits_with_an_error() -> None:
    process = _Process()
    manager = test_systems.TargetSystemManager(
        {}, popen_factory=lambda *args, **kwargs: process, healthcheck=lambda _: False
    )

    manager.start("bank-loans")
    process.exit_code = 1

    assert manager.list()[0]["state"] == "failed"


@pytest.mark.parametrize(
    "target_case",
    [("real-estate", "03-real-estate", "8083"), ("land-survey", "04-land-survey", "8084")],
)
def test_manager_starts_new_builtins_from_their_catalog_folders(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    target_case: tuple[str, str, str],
) -> None:
    system_id, folder, port = target_case
    service_dir = tmp_path / folder
    service_dir.mkdir()
    process = _Process()
    calls: list[tuple[list[str], dict[str, Any]]] = []

    def fake_popen(command: list[str], **kwargs: Any) -> _Process:
        calls.append((command, kwargs))
        return process

    monkeypatch.setattr(test_systems, "_SYSTEMS_ROOT", tmp_path)
    manager = test_systems.TargetSystemManager(
        {}, popen_factory=fake_popen, healthcheck=lambda _: False
    )

    assert manager.start(system_id)["state"] == "starting"
    command, options = calls[0]
    assert command[-2:] == ["--port", port]
    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert options["cwd"] == service_dir
    assert "LOANSVC_TEST_MODE" not in options["env"]
    assert "PROCSVC_TEST_MODE" not in options["env"]


def test_manager_rejects_ids_outside_the_fixed_catalog() -> None:
    manager = test_systems.TargetSystemManager({})

    with pytest.raises(test_systems.TargetSystemNotFoundError):
        manager.start("../../other-service")
