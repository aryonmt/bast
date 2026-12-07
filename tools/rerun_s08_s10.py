"""Re-run only stages 8, 9 and 10 on the latest (or specified) run with a clean target DB."""

from __future__ import annotations

import argparse
import contextlib
import json
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from src.domain.request import DocumentInput, RunRequest
from src.domain.run import RunState
from src.entrypoints.api.validation import parse_allowlist, validate_target_url
from src.entrypoints.bootstrap import build_runner, build_runtime
from src.entrypoints.debug.targets import _load_test_accounts, _with_accounts
from src.entrypoints.debug.test_systems import (
    TARGET_SYSTEMS,
    TargetSystem,
    TargetSystemManager,
    TargetSystemStartError,
    _target_is_healthy,
)
from src.entrypoints.settings import Settings, environment_snapshot
from src.entrypoints.target_inputs import target_inputs_factory
from src.kernel.errors import RunNotFoundError

if TYPE_CHECKING:
    from collections.abc import Callable

    from src.adapters.storage.fs_run_store import FsRunStore

_STAGES_8_TO_10 = frozenset({"s08_agent_loop", "s09_adjudicator", "s10_report"})
_SYSTEMS_ROOT = Path(__file__).resolve().parents[1] / "test-systems"
_START_WAIT_SECONDS = 15.0
_POLL_INTERVAL_SECONDS = 0.25


class _StartableManager(Protocol):
    def start(self, system_id: str) -> dict[str, str]: ...


def _find_latest_run(
    store: FsRunStore,
    runs_root: Path,
    explicit_system: str | None = None,
) -> str:
    if not runs_root.is_dir():
        msg = f"Runs directory not found: {runs_root}"
        raise SystemExit(msg)
    for entry in sorted(runs_root.iterdir(), key=lambda p: p.name, reverse=True):
        if not entry.is_dir() or not _has_objectives(store, entry.name):
            continue
        if explicit_system is not None or _match_system(store, entry.name) is not None:
            return entry.name
    msg = f"No run with objectives.json and a matching target system found under {runs_root}"
    raise SystemExit(msg)


def _has_objectives(store: FsRunStore, run_id: str) -> bool:
    with contextlib.suppress(RunNotFoundError, ValueError):
        store.read_text(run_id, "objectives.json")
        return True
    return False


def _read_optional(store: FsRunStore, run_id: str, name: str) -> str:
    try:
        return store.read_text(run_id, name)
    except RunNotFoundError:
        return ""


def _match_system(store: FsRunStore, run_id: str) -> TargetSystem | None:
    doc_text = _read_optional(store, run_id, "document.md")
    probes_text = _read_optional(store, run_id, "probes.json")
    for sys_item in TARGET_SYSTEMS:
        if sys_item.base_url in probes_text or sys_item.name in doc_text:
            return sys_item
    for sys_item in TARGET_SYSTEMS:
        if sys_item.folder in doc_text or sys_item.id in doc_text:
            return sys_item
    return None


def _detect_system(store: FsRunStore, run_id: str, explicit_id: str | None) -> TargetSystem:
    if explicit_id:
        for sys_item in TARGET_SYSTEMS:
            if sys_item.id == explicit_id:
                return sys_item
        msg = f"Unknown --system '{explicit_id}'. Choices: {[s.id for s in TARGET_SYSTEMS]}"
        raise SystemExit(msg)
    matched = _match_system(store, run_id)
    if matched is not None:
        return matched
    msg = (
        "Could not auto-detect target system; pass "
        "--system bank-loans|procurement|real-estate|land-survey"
    )
    raise SystemExit(msg)


def _prepare_target(  # noqa: PLR0913 - injectable lifecycle hooks for tests
    system: TargetSystem,
    *,
    manager: _StartableManager,
    reset: bool,
    is_healthy: Callable[[TargetSystem], bool] = _target_is_healthy,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    wait_seconds: float = _START_WAIT_SECONDS,
) -> None:
    running = is_healthy(system)
    if not reset:
        if not running:
            msg = f"Target system '{system.id}' is not running at {system.base_url}."
            raise SystemExit(msg)
        return
    if running:
        msg = (
            f"Target system '{system.id}' is already running at {system.base_url}; "
            "stop it before a clean reset or pass --no-reset-db."
        )
        raise SystemExit(msg)
    try:
        manager.start(system.id)
    except TargetSystemStartError as exc:
        msg = f"Target system '{system.id}' failed to start."
        raise SystemExit(msg) from exc
    _wait_until_healthy(
        system, is_healthy=is_healthy, sleep=sleep, clock=clock, wait_seconds=wait_seconds
    )


def _wait_until_healthy(
    system: TargetSystem,
    *,
    is_healthy: Callable[[TargetSystem], bool],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    wait_seconds: float,
) -> None:
    deadline = clock() + wait_seconds
    while not is_healthy(system):
        if clock() >= deadline:
            msg = f"Target system '{system.id}' did not become healthy within {wait_seconds:.1f}s."
            raise SystemExit(msg)
        sleep(_POLL_INTERVAL_SECONDS)


def _load_request(store: FsRunStore, run_id: str) -> RunRequest:
    markdown = store.read_text(run_id, "document.md")
    req_text = _read_optional(store, run_id, "request.json")
    doc_id, version = "rerun", "1"
    if req_text:
        raw: dict[str, Any] = json.loads(req_text)
        doc_id = str(raw.get("doc_id") or doc_id)
        version = str(raw.get("version") or version)
    return RunRequest(document=DocumentInput(doc_id=doc_id, version=version, markdown=markdown))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Re-run stages 8, 9 and 10 on an existing run.")
    parser.add_argument(
        "--run-id", help="Run ID to re-run (defaults to latest with objectives.json)"
    )
    parser.add_argument("--runs-root", type=Path, help="Override BAST_RUNS_ROOT")
    parser.add_argument(
        "--system",
        choices=[s.id for s in TARGET_SYSTEMS],
        help="Target system ID (auto-detected if omitted)",
    )
    parser.add_argument(
        "--no-reset-db",
        action="store_true",
        help="Use an already running target server without resetting its test database",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Re-run stages 8, 9 and 10 in place on an existing run folder."""
    args = _build_parser().parse_args(argv)
    settings = Settings(runs_root=args.runs_root) if args.runs_root else Settings()
    runtime = build_runtime(settings)
    run_id = args.run_id or _find_latest_run(runtime.store, settings.runs_root, args.system)
    system = _detect_system(runtime.store, run_id, args.system)
    print(f"[rerun] run_id={run_id} system={system.id} ({system.base_url})")

    env = environment_snapshot()
    manager = TargetSystemManager(env)
    try:
        _prepare_target(system, manager=manager, reset=not args.no_reset_db)
        allowlist = parse_allowlist([*settings.target_allowlist, system.base_url])
        target = validate_target_url(system.base_url, allowlist)
        accounts = _load_test_accounts(_SYSTEMS_ROOT / system.folder)
        build_inputs = target_inputs_factory(None, env)
        target_inputs = _with_accounts(build_inputs(target, None, threading.Event()), accounts)
        runner = build_runner(runtime, target=target_inputs)
        status = runner.run(
            _load_request(runtime.store, run_id), run_id=run_id, only_stages=_STAGES_8_TO_10
        )
    finally:
        manager.stop_all()

    _print_summary(runtime.store, run_id, status.state)
    return 0 if status.state is RunState.COMPLETED else 1


def _print_summary(store: FsRunStore, run_id: str, state: RunState) -> None:
    summary_text = _read_optional(store, run_id, "summary.json")
    if not summary_text:
        return
    summary = json.loads(summary_text)
    print(f"[done] state={state.value} verdict={summary.get('verdict')}")
    print(f"[summary] {json.dumps(summary.get('findings_summary', {}), ensure_ascii=False)}")
    if summary.get("warnings"):
        print(f"[warnings] {summary['warnings']}")
    print(f"[report] {store.path_for(run_id, 'final_report.md')}")


if __name__ == "__main__":
    raise SystemExit(main())
