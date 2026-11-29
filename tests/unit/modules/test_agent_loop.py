"""Unit tests for stage 8 (``s08_agent_loop``): GET-only probing of the allowlisted target.

The probe is a fake; no network. The stage must never send anything but GET, and only to paths
that appear in the OpenAPI document of the run.
"""

import json

import pytest

from bast_agent.domain.request import DocumentInput, RunRequest
from bast_agent.modules.agent_loop import AgentLoopStage, ProbeLimits
from bast_agent.modules.stage import StageContext
from tests.fakes.run_store import InMemoryRunStore
from tests.fakes.target_probe import FakeTargetProbe

pytestmark = pytest.mark.unit

RUN_ID = "20261125T101500Z-000001"
OPENAPI = {
    "openapi": "3.0.0",
    "paths": {
        "/health": {"get": {"responses": {"200": {"description": "ok"}}}},
        "/api/v1/loans": {"get": {}, "post": {}},
        "/api/v1/loans/{loan_id}": {"get": {}},
        "/api/v1/transfers": {"post": {}},
    },
}


def _request() -> RunRequest:
    return RunRequest(document=DocumentInput(doc_id="d", version="1", markdown="# A\n"))


def _ctx(store: InMemoryRunStore) -> StageContext:
    return StageContext(run_id=RUN_ID, store=store)


def test_stage_probes_only_get_paths_without_parameters(store):
    probe = FakeTargetProbe(responses={"/health": 200, "/api/v1/loans": 200})
    stage = AgentLoopStage(probe=probe, openapi=OPENAPI, limits=ProbeLimits())

    result = stage.run(_request(), _ctx(store))

    assert probe.requested_paths == ["/health", "/api/v1/loans"]
    assert probe.methods == {"GET"}
    assert result.artifact_paths() == ["probes.json"]


def test_stage_never_sends_a_non_get_request(store):
    probe = FakeTargetProbe(responses={})
    stage = AgentLoopStage(probe=probe, openapi=OPENAPI, limits=ProbeLimits())

    stage.run(_request(), _ctx(store))

    assert all(method == "GET" for method in probe.methods)
    assert "/api/v1/transfers" not in probe.requested_paths


def test_probes_json_records_every_request_and_its_status(store):
    probe = FakeTargetProbe(responses={"/health": 200, "/api/v1/loans": 403})
    stage = AgentLoopStage(probe=probe, openapi=OPENAPI, limits=ProbeLimits())

    stage.run(_request(), _ctx(store))

    data = json.loads(store.read_text(RUN_ID, "probes.json"))
    assert data["requests"] == [
        {"method": "GET", "path": "/health", "status": 200},
        {"method": "GET", "path": "/api/v1/loans", "status": 403},
    ]


def test_stage_respects_the_request_budget(store):
    many: dict[str, dict[str, dict[str, object]]] = {f"/p{i}": {"get": {}} for i in range(50)}
    probe = FakeTargetProbe(responses={})
    stage = AgentLoopStage(probe=probe, openapi={"paths": many}, limits=ProbeLimits(max_requests=5))

    stage.run(_request(), _ctx(store))

    assert len(probe.requested_paths) == 5


def test_a_probe_error_is_recorded_not_raised(store):
    probe = FakeTargetProbe(responses={"/health": 200}, fail_on={"/api/v1/loans"})
    stage = AgentLoopStage(probe=probe, openapi=OPENAPI, limits=ProbeLimits())

    result = stage.run(_request(), _ctx(store))

    data = json.loads(store.read_text(RUN_ID, "probes.json"))
    failed = next(r for r in data["requests"] if r["path"] == "/api/v1/loans")
    assert failed["status"] is None
    assert "error" in failed
    assert result.summary["errors"] == 1


def test_stage_without_a_probe_records_why_it_did_not_probe(store):
    stage = AgentLoopStage(probe=None, openapi=OPENAPI, limits=ProbeLimits())

    result = stage.run(_request(), _ctx(store))

    assert result.artifact_paths() == ["probes.json"]
    data = json.loads(store.read_text(RUN_ID, "probes.json"))
    assert data == {"requests": [], "skipped": "no_target"}
    assert result.summary == {"requests": 0, "errors": 0, "skipped": "no_target"}
