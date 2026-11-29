"""Unit tests for stage 10 (``s10_report``): writes ``summary.json`` from the run's own evidence.

The summary reports counts from the probe results of stage 8. It must never report a verdict it
cannot back with evidence, so with no probes it says so instead of claiming a pass.
"""

import json

import pytest

from bast_agent.domain.request import DocumentInput, RunRequest
from bast_agent.modules.report import SUMMARY_ARTIFACT, ReportStage
from bast_agent.modules.stage import StageContext
from tests.fakes.run_store import InMemoryRunStore

pytestmark = pytest.mark.unit

RUN_ID = "20261125T101500Z-000001"


def _request() -> RunRequest:
    return RunRequest(document=DocumentInput(doc_id="d", version="1", markdown="# A\n"))


def _store_with_probes(store: InMemoryRunStore, requests: list[dict[str, object]]) -> None:
    store.write_json(RUN_ID, "probes.json", {"requests": requests})


def test_summary_counts_probe_results_and_is_written(store):
    _store_with_probes(
        store,
        [
            {"method": "GET", "path": "/health", "status": 200},
            {"method": "GET", "path": "/api/v1/loans", "status": 403},
            {"method": "GET", "path": "/x", "status": None, "error": "OSError"},
        ],
    )

    result = ReportStage().run(_request(), StageContext(run_id=RUN_ID, store=store))

    summary = json.loads(store.read_text(RUN_ID, SUMMARY_ARTIFACT))
    assert summary["probes"] == {"total": 3, "ok": 1, "denied": 1, "errors": 1}
    assert result.artifact_paths() == [SUMMARY_ARTIFACT]


def test_summary_states_no_verdict_when_no_probes_ran(store):
    ReportStage().run(_request(), StageContext(run_id=RUN_ID, store=store))

    summary = json.loads(store.read_text(RUN_ID, SUMMARY_ARTIFACT))
    assert summary["verdict"] == "not_assessed"
    assert summary["probes"]["total"] == 0


def test_summary_never_claims_a_pass_from_probes_alone(store):
    _store_with_probes(store, [{"method": "GET", "path": "/health", "status": 200}])

    ReportStage().run(_request(), StageContext(run_id=RUN_ID, store=store))

    summary = json.loads(store.read_text(RUN_ID, SUMMARY_ARTIFACT))
    assert summary["verdict"] == "not_assessed"
    assert "no adjudication" in summary["note"]
