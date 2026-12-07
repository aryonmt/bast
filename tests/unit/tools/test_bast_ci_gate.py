"""Unit tests for ``tools/bast_ci_gate.py`` (T18 Azure DevOps / CI gate client)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import httpx
import pytest
from tools.bast_ci_gate import (
    EXIT_FAIL,
    EXIT_INCONCLUSIVE,
    EXIT_PASS,
    CiGateConfig,
    build_create_run_payload,
    evaluate_gate,
    run_ci_gate,
)

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.unit


def test_create_payload_rejects_non_list_accounts(tmp_path: Path) -> None:
    document = tmp_path / "document.md"
    document.write_text("# Rules", encoding="utf-8")
    accounts = tmp_path / "accounts.json"
    accounts.write_text('{"accounts": null}', encoding="utf-8")
    config = CiGateConfig(
        api_url="http://bast.local",
        api_token="test",
        target_base_url="http://target.local",
        ba_doc_path=document,
        accounts_file=accounts,
        build_id="test",
        version="1",
    )
    with pytest.raises(TypeError, match="must contain a JSON list"):
        build_create_run_payload(config)


def test_evaluate_gate_handles_pass_fail_severity_and_inconclusive_policies() -> None:
    assert evaluate_gate({"verdict": "PASS"}).exit_code == EXIT_PASS

    fail_high = {
        "verdict": "FAIL",
        "confirmed_findings": [{"scenario_id": "SCN-1", "severity": "high"}],
    }
    dec_block = evaluate_gate(fail_high, fail_on_severity="high")
    assert dec_block.exit_code == EXIT_FAIL
    assert dec_block.blocking_count == 1
    assert dec_block.azure_command is not None
    assert "type=error" in dec_block.azure_command

    fail_low = {
        "verdict": "FAIL",
        "confirmed_findings": [{"scenario_id": "SCN-2", "severity": "low"}],
    }
    dec_warn = evaluate_gate(fail_low, fail_on_severity="high")
    assert dec_warn.exit_code == EXIT_PASS
    assert dec_warn.azure_command is not None
    assert "type=warning" in dec_warn.azure_command

    dec_inc_fail = evaluate_gate({"verdict": "INCONCLUSIVE"}, inconclusive_policy="fail")
    assert dec_inc_fail.exit_code == EXIT_INCONCLUSIVE

    dec_inc_warn = evaluate_gate({"verdict": "INCONCLUSIVE"}, inconclusive_policy="warn")
    assert dec_inc_warn.exit_code == EXIT_PASS
    assert dec_inc_warn.azure_command is not None
    assert "SucceededWithIssues" in dec_inc_warn.azure_command


def test_run_ci_gate_submits_polls_downloads_artifacts_and_blocks_on_fail(tmp_path: Path) -> None:
    ba_doc = tmp_path / "ba.md"
    ba_doc.write_text("# Sample System\n\nRule 1: only admins may approve.\n", encoding="utf-8")
    accounts = tmp_path / "accounts.json"
    accounts.write_text(
        json.dumps(
            [
                {"role": "user", "username": "u1", "password_env": "BAST_PW_U1"},
                {"role": "admin", "username": "a1", "password_env": "BAST_PW_A1"},
            ]
        ),
        encoding="utf-8",
    )
    out_dir = tmp_path / "artifacts"

    poll_calls = {"n": 0}
    captured_create: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer test-token"
        if request.method == "POST" and request.url.path == "/v1/runs":
            captured_create.update(json.loads(request.content.decode("utf-8")))
            return httpx.Response(202, json={"run_id": "run-42", "state": "QUEUED"})
        if request.method == "GET" and request.url.path == "/v1/runs/run-42":
            poll_calls["n"] += 1
            if poll_calls["n"] == 1:
                return httpx.Response(
                    200, json={"run_id": "run-42", "state": "RUNNING", "stage": "s08"}
                )
            return httpx.Response(
                200, json={"run_id": "run-42", "state": "COMPLETED", "stage": "s10"}
            )
        if request.method == "GET" and request.url.path == "/v1/runs/run-42/report":
            return httpx.Response(
                200,
                json={
                    "run_id": "run-42",
                    "verdict": "FAIL",
                    "exit_code": 1,
                    "confirmed_findings": [{"scenario_id": "SCN-1", "severity": "critical"}],
                },
            )
        if request.method == "GET" and request.url.path == "/v1/runs/run-42/report.md":
            return httpx.Response(200, text="# Final Report\n- Gate: FAIL\n")
        return httpx.Response(404)

    logs: list[str] = []

    def record_log(text: str) -> int:
        logs.append(text)
        return len(text)

    cfg = CiGateConfig(
        api_url="http://bast.local",
        api_token="test-token",
        target_base_url="http://target.local",
        openapi_url="http://target.local/openapi.json",
        ba_doc_path=ba_doc,
        accounts_file=accounts,
        build_id="20261207.1",
        version="abc123",
        environment="qa",
        run_level="qa",
        fail_on_severity="high",
        inconclusive_policy="fail",
        artifacts_dir=out_dir,
        poll_seconds=0.0,
        azure_devops=True,
    )
    client = httpx.Client(base_url="http://bast.local", transport=httpx.MockTransport(handler))
    decision = run_ci_gate(
        cfg,
        client=client,
        sleep_fn=lambda _s: None,
        write_fn=record_log,
    )
    client.close()

    assert decision.exit_code == EXIT_FAIL
    assert captured_create["build"] == {
        "build_id": "20261207.1",
        "version": "abc123",
        "environment": "qa",
    }
    assert (out_dir / "summary.json").exists()
    assert (out_dir / "final_report.md").exists()
    assert any("##vso[task.logissue type=error]" in line for line in logs)
