"""Stage 6 handoff must reject interrupted, mixed and modified packages."""

import json

import pytest

from bast_agent.kernel.errors import Stage3DocumentMismatchError
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.analysis_package import load_package, publish_manifest
from bast_agent.modules.stage import StageContext
from tests.fakes.run_store import InMemoryRunStore

pytestmark = pytest.mark.integration
RUN_ID = "20261130T100000Z-000001"


def _store() -> InMemoryRunStore:
    store = InMemoryRunStore()
    store.write_json(
        RUN_ID, "blocks.json", {"schema_version": "1.1", "run_id": RUN_ID, "document_hash": "doc"}
    )
    store.write_json(
        RUN_ID, "model.json", {"schema_version": "1.0", "run_id": RUN_ID, "document_hash": "doc"}
    )
    inputs = {
        name: f"sha256:{sha256_hex(store.read_bytes(RUN_ID, name))}"
        for name in ("blocks.json", "model.json")
    }
    store.write_json(
        RUN_ID,
        "analysis_intake.json",
        {"schema_version": "1.0", "run_id": RUN_ID, "document_hash": "doc", "inputs": inputs},
    )
    for name in ("semantic_model.json", "semantic_review.json", "matrix.json"):
        store.write_json(
            RUN_ID,
            name,
            {
                "schema_version": "1.1" if name != "matrix.json" else "1.0",
                "run_id": RUN_ID,
                "document_hash": "doc",
                "snapshot_id": "snap",
            },
        )
    return store


def test_published_manifest_validates_bytes_and_identity() -> None:
    store = _store()
    ctx = StageContext(run_id=RUN_ID, store=store)
    publish_manifest(ctx, document_hash="doc", snapshot_id="snap", complete=False)
    package = load_package(ctx)
    assert not package.manifest.complete
    assert package.manifest.snapshot_id == "snap"
    store.write_json(RUN_ID, "matrix.json", {"tampered": True})
    with pytest.raises(Stage3DocumentMismatchError, match="digest"):
        load_package(ctx)


def test_publisher_rejects_mixed_run_and_leaves_no_commit_marker() -> None:
    store = _store()
    store.write_json(
        RUN_ID,
        "matrix.json",
        {"schema_version": "1.0", "run_id": "other", "document_hash": "doc", "snapshot_id": "snap"},
    )
    ctx = StageContext(run_id=RUN_ID, store=store)
    with pytest.raises(Stage3DocumentMismatchError, match="identity"):
        publish_manifest(ctx, document_hash="doc", snapshot_id="snap", complete=False)
    assert (RUN_ID, "analysis_manifest.json") not in store.files


def test_complete_marker_cannot_be_published_without_complete_review_and_matrix() -> None:
    store = _store()
    ctx = StageContext(run_id=RUN_ID, store=store)
    with pytest.raises(Stage3DocumentMismatchError, match="readiness"):
        publish_manifest(ctx, document_hash="doc", snapshot_id="snap", complete=True)
    assert (RUN_ID, "analysis_manifest.json") not in store.files


def test_publisher_rejects_intake_pointing_at_other_source() -> None:
    store = _store()
    store.write_json(
        RUN_ID,
        "analysis_intake.json",
        {
            "schema_version": "1.0",
            "run_id": RUN_ID,
            "document_hash": "doc",
            "inputs": {"blocks.json": "sha256:wrong", "model.json": "sha256:wrong"},
        },
    )
    with pytest.raises(Stage3DocumentMismatchError, match="Frozen input digest"):
        publish_manifest(
            StageContext(run_id=RUN_ID, store=store),
            document_hash="doc",
            snapshot_id="snap",
            complete=False,
        )


def test_manifest_covers_optional_override_bytes() -> None:
    store = _store()
    store.write_text(RUN_ID, "rules_override.json", "[]")
    intake = json.loads(store.read_text(RUN_ID, "analysis_intake.json"))
    intake["override_digest"] = f"sha256:{sha256_hex('[]')}"
    store.write_json(RUN_ID, "analysis_intake.json", intake)
    ctx = StageContext(run_id=RUN_ID, store=store)
    manifest = publish_manifest(ctx, document_hash="doc", snapshot_id="snap", complete=False)
    assert manifest.files["rules_override.json"] == intake["override_digest"]
    store.write_text(RUN_ID, "rules_override.json", "[{}]")
    with pytest.raises(Stage3DocumentMismatchError, match="digest"):
        load_package(ctx)
