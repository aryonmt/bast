"""Publish and verify the analysis handoff commit marker."""

import json
from dataclasses import dataclass
from typing import Any

from bast_agent.domain.analysis_package import AnalysisManifest
from bast_agent.domain.run import ArtifactRef
from bast_agent.kernel.errors import Stage3DocumentMismatchError
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.stage import StageContext

_LEGACY_ARTIFACT_VERSIONS = {
    "blocks.json": "1.1",
    "model.json": "1.0",
    "analysis_intake.json": "1.0",
    "semantic_model.json": "1.1",
    "semantic_review.json": "1.1",
    "matrix.json": "1.0",
}
_ARTIFACT_VERSIONS = {
    "1.0": _LEGACY_ARTIFACT_VERSIONS,
    "1.1": {**_LEGACY_ARTIFACT_VERSIONS, "source_review.json": "1.1"},
}
_SNAPSHOTS = frozenset({"semantic_model.json", "semantic_review.json", "matrix.json"})


@dataclass(frozen=True, slots=True)
class AnalysisPackage:
    """Verified package metadata and decoded artifacts for an offline consumer."""

    manifest: AnalysisManifest
    artifacts: dict[str, dict[str, Any]]
    override_bytes: bytes | None = None


def _read_artifacts(ctx: StageContext, manifest: AnalysisManifest) -> dict[str, dict[str, Any]]:
    versions = _ARTIFACT_VERSIONS[manifest.schema_version]
    required = set(versions)
    if set(manifest.files) not in (required, required | {"rules_override.json"}):
        msg = "Manifest file inventory mismatch"
        raise Stage3DocumentMismatchError(msg)
    result: dict[str, dict[str, Any]] = {}
    for name, version in versions.items():
        raw = ctx.store.read_bytes(ctx.run_id, name)
        if manifest.files[name] != f"sha256:{sha256_hex(raw)}":
            msg = f"Artifact digest mismatch: {name}"
            raise Stage3DocumentMismatchError(msg)
        artifact = json.loads(raw)
        if (
            not isinstance(artifact, dict)
            or artifact.get("schema_version") != version
            or artifact.get("run_id") != manifest.run_id
            or artifact.get("document_hash") != manifest.document_hash
            or (name in _SNAPSHOTS and artifact.get("snapshot_id") != manifest.snapshot_id)
        ):
            msg = f"Artifact identity or version mismatch: {name}"
            raise Stage3DocumentMismatchError(msg)
        result[name] = artifact
    if result["analysis_intake.json"].get("inputs") != {
        name: manifest.files[name] for name in ("blocks.json", "model.json")
    }:
        msg = "Frozen input digest mismatch in intake"
        raise Stage3DocumentMismatchError(msg)
    if manifest.complete and (
        result["semantic_review.json"].get("semantic_complete") is not True
        or result["matrix.json"].get("global_incomplete") is not False
    ):
        msg = "Complete manifest contradicts analysis readiness"
        raise Stage3DocumentMismatchError(msg)
    if "source_review.json" in result:
        _verify_source_review(result, manifest)
    _verify_override(ctx, manifest, result["analysis_intake.json"].get("override_digest"))
    return result


def _verify_source_review(artifacts: dict[str, dict[str, Any]], manifest: AnalysisManifest) -> None:
    audit = artifacts["source_review.json"]
    review = artifacts["semantic_review.json"]
    if review.get("source_review_digest") != manifest.files["source_review.json"]:
        msg = "Source review digest does not match semantic review"
        raise Stage3DocumentMismatchError(msg)
    if audit.get("intake_digest") != manifest.files["analysis_intake.json"]:
        msg = "Source review does not match frozen intake"
        raise Stage3DocumentMismatchError(msg)
    coverage_complete = audit.get("coverage_complete")
    if (
        not isinstance(coverage_complete, bool)
        or review.get("coverage_complete") is not coverage_complete
        or (manifest.complete and not coverage_complete)
    ):
        msg = "Source review coverage contradicts semantic review"
        raise Stage3DocumentMismatchError(msg)


def _verify_override(
    ctx: StageContext, manifest: AnalysisManifest, override_digest: object
) -> None:
    override_present = "rules_override.json" in manifest.files
    if (override_digest is not None) != override_present:
        msg = "Override inventory mismatch"
        raise Stage3DocumentMismatchError(msg)
    if override_present:
        raw_override = ctx.store.read_bytes(ctx.run_id, "rules_override.json")
        if manifest.files["rules_override.json"] != f"sha256:{sha256_hex(raw_override)}" or (
            manifest.files["rules_override.json"] != override_digest
        ):
            msg = "Override digest mismatch"
            raise Stage3DocumentMismatchError(msg)


def publish_manifest(
    ctx: StageContext, *, document_hash: str, snapshot_id: str, complete: bool
) -> ArtifactRef:
    """Verify every artifact, then write and return the final commit marker."""
    files = {
        name: f"sha256:{sha256_hex(ctx.store.read_bytes(ctx.run_id, name))}"
        for name in _ARTIFACT_VERSIONS["1.1"]
    }
    intake = json.loads(ctx.store.read_bytes(ctx.run_id, "analysis_intake.json"))
    if isinstance(intake, dict) and intake.get("override_digest") is not None:
        files["rules_override.json"] = (
            f"sha256:{sha256_hex(ctx.store.read_bytes(ctx.run_id, 'rules_override.json'))}"
        )
    manifest = AnalysisManifest(
        run_id=ctx.run_id,
        document_hash=document_hash,
        snapshot_id=snapshot_id,
        complete=complete,
        files=files,
    )
    _read_artifacts(ctx, manifest)
    return ctx.write_json("analysis_manifest.json", manifest.model_dump(mode="json"))


def load_package(ctx: StageContext) -> AnalysisPackage:
    """Read and validate a committed package; partial completeness stays explicit."""
    manifest = AnalysisManifest.model_validate_json(
        ctx.store.read_bytes(ctx.run_id, "analysis_manifest.json")
    )
    if manifest.schema_version not in _ARTIFACT_VERSIONS or manifest.run_id != ctx.run_id:
        msg = "Manifest identity or version mismatch"
        raise Stage3DocumentMismatchError(msg)
    artifacts = _read_artifacts(ctx, manifest)
    override = (
        ctx.store.read_bytes(ctx.run_id, "rules_override.json")
        if "rules_override.json" in manifest.files
        else None
    )
    if (
        override is not None
        and f"sha256:{sha256_hex(override)}" != manifest.files["rules_override.json"]
    ):
        msg = "Override digest changed while loading"
        raise Stage3DocumentMismatchError(msg)
    return AnalysisPackage(manifest=manifest, artifacts=artifacts, override_bytes=override)
