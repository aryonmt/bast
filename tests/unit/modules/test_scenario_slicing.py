"""Stage 7 slicing keeps every rule instead of truncating oversized groups."""

from typing import Any

import pytest

from src.domain.analysis_package import AnalysisManifest
from src.modules.doc_analysis.analysis_package import AnalysisPackage
from src.modules.scenario_gen.scenario_slicing import MAX_RULES_PER_SLICE, build_scenario_slices

pytestmark = pytest.mark.unit


def test_unscoped_rules_beyond_one_slice_are_split_not_dropped() -> None:
    total = MAX_RULES_PER_SLICE * 2 + 5
    artifacts: dict[str, dict[str, Any]] = {
        "blocks.json": {"blocks": [{"id": "B-1", "text": "متن"}]},
        "model.json": {"entities": [], "business_roles": []},
        "matrix.json": {
            "claims": [{"claim_id": f"c{i}", "evidence": []} for i in range(total)],
            "rule_candidates": [],
            "family_readiness": [],
        },
    }
    package = AnalysisPackage(
        manifest=AnalysisManifest(
            run_id="20261205T100000Z-000001",
            document_hash="sha256:doc",
            snapshot_id="s",
            complete=True,
            files={},
        ),
        artifacts=artifacts,
    )

    slices = build_scenario_slices(package)

    cross = [item for item in slices if item.kind == "cross_entity"]
    assert len(cross) == 3
    assert len({item.slice_id for item in cross}) == 3
    assert all(len(item.claims) <= MAX_RULES_PER_SLICE for item in cross)
    assert {c["claim_id"] for item in cross for c in item.claims} == {f"c{i}" for i in range(total)}
