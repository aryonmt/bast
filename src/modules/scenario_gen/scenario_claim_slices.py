"""Focused slices that send matrix claims without any scenario back to the model."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.modules.scenario_gen.scenario_coverage import matrix_claims
from src.modules.scenario_gen.scenario_slicing import (
    MAX_FULL_DOC_BYTES,
    ScenarioSlice,
    _collect_by_resources,
    _compact_claim,
    _group_rules_by_resource,
)
from src.modules.scenario_gen.scenario_slicing_context import (
    _map_excerpt_for_resources,
    _raw_blocks,
    _render_blocks,
    _slice_vocabulary,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from src.modules.doc_analysis.analysis_package import AnalysisPackage

__all__ = ["build_uncovered_claims_slices"]

_MAX_CLAIMS_PER_SLICE = 12


def build_uncovered_claims_slices(
    *,
    package: AnalysisPackage,
    uncovered_ids: Collection[str],
    system_map: Mapping[str, Any] | None,
) -> tuple[ScenarioSlice, ...]:
    """Build gap-closure slices for matrix claims that no validated scenario references.

    Args:
        package: Verified stage-5 package.
        uncovered_ids: Claim ids without any scenario.
        system_map: Decoded stage-6 map, or ``None`` when stage 6 was skipped.

    Returns:
        Slices of at most twelve claims each, empty when every claim has a scenario.
    """
    targets = [
        claim
        for claim in matrix_claims(package.artifacts["matrix.json"])
        if claim["claim_id"] in uncovered_ids
    ]
    if not targets:
        return ()
    blocks = _raw_blocks(package)
    full_doc = _render_blocks(blocks)
    doc_text = (
        full_doc
        if len(full_doc.encode("utf-8")) <= MAX_FULL_DOC_BYTES
        else _render_blocks(blocks[:80])
    )
    vocabulary = _slice_vocabulary(package.artifacts["model.json"])
    active_map = system_map if system_map and not system_map.get("skipped") else None
    claims_by_res, cands_by_res = _group_rules_by_resource(package.artifacts["matrix.json"])
    slices: list[ScenarioSlice] = []
    for start in range(0, len(targets), _MAX_CLAIMS_PER_SLICE):
        batch = targets[start : start + _MAX_CLAIMS_PER_SLICE]
        res_ids = {str(claim["scope"]["resource_id"]) for claim in batch}
        slices.append(
            ScenarioSlice(
                slice_id=f"uncovered_claims_{start // _MAX_CLAIMS_PER_SLICE + 1}",
                kind="uncovered_claims",
                resource_id=None,
                resource_ids=tuple(sorted(res_ids)),
                document_text=doc_text,
                claims=tuple(_collect_by_resources(claims_by_res, res_ids, 40)),
                rule_candidates=tuple(_collect_by_resources(cands_by_res, res_ids, 30)),
                principles=(),
                family_readiness=(),
                vocabulary=vocabulary,
                system_map_hint=_map_excerpt_for_resources(active_map, res_ids),
                target_claims=tuple(_compact_claim(claim) for claim in batch),
            )
        )
    return tuple(slices)
