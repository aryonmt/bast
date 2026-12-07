"""Vendor-neutral CI/CD gate client for invoking the BAST REST API (T18).

Designed for Azure DevOps Pipelines and any other CI/CD runner:
1. Submits a security test run via ``POST /v1/runs`` using build/version metadata and
   secret environment variable references (never plaintext passwords).
2. Polls ``GET /v1/runs/{run_id}`` until completion or timeout.
3. Downloads ``summary.json`` and ``final_report.md`` into an artifact directory.
4. Evaluates ``PASS`` / ``FAIL`` / ``INCONCLUSIVE`` against configurable severity and
   inconclusive policies, emits optional Azure DevOps logging commands, and returns a
   deterministic process exit code (``0``, ``1``, or ``2``).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_INCONCLUSIVE = 2
_HTTP_OK = 200
_HTTP_ACCEPTED = 202
_DEFAULT_POLL_SECONDS = 5.0
_DEFAULT_TIMEOUT_SECONDS = 900.0
_TERMINAL_STATES = frozenset({"COMPLETED", "ERROR", "CANCELLED", "FAILED", "ABORTED"})
_SEVERITY_RANK: dict[str, int] = {"low": 1, "medium": 2, "high": 3, "critical": 4}


@dataclass(frozen=True, slots=True)
class CiGateConfig:
    """Inputs required to trigger, poll, download, and evaluate one BAST CI run."""

    api_url: str
    api_token: str
    target_base_url: str
    ba_doc_path: Path
    accounts_file: Path
    build_id: str
    version: str
    environment: str = "qa"
    run_level: str = "qa"
    fail_on_severity: str = "high"
    potential_policy: str = "warn"
    inconclusive_policy: str = "fail"
    openapi_url: str | None = None
    target_token_env: str | None = None
    doc_id: str | None = None
    artifacts_dir: Path = Path("bast-artifacts")
    poll_seconds: float = _DEFAULT_POLL_SECONDS
    timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS
    azure_devops: bool = False


@dataclass(frozen=True, slots=True)
class GateDecision:
    """Evaluated CI gate decision derived from ``summary.json`` and policy thresholds."""

    verdict: str
    exit_code: int
    message: str
    blocking_count: int = 0
    azure_command: str | None = None


def evaluate_gate(
    summary: Mapping[str, Any],
    *,
    fail_on_severity: str = "high",
    potential_policy: str = "warn",
    inconclusive_policy: str = "fail",
) -> GateDecision:
    """Evaluate a BAST ``summary.json`` payload against the configured CI gate policy."""
    verdict = str(summary.get("verdict") or "not_assessed")
    if verdict == "PASS":
        return GateDecision(
            verdict=verdict,
            exit_code=EXIT_PASS,
            message="BAST gate PASSED: no confirmed vulnerabilities in tested scope.",
        )

    if verdict == "FAIL":
        return _evaluate_fail_verdict(
            summary,
            fail_on_severity=fail_on_severity,
            potential_policy=potential_policy,
            inconclusive_policy=inconclusive_policy,
        )

    if inconclusive_policy.lower() == "warn":
        msg = f"BAST gate {verdict}: continuing with warning per inconclusive_policy=warn."
        return GateDecision(
            verdict=verdict,
            exit_code=EXIT_PASS,
            message=msg,
            azure_command=f"##vso[task.complete result=SucceededWithIssues;]{msg}",
        )
    msg = f"BAST gate {verdict}: stopping pipeline per inconclusive_policy=fail."
    return GateDecision(
        verdict=verdict,
        exit_code=EXIT_INCONCLUSIVE,
        message=msg,
        azure_command=f"##vso[task.logissue type=error]{msg}",
    )


def _evaluate_fail_verdict(
    summary: Mapping[str, Any],
    *,
    fail_on_severity: str,
    potential_policy: str,
    inconclusive_policy: str,
) -> GateDecision:
    threshold = _SEVERITY_RANK.get(fail_on_severity.lower(), _SEVERITY_RANK["high"])
    confirmed = [item for item in summary.get("confirmed_findings") or () if isinstance(item, dict)]
    blocking = [
        item
        for item in confirmed
        if _SEVERITY_RANK.get(
            str(item.get("severity") or "medium").lower(), _SEVERITY_RANK["medium"]
        )
        >= threshold
    ]
    if blocking or not confirmed:
        count = len(blocking) if blocking else 1
        msg = (
            f"BAST gate FAILED: {count} confirmed finding(s) at or above "
            f"severity '{fail_on_severity}'."
        )
        return GateDecision(
            verdict="FAIL",
            exit_code=EXIT_FAIL,
            message=msg,
            blocking_count=count,
            azure_command=f"##vso[task.logissue type=error]{msg}",
        )
    stats = summary.get("findings_summary")
    counts = stats if isinstance(stats, dict) else {}
    unresolved = int(counts.get("inconclusive") or 0) + int(counts.get("not_tested") or 0)
    if unresolved > 0 and inconclusive_policy.lower() == "fail":
        msg = (
            f"BAST gate INCONCLUSIVE: {unresolved} inconclusive/untested scenario(s) "
            "with inconclusive_policy=fail."
        )
        return GateDecision(
            verdict="INCONCLUSIVE",
            exit_code=EXIT_INCONCLUSIVE,
            message=msg,
            azure_command=f"##vso[task.logissue type=error]{msg}",
        )
    suspected = int(counts.get("suspected") or 0)
    if suspected > 0 and potential_policy.lower() == "fail":
        msg = f"BAST gate FAILED: {suspected} suspected finding(s) with potential_policy=fail."
        return GateDecision(
            verdict="FAIL",
            exit_code=EXIT_FAIL,
            message=msg,
            blocking_count=suspected,
            azure_command=f"##vso[task.logissue type=error]{msg}",
        )
    msg = (
        f"BAST gate PASSED with warning: {len(confirmed)} confirmed finding(s) "
        f"below threshold '{fail_on_severity}'."
    )
    return GateDecision(
        verdict="FAIL",
        exit_code=EXIT_PASS,
        message=msg,
        blocking_count=0,
        azure_command=f"##vso[task.logissue type=warning]{msg}",
    )


def build_create_run_payload(config: CiGateConfig) -> dict[str, Any]:
    """Build a ``POST /v1/runs`` request body from CI configuration and local files."""
    markdown = config.ba_doc_path.read_text(encoding="utf-8")
    raw_accounts = json.loads(config.accounts_file.read_text(encoding="utf-8"))
    accounts = raw_accounts.get("accounts") if isinstance(raw_accounts, dict) else raw_accounts
    if not isinstance(accounts, list):
        msg = f"Accounts file '{config.accounts_file}' must contain a JSON list or 'accounts' key."
        raise TypeError(msg)

    target: dict[str, Any] = {"base_url": config.target_base_url}
    if config.target_token_env:
        target["token_env"] = config.target_token_env

    payload: dict[str, Any] = {
        "target": target,
        "accounts": accounts,
        "build": {
            "build_id": config.build_id,
            "version": config.version,
            "environment": config.environment,
        },
        "document": {
            "doc_id": config.doc_id or config.ba_doc_path.stem,
            "version": config.version,
            "markdown": markdown,
        },
        "run_level": config.run_level,
        "gate": {
            "fail_on_severity": config.fail_on_severity,
            "potential_policy": config.potential_policy,
            "inconclusive_policy": config.inconclusive_policy,
        },
    }
    if config.openapi_url:
        payload["api_docs"] = {"openapi_url": config.openapi_url}
    return payload


def run_ci_gate(
    config: CiGateConfig,
    *,
    client: httpx.Client | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    monotonic_fn: Callable[[], float] = time.monotonic,
    write_fn: Callable[[str], int] | None = None,
) -> GateDecision:
    """Trigger a BAST run, wait for completion, save report artifacts, and evaluate the gate."""
    out = write_fn or sys.stdout.write
    headers = {"Authorization": f"Bearer {config.api_token}"}
    base_url = config.api_url.rstrip("/")
    payload = build_create_run_payload(config)

    owns_client = client is None
    http = client or httpx.Client(base_url=base_url, timeout=60.0, trust_env=False)
    try:
        resp = http.post("/v1/runs", json=payload, headers=headers)
        if resp.status_code not in {_HTTP_OK, _HTTP_ACCEPTED}:
            msg = f"POST /v1/runs failed with HTTP {resp.status_code}: {resp.text[:300]}"
            return _error_decision(msg, azure_devops=config.azure_devops, out=out)

        run_id = str(resp.json()["run_id"])
        out(f"[BAST] Started run {run_id} (build={config.build_id}, env={config.environment})\n")

        final_state = _poll_until_done(
            http,
            run_id=run_id,
            headers=headers,
            poll_seconds=config.poll_seconds,
            timeout_seconds=config.timeout_seconds,
            sleep_fn=sleep_fn,
            monotonic_fn=monotonic_fn,
            out=out,
        )
        if final_state != "COMPLETED":
            msg = f"BAST run {run_id} ended with state {final_state}."
            return _error_decision(msg, azure_devops=config.azure_devops, out=out)

        summary = _download_artifacts(
            http,
            run_id=run_id,
            headers=headers,
            artifacts_dir=config.artifacts_dir,
        )
    finally:
        if owns_client:
            http.close()

    decision = evaluate_gate(
        summary,
        fail_on_severity=config.fail_on_severity,
        potential_policy=config.potential_policy,
        inconclusive_policy=config.inconclusive_policy,
    )
    out(f"[BAST] {decision.message} (exit_code={decision.exit_code})\n")
    if config.azure_devops and decision.azure_command:
        out(f"{decision.azure_command}\n")
    return decision


def _poll_until_done(  # noqa: PLR0913 - explicit timing hooks for deterministic unit testing
    http: httpx.Client,
    *,
    run_id: str,
    headers: Mapping[str, str],
    poll_seconds: float,
    timeout_seconds: float,
    sleep_fn: Callable[[float], None],
    monotonic_fn: Callable[[], float],
    out: Callable[[str], int],
) -> str:
    deadline = monotonic_fn() + timeout_seconds
    last_stage: str | None = None
    while True:
        st_resp = http.get(f"/v1/runs/{run_id}", headers=headers)
        if st_resp.status_code != _HTTP_OK:
            return f"HTTP_{st_resp.status_code}"
        data = st_resp.json()
        state = str(data.get("state") or "UNKNOWN")
        stage = data.get("stage")
        if isinstance(stage, str) and stage != last_stage:
            out(f"[BAST] run={run_id} state={state} stage={stage}\n")
            last_stage = stage
        if state in _TERMINAL_STATES:
            return state
        if monotonic_fn() >= deadline:
            http.post(f"/v1/runs/{run_id}/cancel", headers=headers)
            return "TIMEOUT"
        sleep_fn(poll_seconds)


def _download_artifacts(
    http: httpx.Client,
    *,
    run_id: str,
    headers: Mapping[str, str],
    artifacts_dir: Path,
) -> dict[str, Any]:
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    report_resp = http.get(f"/v1/runs/{run_id}/report", headers=headers)
    report_resp.raise_for_status()
    summary: dict[str, Any] = report_resp.json()
    (artifacts_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    md_resp = http.get(f"/v1/runs/{run_id}/report.md", headers=headers)
    if md_resp.status_code == _HTTP_OK:
        (artifacts_dir / "final_report.md").write_text(md_resp.text, encoding="utf-8")
    return summary


def _error_decision(message: str, *, azure_devops: bool, out: Callable[[str], int]) -> GateDecision:
    azure_cmd = f"##vso[task.logissue type=error]{message}"
    out(f"[BAST] ERROR: {message}\n")
    if azure_devops:
        out(f"{azure_cmd}\n")
    return GateDecision(
        verdict="ERROR",
        exit_code=EXIT_FAIL,
        message=message,
        azure_command=azure_cmd,
    )


def parse_args(argv: Sequence[str] | None = None) -> CiGateConfig:
    """Parse CLI arguments with environment-variable defaults for CI pipelines."""
    parser = argparse.ArgumentParser(description="Run BAST security gate via REST API.")
    parser.add_argument(
        "--api-url", default=os.environ.get("BAST_API_URL", "http://127.0.0.1:8000")
    )
    parser.add_argument("--api-token", default=os.environ.get("BAST_API_TOKEN", ""))
    parser.add_argument("--target-url", default=os.environ.get("TARGET_BASE_URL", ""))
    parser.add_argument("--openapi-url", default=os.environ.get("OPENAPI_URL") or None)
    parser.add_argument("--target-token-env", default=os.environ.get("TARGET_TOKEN_ENV") or None)
    parser.add_argument("--ba-doc", default=os.environ.get("BA_DOC_PATH", ""))
    parser.add_argument("--accounts-file", default=os.environ.get("ACCOUNTS_JSON", ""))
    parser.add_argument(
        "--build-id",
        default=os.environ.get("BUILD_BUILDID") or os.environ.get("BUILD_ID", "local-1"),
    )
    parser.add_argument(
        "--version",
        default=os.environ.get("BUILD_SOURCEVERSION") or os.environ.get("BUILD_VERSION", "0.1.0"),
    )
    parser.add_argument("--environment", default=os.environ.get("BAST_ENVIRONMENT", "qa"))
    parser.add_argument("--run-level", default=os.environ.get("BAST_RUN_LEVEL", "qa"))
    parser.add_argument(
        "--fail-on-severity",
        default=os.environ.get("BAST_FAIL_ON_SEVERITY", "high"),
    )
    parser.add_argument(
        "--inconclusive-policy",
        default=os.environ.get("BAST_INCONCLUSIVE_POLICY", "fail"),
    )
    parser.add_argument(
        "--artifacts-dir", default=os.environ.get("BAST_ARTIFACTS_DIR", "bast-artifacts")
    )
    parser.add_argument(
        "--poll-seconds",
        type=float,
        default=float(os.environ.get("BAST_POLL_SECONDS", str(_DEFAULT_POLL_SECONDS))),
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=float(os.environ.get("BAST_TIMEOUT_SECONDS", str(_DEFAULT_TIMEOUT_SECONDS))),
    )
    parser.add_argument(
        "--azure-devops",
        action="store_true",
        default=bool(os.environ.get("TF_BUILD")),
    )
    ns = parser.parse_args(argv)
    return CiGateConfig(
        api_url=ns.api_url,
        api_token=ns.api_token,
        target_base_url=ns.target_url,
        openapi_url=ns.openapi_url,
        target_token_env=ns.target_token_env,
        ba_doc_path=Path(ns.ba_doc),
        accounts_file=Path(ns.accounts_file),
        build_id=ns.build_id,
        version=ns.version,
        environment=ns.environment,
        run_level=ns.run_level,
        fail_on_severity=ns.fail_on_severity,
        inconclusive_policy=ns.inconclusive_policy,
        artifacts_dir=Path(ns.artifacts_dir),
        poll_seconds=ns.poll_seconds,
        timeout_seconds=ns.timeout_seconds,
        azure_devops=ns.azure_devops,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning the evaluated CI gate exit code."""
    config = parse_args(argv)
    decision = run_ci_gate(config)
    return decision.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
