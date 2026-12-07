"""Local lifecycle controls for the intentionally vulnerable benchmark systems."""

from __future__ import annotations

import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import httpx

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence


@dataclass(frozen=True, slots=True)
class TargetSystem:
    """One fixed local benchmark service available to the debug console."""

    id: str
    name: str
    folder: str
    base_url: str
    openapi_url: str
    app_module: str
    port: int
    test_mode_variable: str | None
    database_variable: str | None
    database_filename: str
    ba_document: str


TARGET_SYSTEMS = (
    TargetSystem(
        id="bank-loans",
        name="تسهیلات بانکی",
        folder="01-bank-loans",
        base_url="http://127.0.0.1:8081",
        openapi_url="http://127.0.0.1:8081/openapi.json",
        app_module="app.main:app",
        port=8081,
        test_mode_variable="LOANSVC_TEST_MODE",
        database_variable="LOANSVC_DB",
        database_filename="loans.db",
        ba_document="docs/ba/loan_system_ba_full.md",
    ),
    TargetSystem(
        id="procurement",
        name="تدارکات و خرید",
        folder="02-procurement",
        base_url="http://127.0.0.1:8082",
        openapi_url="http://127.0.0.1:8082/openapi.json",
        app_module="app.main:app",
        port=8082,
        test_mode_variable="PROCSVC_TEST_MODE",
        database_variable="PROCSVC_DB",
        database_filename="procurement.db",
        ba_document="docs/ba/procurement_system_ba_full.md",
    ),
    TargetSystem(
        id="real-estate",
        name="بازار املاک آبان",
        folder="03-real-estate",
        base_url="http://127.0.0.1:8083",
        openapi_url="http://127.0.0.1:8083/openapi.json",
        app_module="app.main:app",
        port=8083,
        test_mode_variable=None,
        database_variable=None,
        database_filename="real_estate.db",
        ba_document="docs/ba/real_estate_ba_full.md",
    ),
    TargetSystem(
        id="land-survey",
        name="دفتر نقشه‌برداری دشت",
        folder="04-land-survey",
        base_url="http://127.0.0.1:8084",
        openapi_url="http://127.0.0.1:8084/openapi.json",
        app_module="app.main:app",
        port=8084,
        test_mode_variable=None,
        database_variable=None,
        database_filename="land_survey.db",
        ba_document="docs/ba/land_survey_ba_full.md",
    ),
)

_SYSTEMS_ROOT = Path(__file__).resolve().parents[3] / "test-systems"
_START_COMMAND = ("-m", "uvicorn", "--host", "127.0.0.1")
_STOP_TIMEOUT_SECONDS = 5
_TARGET_ROUTE_PARTS = 4
_HEALTH_TIMEOUT_SECONDS = 0.25
_SQLITE_SIDECAR_SUFFIXES = ("", "-wal", "-shm")


class ManagedProcess(Protocol):
    """Small part of a subprocess handle used by the target manager."""

    def poll(self) -> int | None:
        """Return the exit code, or ``None`` while the process is alive."""

    def terminate(self) -> None:
        """Ask the process to exit."""

    def wait(self, timeout: float | None = None) -> int:
        """Wait for the process to exit."""

    def kill(self) -> None:
        """Force the process to exit."""


class TargetSystemNotFoundError(Exception):
    """Raised when a console request names a system outside the built-in catalog."""


class TargetSystemStartError(Exception):
    """Raised when a local target service cannot be started."""


class TargetSystemController(Protocol):
    """Lifecycle interface for the console's fixed test-system catalog."""

    def list(self) -> list[dict[str, str]]:
        """Return public system labels and their current states."""

    def start(self, system_id: str) -> dict[str, str]:
        """Start the named built-in system."""

    def stop(self, system_id: str) -> dict[str, str]:
        """Stop the named built-in system."""


class TargetSystemManager:
    """Start and stop only the fixed benchmark apps, bound to loopback addresses."""

    def __init__(
        self,
        env: Mapping[str, str],
        systems: Sequence[TargetSystem] = TARGET_SYSTEMS,
        popen_factory: Callable[..., ManagedProcess] | None = None,
        healthcheck: Callable[[TargetSystem], bool] | None = None,
    ) -> None:
        """Keep the environment, catalog, process launcher and health check of one console."""
        self._env = dict(env)
        self._systems = {system.id: system for system in systems}
        self._popen = popen_factory or subprocess.Popen
        self._healthcheck = healthcheck or _target_is_healthy
        self._processes: dict[str, ManagedProcess] = {}
        self._lock = threading.Lock()

    def list(self) -> list[dict[str, str]]:
        """Return the built-in systems and their managed process state without their URLs."""
        with self._lock:
            return [self._public_item(system) for system in self._systems.values()]

    def start(self, system_id: str) -> dict[str, str]:
        """Start one built-in service with a clean local database and test mode enabled."""
        system = self._get(system_id)
        with self._lock:
            process = self._processes.get(system_id)
            if process is not None and process.poll() is None:
                return self._public_item(system)
            self._processes.pop(system_id, None)
            service_dir = _SYSTEMS_ROOT / system.folder
            if not service_dir.is_dir() or self._healthcheck(system):
                raise TargetSystemStartError
            data_dir = service_dir / "data"
            data_dir.mkdir(exist_ok=True)
            _remove_stale_db(data_dir, system.database_filename)
            process_env = dict(self._env)
            if system.test_mode_variable:
                process_env[system.test_mode_variable] = "1"
            if system.database_variable:
                process_env[system.database_variable] = str(data_dir / system.database_filename)
            command = [
                sys.executable,
                *_START_COMMAND,
                system.app_module,
                "--port",
                str(system.port),
            ]
            log_path = data_dir / f"{system.id}.log"
            try:
                with log_path.open("wb") as log_file:
                    process = self._popen(
                        command,
                        cwd=service_dir,
                        env=process_env,
                        stdin=subprocess.DEVNULL,
                        stdout=log_file,
                        stderr=subprocess.STDOUT,
                    )
            except OSError as exc:
                raise TargetSystemStartError from exc
            self._processes[system_id] = process
            return self._public_item(system)

    def stop(self, system_id: str) -> dict[str, str]:
        """Stop one service started by this console, without touching unrelated processes."""
        system = self._get(system_id)
        with self._lock:
            process = self._processes.pop(system_id, None)
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=_STOP_TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            return self._public_item(system)

    def reset(self, system_id: str) -> dict[str, str]:
        """Stop, wipe the local SQLite database and restart one built-in benchmark service."""
        self.stop(system_id)
        return self.start(system_id)

    def reset_if_running(self, system_id: str) -> None:
        """Reset a managed benchmark service's SQLite DB before a run if it is currently up."""
        with self._lock:
            is_running = system_id in self._processes
        if is_running:
            self.reset(system_id)

    def stop_all(self) -> None:
        """Stop every managed service when the console exits."""
        for system_id in tuple(self._processes):
            self.stop(system_id)

    def _get(self, system_id: str) -> TargetSystem:
        system = self._systems.get(system_id)
        if system is None:
            raise TargetSystemNotFoundError
        return system

    def _public_item(self, system: TargetSystem) -> dict[str, str]:
        process = self._processes.get(system.id)
        exit_code = process.poll() if process is not None else 0
        if process is None or exit_code == 0:
            state = "stopped"
        elif exit_code is not None:
            state = "failed"
        else:
            state = "running" if self._healthcheck(system) else "starting"
        return {"id": system.id, "name": system.name, "state": state}


def _remove_stale_db(data_dir: Path, filename: str) -> None:
    """Remove leftover SQLite files before a clean benchmark start."""
    for suffix in _SQLITE_SIDECAR_SUFFIXES:
        try:
            (data_dir / f"{filename}{suffix}").unlink(missing_ok=True)
        except OSError as exc:
            raise TargetSystemStartError from exc


def _target_is_healthy(system: TargetSystem) -> bool:
    """Check the local health endpoint without inheriting proxy settings."""
    try:
        response = httpx.get(
            f"{system.base_url}/health", timeout=_HEALTH_TIMEOUT_SECONDS, trust_env=False
        )
    except httpx.HTTPError:
        return False
    return response.is_success


def target_system_response(
    controller: TargetSystemController, method: str, path: str
) -> tuple[int, object] | None:
    """Return a response for the test-system catalog and lifecycle routes, if matched."""
    if method == "GET" and path == "/api/targets":
        return 200, controller.list()
    parts = path.strip("/").split("/")
    if (
        method != "POST"
        or len(parts) != _TARGET_ROUTE_PARTS
        or parts[:2] != ["api", "targets"]
        or parts[3] not in {"start", "stop"}
    ):
        return None
    system_id, action = parts[2], parts[3]
    try:
        body = controller.start(system_id) if action == "start" else controller.stop(system_id)
    except TargetSystemNotFoundError:
        return 404, {"error": "unknown_target_system"}
    except TargetSystemStartError:
        return 503, {"error": "target_system_start_failed"}
    return 200, body
