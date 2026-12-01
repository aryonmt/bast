"""Start the debug console and the test system 01-bank-loans together, and stop both on Ctrl+C.

Usage (from the repository root)::

    uv run python tools/dev_up.py

The debug console runs on http://127.0.0.1:8001/ and the test system on http://127.0.0.1:8081/.
Both are bound to localhost only.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
TEST_SYSTEM = ROOT / "test-systems" / "01-bank-loans"
CONSOLE_URL = "http://127.0.0.1:8001/"
TEST_SYSTEM_URL = "http://127.0.0.1:8081/openapi.json"
START_TIMEOUT_SECONDS = 60.0
HTTP_OK = 200
Process = subprocess.Popen[bytes]


def _responds(url: str) -> bool:
    try:
        response = httpx.get(url, timeout=2.0)
    except httpx.HTTPError:
        return False
    return response.status_code == HTTP_OK


def _wait_until_up(url: str, process: Process, name: str) -> None:
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            msg = f"{name} exited early with code {process.returncode}"
            raise RuntimeError(msg)
        if _responds(url):
            return
        time.sleep(0.5)
    msg = f"{name} did not answer at {url} within {START_TIMEOUT_SECONDS:.0f} s"
    raise RuntimeError(msg)


def _start_console() -> Process:
    # uv is the project's tool runner and is expected on PATH.
    return subprocess.Popen(
        ["uv", "run", "bast", "console", "--port", "8001"],  # noqa: S607 - fixed command
        cwd=ROOT,
    )


def _start_test_system() -> Process:
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8081"],
        cwd=TEST_SYSTEM,
    )


def _stop(processes: list[tuple[str, Process]]) -> None:
    for _, process in processes:
        if process.poll() is None:
            process.terminate()
    for _, process in processes:
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


def main() -> int:
    """Start both services, wait until they answer, then keep them running until Ctrl+C."""
    processes: list[tuple[str, Process]] = []
    exit_code = 0
    try:
        console = _start_console()
        processes.append(("debug console", console))
        test_system = _start_test_system()
        processes.append(("test system", test_system))
        _wait_until_up(CONSOLE_URL, console, "debug console")
        _wait_until_up(TEST_SYSTEM_URL, test_system, "test system")
        sys.stdout.write(
            f"debug console: {CONSOLE_URL}\n"
            "test system:   http://127.0.0.1:8081/docs\n"
            "Press Ctrl+C to stop both.\n"
        )
        sys.stdout.flush()
        while all(process.poll() is None for _, process in processes):
            time.sleep(1.0)
        exit_code = 1
    except KeyboardInterrupt:
        exit_code = 0
    except RuntimeError as exc:
        sys.stderr.write(f"{exc}\n")
        exit_code = 1
    finally:
        _stop(processes)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
