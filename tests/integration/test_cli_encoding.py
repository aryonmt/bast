"""The CLI prints Persian text on a console whose code page cannot encode it (Windows cp1252).

pytest captures output into UTF-8 buffers, so the in-process tests cannot see this.
Here a real subprocess runs with ``PYTHONIOENCODING=cp1252 PYTHONUTF8=0`` and piped output.
"""

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

from bast_agent.entrypoints import cli as cli_module

pytestmark = pytest.mark.integration

PERSIAN_DOCUMENT = "# نیازمندی‌های سامانه\n\nکاربر فقط سفارش‌های خودش را می‌بیند.\n"
LAUNCH = (
    "import sys; from tests.fakes.llm import ScriptedLlm; "
    "from bast_agent.entrypoints.cli import main; sys.exit(main(llm=ScriptedLlm()))"
)
REPO_ROOT = Path(__file__).resolve().parents[2]


def _bast(
    tmp_path: Path, runs: Path, *args: str, env: dict[str, str]
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(  # noqa: S603 - fixed argv built from sys.executable, no shell
        [sys.executable, "-c", LAUNCH, "--runs-root", str(runs), *args],
        capture_output=True,
        cwd=tmp_path,
        env=env,
        check=False,
        timeout=120,
    )


def _cp1252_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("BAST_")}
    env.update(PYTHONIOENCODING="cp1252", PYTHONUTF8="0", PYTHONPATH=str(REPO_ROOT))
    return env


def test_run_demo_with_a_persian_document_through_a_cp1252_pipe(tmp_path: Path) -> None:
    document = tmp_path / "doc.md"
    document.write_text(PERSIAN_DOCUMENT, encoding="utf-8")
    done = _bast(
        tmp_path,
        tmp_path / "runs",
        "run-demo",
        "--document",
        str(document),
        env=_cp1252_env(),
    )
    assert done.returncode == 0, done.stderr.decode("utf-8", errors="replace")
    assert b"Traceback" not in done.stderr


class _ClosedStream(io.StringIO):
    def reconfigure(self, **_: object) -> None:
        msg = "I/O operation on closed file"
        raise ValueError(msg)


class _Recorder(io.StringIO):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[dict[str, object]] = []

    def reconfigure(self, **options: object) -> None:
        self.calls.append(options)


def test_both_streams_are_reconfigured_to_utf8_with_replace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out, err = _Recorder(), _Recorder()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    cli_module._use_utf8_streams()
    expected = [{"encoding": "utf-8", "errors": "replace"}]
    assert out.calls == expected
    assert err.calls == expected


@pytest.mark.parametrize(
    "stream_factory",
    [io.StringIO, _ClosedStream, lambda: io.TextIOWrapper(io.BytesIO(), encoding="cp1252")],
    ids=["no-reconfigure", "closed-stream", "real-cp1252-wrapper"],
)
def test_unusual_streams_never_make_main_crash(
    monkeypatch: pytest.MonkeyPatch, stream_factory: object
) -> None:
    assert callable(stream_factory)
    monkeypatch.setattr(sys, "stdout", stream_factory())
    monkeypatch.setattr(sys, "stderr", stream_factory())
    cli_module._use_utf8_streams()
    print("نیازمندی")  # noqa: T201 - proves the stream accepts Persian after the call
    if isinstance(sys.stdout, io.TextIOWrapper):
        assert sys.stdout.encoding == "utf-8"
