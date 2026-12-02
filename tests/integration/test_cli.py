"""Integration tests for the ``bast`` command (in process, with fake clock and ids)."""

import pytest

from bast_agent.entrypoints.cli import main
from bast_agent.entrypoints.demo_document import DEMO_DOCUMENT
from tests.fakes.llm import ScriptedLlm
from tests.fakes.time_and_ids import FakeClock, FakeIdSource

pytestmark = pytest.mark.integration

RUN_ID = "20261125T101500Z-000001"


def run(*argv: str) -> int:
    return main(list(argv), clock=FakeClock(), ids=FakeIdSource(), llm=ScriptedLlm())


def test_run_demo_with_the_built_in_sample_completes_and_writes_the_folder(tmp_path, capsys):
    runs = tmp_path / "runs"
    assert run("--runs-root", str(runs), "run-demo") == 0

    out = capsys.readouterr().out
    assert f"run_id: {RUN_ID}" in out
    assert "state: COMPLETED" in out
    folder = runs / RUN_ID
    assert (folder / "console" / "trace.jsonl").is_file()
    assert (folder / "console" / "status.json").is_file()
    assert (folder / "outputs" / "3-document.md").read_text(encoding="utf-8") == DEMO_DOCUMENT


def test_runs_root_may_follow_the_sub_command(tmp_path):
    runs = tmp_path / "after"
    assert run("run-demo", "--runs-root", str(runs)) == 0
    assert (runs / RUN_ID).is_dir()


def test_a_document_from_file_is_analysed(tmp_path):
    document = tmp_path / "doc.md"
    document.write_text("# A\n\nsome text\n", encoding="utf-8")
    assert run("--runs-root", str(tmp_path / "runs"), "run-demo", "--document", str(document)) == 0


def test_an_empty_document_fails_with_exit_code_one(tmp_path, capsys):
    document = tmp_path / "empty.md"
    document.write_text("   \n", encoding="utf-8")
    code = run("--runs-root", str(tmp_path / "runs"), "run-demo", "--document", str(document))
    assert code == 1
    assert "DOCUMENT_EMPTY" in capsys.readouterr().err


def test_a_file_that_is_not_utf8_fails_with_exit_code_one(tmp_path, capsys):
    document = tmp_path / "bad.md"
    document.write_bytes(b"\xff\xfe not utf-8")
    code = run("--runs-root", str(tmp_path / "runs"), "run-demo", "--document", str(document))
    assert code == 1
    assert "not valid UTF-8" in capsys.readouterr().err


def test_unknown_command_is_a_usage_error(capsys):
    with pytest.raises(SystemExit) as exc:
        run("trace", "show", RUN_ID)
    assert exc.value.code == 2


def test_run_demo_without_a_gemini_key_fails_clearly(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("BAST_GEMINI_API_KEY", "")
    code = main(
        ["--runs-root", str(tmp_path / "runs"), "run-demo"],
        clock=FakeClock(),
        ids=FakeIdSource(),
    )
    assert code == 1
    assert "BAST_GEMINI_API_KEY" in capsys.readouterr().err


def test_console_refuses_a_host_that_is_not_loopback(capsys):
    with pytest.raises(SystemExit) as refused:
        run("console", "--host", "0.0.0.0")  # noqa: S104 - the refused host is the test input

    assert refused.value.code == 2
    assert "loopback" in capsys.readouterr().err


def test_console_serves_the_debug_app_on_loopback_with_the_runs_root(tmp_path, monkeypatch):
    served = {}

    def fake_run(app, **kwargs):
        served["app"] = app
        served["kwargs"] = kwargs

    monkeypatch.setattr("bast_agent.entrypoints.cli.uvicorn.run", fake_run)

    assert run("--runs-root", str(tmp_path), "console", "--port", "8123") == 0

    assert served["kwargs"] == {"host": "127.0.0.1", "port": 8123}
    assert callable(served["app"])


def test_bast_without_arguments_starts_the_debug_console(monkeypatch):
    served = {}

    def fake_run(app, **kwargs):
        served["app"] = app
        served["kwargs"] = kwargs

    monkeypatch.setattr("bast_agent.entrypoints.cli.uvicorn.run", fake_run)

    assert main([], clock=FakeClock(), ids=FakeIdSource(), llm=ScriptedLlm()) == 0

    assert callable(served["app"])
    assert served["kwargs"] == {"host": "127.0.0.1", "port": 8001}
