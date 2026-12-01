"""The ``bast`` command line.

Commands::

    bast                                             start the local debug console
    bast run-demo [--document FILE] [--runs-root DIR]   run the pipeline on a document
    bast console [--host HOST] [--port PORT]            serve the debug console on localhost

Exit codes: 0 run completed, 1 run failed, 2 usage error (argparse). ``print`` is the output
channel of this module only. ``--runs-root`` may stand before or after the sub-command.
"""

import argparse
import contextlib
import sys
from collections.abc import Sequence
from pathlib import Path

import uvicorn

from bast_agent.domain.request import DocumentInput, RunRequest
from bast_agent.domain.run import RunState
from bast_agent.entrypoints.bootstrap import Runtime, build_runner, build_runtime
from bast_agent.entrypoints.debug.app import create_debug_app
from bast_agent.entrypoints.debug.test_systems import TargetSystemManager
from bast_agent.entrypoints.demo_document import DEMO_DOCUMENT
from bast_agent.entrypoints.settings import Settings, environment_snapshot
from bast_agent.kernel.errors import BastError, DocumentInvalidEncodingError
from bast_agent.ports.clock import Clock
from bast_agent.ports.id_source import IdSource
from bast_agent.ports.llm_provider import LlmProvider

EXIT_OK = 0
EXIT_FAILED = 1
DEFAULT_CONSOLE_PORT = 8001
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def _loopback_host(value: str) -> str:
    """Accept only a loopback host: the debug console can start runs and must stay local."""
    if value not in LOOPBACK_HOSTS:
        msg = f"the console serves only on a loopback host ({', '.join(LOOPBACK_HOSTS)})"
        raise argparse.ArgumentTypeError(msg)
    return value


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser.

    Returns:
        The configured parser.
    """
    parser = argparse.ArgumentParser(
        prog="bast", description="Business-aware security testing agent"
    )
    # --runs-root is accepted before or after the sub-command.
    parser.add_argument("--runs-root", type=Path, help="override BAST_RUNS_ROOT")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--runs-root", type=Path, default=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("run-demo", parents=[common], help="run the pipeline on a document")
    demo.add_argument("--document", type=Path, help="Markdown file (default: built-in sample)")
    console = sub.add_parser(
        "console", parents=[common], help="serve the debug console on a loopback host"
    )
    console.add_argument("--host", type=_loopback_host, default="127.0.0.1")
    console.add_argument("--port", type=int, default=DEFAULT_CONSOLE_PORT)
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    clock: Clock | None = None,
    ids: IdSource | None = None,
    llm: LlmProvider | None = None,
) -> int:
    """Entry point of the ``bast`` script.

    Args:
        argv: Arguments without the program name (defaults to ``sys.argv[1:]``).
        clock: Replacement clock, for tests.
        ids: Replacement id source, for tests.
        llm: Replacement Model A provider, for tests (default: Gemini from the settings).

    Returns:
        The process exit code.
    """
    _use_utf8_streams()
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if not raw_args:
        raw_args.append("console")
    args = build_parser().parse_args(raw_args)
    settings = Settings(runs_root=args.runs_root) if args.runs_root else Settings()
    if args.command == "console":
        return _serve_console(settings, args.host, args.port)
    runtime = build_runtime(settings, clock=clock, ids=ids)
    return _run_demo(runtime, args.document, llm)


def _serve_console(settings: Settings, host: str, port: int) -> int:
    """Serve the debug console until interrupted; the page carries its own console token."""
    print(f"debug console: http://{host}:{port}/ (Ctrl+C to stop)")
    env = environment_snapshot()
    systems = TargetSystemManager(env)
    try:
        app = create_debug_app(
            settings.runs_root,
            target_allowlist=settings.target_allowlist,
            env=env,
            token_env_prefix=settings.target_token_env_prefix,
            target_systems=systems,
        )
        uvicorn.run(app, host=host, port=port)
    finally:
        systems.stop_all()
    return EXIT_OK


def _use_utf8_streams() -> None:
    """Make stdout and stderr UTF-8, so Persian text survives a pipe on a cp1252 console.

    Streams without ``reconfigure`` (replaced by a test, a closed or wrapped stream) are left
    alone; characters the target cannot encode become ``?`` instead of raising.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            with contextlib.suppress(ValueError, OSError):  # closed or detached stream
                reconfigure(encoding="utf-8", errors="replace")


def _read_document(document: Path | None) -> str:
    if document is None:
        return DEMO_DOCUMENT
    try:
        return document.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        msg = f"{document} is not valid UTF-8"
        raise DocumentInvalidEncodingError(msg) from exc


def _run_demo(runtime: Runtime, document: Path | None, llm: LlmProvider | None) -> int:
    try:
        runner = build_runner(runtime, llm)
        markdown = _read_document(document)
        request = RunRequest(document=DocumentInput(doc_id="demo", version="1", markdown=markdown))
        status = runner.run(request)
    except BastError as exc:
        print(f"run failed: {exc.code}: {exc}", file=sys.stderr)
        return EXIT_FAILED
    print(f"run_id: {status.run_id}")
    print(f"state: {status.state.value}")
    print(f"folder: {runtime.settings.runs_root / status.run_id}")
    return EXIT_OK if status.state is RunState.COMPLETED else EXIT_FAILED
