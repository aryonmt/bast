"""Integration tests for the FastAPI REST API using TestClient and offline fakes."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, TypeVar

import pytest
from pydantic import BaseModel, SecretStr

from bast_agent.domain.business_model import BlockCoverage, SectionExtractionPayload
from bast_agent.domain.run import RunState, RunStatus
from bast_agent.entrypoints.api.app import create_app
from bast_agent.entrypoints.settings import Settings
from bast_agent.ports.llm_provider import LlmRequest, LlmResponse
from tests.fakes.time_and_ids import FakeClock

if TYPE_CHECKING:
    from collections.abc import Awaitable, MutableMapping
    from pathlib import Path

    from starlette.types import ASGIApp

T = TypeVar("T", bound=BaseModel)


class _SeqIds:
    """Deterministic sequential id source (run ids are built from ``token_hex``)."""

    def __init__(self) -> None:
        self._n = 0

    def token_hex(self, nbytes: int) -> str:
        self._n += 1
        return f"{self._n:0{2 * nbytes}x}"


class _FakeLlm:
    """Offline LlmProvider double with optional blocking gate for concurrency tests."""

    def __init__(self, gate: threading.Event | None = None) -> None:
        self._gate = gate

    def generate_structured(self, request: LlmRequest[T]) -> LlmResponse[T]:
        if self._gate is not None:
            self._gate.wait(timeout=5.0)
        payload = SectionExtractionPayload(
            block_coverage=[
                BlockCoverage(
                    block_id="B-01-01",
                    disposition="context_only",
                    semantic_review="not_required",
                )
            ]
        )
        parsed = request.response_schema.model_validate(payload.model_dump())
        return LlmResponse(
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            model="fake-model",
            model_version="1.0",
            duration_ms=5,
        )


def _valid_body() -> dict[str, object]:
    return {
        "target": {"base_url": "https://orders-qa.internal:8443"},
        "accounts": [
            {"role": "customer", "username": "alice", "password_env": "BAST_PW_ALICE"},
            {"role": "manager", "username": "mina", "password_env": "BAST_PW_MINA"},
        ],
        "api_docs": {"openapi_url": "https://orders-qa.internal:8443/openapi.json"},
        "build": {"build_id": "20261124.3", "version": "1.8.0", "environment": "qa"},
        "document": {"doc_id": "orders-ba", "version": "7", "markdown": "# Orders\nRule text."},
        "run_level": "qa",
        "gate": {
            "fail_on_severity": "medium",
            "potential_policy": "warn",
            "inconclusive_policy": "fail",
        },
        "hints": {"reset_endpoint": "/internal/reset"},
        "rules_override": None,
    }


def _make_settings(tmp_path: Path, token: str = "test-service-token") -> Settings:  # noqa: S107 - test token
    return Settings(
        runs_root=tmp_path / "runs",
        service_token=SecretStr(token),
        target_allowlist=["orders-qa.internal:8443"],
        password_env_prefix="BAST_PW_",
        max_document_bytes=512_000,
    )


def _auth_headers(token: str = "test-service-token") -> dict[str, str]:  # noqa: S107 - test token
    return {"Authorization": f"Bearer {token}"}


def _drive(coro: Awaitable[None]) -> None:
    """Run an ASGI call that never suspends (async handlers only do quick, synchronous work).

    Event loops are avoided on purpose: the test socket guard blocks the Windows proactor loop.
    """
    try:
        coro.__await__().send(None)
    except StopIteration:
        return
    msg = "the request suspended; handlers must not wait on I/O in tests"
    raise AssertionError(msg)


@dataclass(frozen=True)
class _Response:
    """Minimal HTTP response captured from the ASGI app."""

    status_code: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> Any:
        """Decode the body as JSON."""
        return json.loads(self.body)


class _Client:
    """Drives the ASGI app with one event loop per request (no HTTP client library needed)."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    def get(self, path: str, *, headers: dict[str, str] | None = None) -> _Response:
        """Send a GET request."""
        return self._send("GET", path, None, headers)

    def post(
        self,
        path: str,
        *,
        json: object = None,
        headers: dict[str, str] | None = None,
    ) -> _Response:
        """Send a POST request with an optional JSON body."""
        return self._send("POST", path, json, headers)

    def _send(
        self,
        method: str,
        path: str,
        payload: object,
        headers: dict[str, str] | None,
    ) -> _Response:
        body = b"" if payload is None else json.dumps(payload).encode("utf-8")
        raw_headers = [(b"content-type", b"application/json")] if payload is not None else []
        raw_headers += [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        scope: dict[str, Any] = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "headers": raw_headers,
            "server": ("testserver", 80),
            "client": ("testclient", 50000),
        }
        messages: list[dict[str, Any]] = []

        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message: MutableMapping[str, Any]) -> None:
            messages.append(dict(message))

        _drive(self._app(scope, receive, send))
        start = messages[0]
        response_headers = {k.decode().lower(): v.decode() for k, v in start["headers"]}
        response_body = b"".join(m.get("body", b"") for m in messages[1:])
        return _Response(start["status"], response_headers, response_body)


@pytest.mark.integration
def test_create_app_fails_fast_when_service_token_missing(tmp_path: Path) -> None:
    """Service must refuse to start if BAST_SERVICE_TOKEN is empty."""
    settings = _make_settings(tmp_path, token="")
    with pytest.raises(ValueError, match="BAST_SERVICE_TOKEN"):
        create_app(settings=settings, llm=_FakeLlm())


@pytest.mark.integration
def test_healthz_is_open_and_v1_requires_bearer_token(tmp_path: Path) -> None:
    """GET /healthz needs no auth; /v1/runs rejects missing or wrong tokens with 401."""
    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        clock=FakeClock(),
        ids=_SeqIds(),
        env={"BAST_PW_ALICE": "pw1", "BAST_PW_MINA": "pw2"},
    )
    client = _Client(app)

    assert client.get("/healthz").status_code == 200
    no_auth = client.post("/v1/runs", json=_valid_body())
    assert no_auth.status_code == 401
    assert no_auth.json()["code"] == "UNAUTHORIZED"

    bad_auth = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers("wrong"))
    assert bad_auth.status_code == 401
    assert bad_auth.json()["code"] == "UNAUTHORIZED"


@pytest.mark.integration
def test_post_run_lifecycle_artifacts_and_report_not_ready(tmp_path: Path) -> None:
    """Starting a run returns 202, writes metadata without secrets, and finishes COMPLETED."""
    env = {"BAST_PW_ALICE": "super-secret-alice", "BAST_PW_MINA": "super-secret-mina"}
    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        clock=FakeClock(),
        ids=_SeqIds(),
        env=env,
    )
    client = _Client(app)

    resp = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers())
    assert resp.status_code == 202
    data = resp.json()
    run_id = data["run_id"]
    assert data["state"] == "QUEUED"
    assert resp.headers["location"] == f"/v1/runs/{run_id}"

    # Poll until the background thread finishes
    status_data: dict[str, object] = {}
    for _ in range(50):
        st = client.get(f"/v1/runs/{run_id}", headers=_auth_headers())
        assert st.status_code == 200
        status_data = st.json()
        if status_data["state"] not in {"QUEUED", "RUNNING"}:
            break
        time.sleep(0.02)

    assert status_data["state"] == "COMPLETED"

    # Report does not exist yet (stage 10 not implemented) -> 409 REPORT_NOT_READY
    rep = client.get(f"/v1/runs/{run_id}/report", headers=_auth_headers())
    assert rep.status_code == 409
    assert rep.json()["code"] == "REPORT_NOT_READY"

    # Cancel on a finished run -> 409 RUN_ALREADY_FINISHED
    cancel = client.post(f"/v1/runs/{run_id}/cancel", headers=_auth_headers())
    assert cancel.status_code == 409
    assert cancel.json()["code"] == "RUN_ALREADY_FINISHED"

    # Verify run folder files and ensure no secret values were persisted
    run_dir = tmp_path / "runs" / run_id
    assert (run_dir / "target.json").exists()
    assert (run_dir / "accounts.json").exists()
    assert (run_dir / "run_config.json").exists()
    assert (run_dir / "hints.json").exists()
    assert not (run_dir / "rules_override.json").exists()
    for path in run_dir.rglob("*"):
        if path.is_file():
            content = path.read_text(encoding="utf-8")
            assert "super-secret-alice" not in content
            assert "super-secret-mina" not in content


@pytest.mark.integration
def test_second_concurrent_run_returns_409_and_cancel_stops_active_run(tmp_path: Path) -> None:
    """While a run is active, a second POST returns 409 RUN_IN_PROGRESS and cancel returns 202."""
    gate = threading.Event()
    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(gate=gate),
        clock=FakeClock(),
        ids=_SeqIds(),
        env={"BAST_PW_ALICE": "pw1", "BAST_PW_MINA": "pw2"},
    )
    client = _Client(app)

    first = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers())
    assert first.status_code == 202
    active_id = first.json()["run_id"]

    second = client.post("/v1/runs", json=_valid_body(), headers=_auth_headers())
    assert second.status_code == 409
    assert second.json()["code"] == "RUN_IN_PROGRESS"
    assert active_id in second.json()["message"]

    cancel = client.post(f"/v1/runs/{active_id}/cancel", headers=_auth_headers())
    assert cancel.status_code == 202
    gate.set()

    for _ in range(50):
        st = client.get(f"/v1/runs/{active_id}", headers=_auth_headers()).json()
        if st["state"] not in {"QUEUED", "RUNNING"}:
            break
        time.sleep(0.02)
    assert st["state"] in {"CANCELLED", "COMPLETED"}


@pytest.mark.integration
def test_startup_marks_leftover_running_and_queued_runs_as_aborted(tmp_path: Path) -> None:
    """On service start, runs left in RUNNING or QUEUED become ABORTED (service_restarted)."""
    runs_root = tmp_path / "runs"
    orphan_dir = runs_root / "20261127T090000Z-dead01"
    orphan_dir.mkdir(parents=True)
    orphan_status = RunStatus(
        run_id="20261127T090000Z-dead01",
        state=RunState.RUNNING,
        stage="s02_extract",
        started_at=datetime(2026, 11, 27, 9, 0, 0, tzinfo=UTC),
    )
    (orphan_dir / "status.json").write_text(orphan_status.model_dump_json(), encoding="utf-8")

    app = create_app(
        settings=_make_settings(tmp_path),
        llm=_FakeLlm(),
        clock=FakeClock(),
        ids=_SeqIds(),
    )
    client = _Client(app)

    res = client.get("/v1/runs/20261127T090000Z-dead01", headers=_auth_headers())
    assert res.status_code == 200
    body = res.json()
    assert body["state"] == "ABORTED"
    assert body["error_code"] == "service_restarted"


@pytest.mark.integration
def test_report_endpoint_returns_summary_json_when_present(tmp_path: Path) -> None:
    """When a finished run has summary.json, GET /v1/runs/{id}/report returns 200 with it."""
    runs_root = tmp_path / "runs"
    run_dir = runs_root / "20261127T090000Z-d0e0e1"
    run_dir.mkdir(parents=True)
    done_status = RunStatus(
        run_id="20261127T090000Z-d0e0e1",
        state=RunState.COMPLETED,
        stage="s10_report",
        started_at=datetime(2026, 11, 27, 9, 0, 0, tzinfo=UTC),
        finished_at=datetime(2026, 11, 27, 9, 5, 0, tzinfo=UTC),
    )
    (run_dir / "status.json").write_text(done_status.model_dump_json(), encoding="utf-8")
    summary = {"gate_status": "INCONCLUSIVE", "confirmed": 0, "inconclusive": 2}
    (run_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")

    app = create_app(settings=_make_settings(tmp_path), llm=_FakeLlm(), clock=FakeClock())
    client = _Client(app)

    res = client.get("/v1/runs/20261127T090000Z-d0e0e1/report", headers=_auth_headers())
    assert res.status_code == 200
    assert res.json() == summary
