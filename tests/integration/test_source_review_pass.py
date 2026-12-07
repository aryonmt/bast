"""The source-first pass loads frozen inputs and persists a review audit."""

import json
from typing import Literal

import pytest
from pydantic import BaseModel

from src.domain.blocks import Block, DocumentBlocks
from src.modules.doc_analysis.analysis_intake import build_intake
from src.modules.doc_analysis.analysis_package import load_package
from src.modules.doc_analysis.s05_matrix import MatrixStage
from src.modules.doc_analysis.s4_semantic_judge import SemanticJudgeStage
from src.modules.doc_analysis.s4_source_review import SourceReviewer
from src.modules.doc_analysis.s4_source_review_pass import run_source_review_pass
from src.modules.stage import StageContext
from src.ports.llm_provider import LlmRequest, LlmResponse
from tests.fakes.run_store import InMemoryRunStore
from tests.fakes.time_and_ids import FakeClock

pytestmark = pytest.mark.integration
RUN_ID = "20261130T100000Z-000001"


class ContextReviewer:
    def __init__(self, disposition: Literal["context_only", "uncertain"] = "context_only") -> None:
        self.disposition = disposition
        self.payload: dict[str, object] = {}

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        assert "candidate-marker" not in request.user_prompt
        payload = json.loads(request.user_prompt)
        self.payload = payload
        windows = payload["windows"]
        parsed = request.response_schema.model_validate(
            {
                "items": [
                    {
                        "window_id": item["window_id"],
                        "answer": {"disposition": self.disposition, "claims": []},
                    }
                    for item in windows
                ]
            }
        )
        return LlmResponse(
            parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=1
        )


class DraftReviewer:
    def __init__(self, confirmation: str) -> None:
        self.confirmation = confirmation
        self.purposes: list[str] = []

    def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
        self.purposes.append(request.purpose)
        payload = json.loads(request.user_prompt)
        if request.purpose == "review_business_document_source":
            window = payload["windows"][0]
            body = {
                "items": [
                    {
                        "window_id": window["window_id"],
                        "answer": {
                            "disposition": "claims",
                            "claims": [
                                {
                                    "text": window["review"]["target"]["text"],
                                    "kind": "rule",
                                    "evidence": [window["review"]["target"]["span"]],
                                    "semantic_status": (
                                        "provisional"
                                        if self.confirmation == "ambiguous_source"
                                        else "supported"
                                    ),
                                    "relevance": "permission",
                                    "encoding_status": "structured",
                                    "policy_draft": None
                                    if self.confirmation
                                    in {"fallback", "unrepresented", "unencoded"}
                                    else {
                                        "scope": {"resource_id": "document", "action": "approve"},
                                        "effect": (
                                            "deny"
                                            if self.confirmation
                                            in {"repair_owner", "unanswered_owner"}
                                            else "allow"
                                        ),
                                        "predicates": [
                                            {
                                                "kind": "roles_required",
                                                "roles": ["reviewer"],
                                                "mode": "any",
                                            }
                                        ],
                                    },
                                }
                            ],
                        },
                    }
                ]
            }
        elif (
            request.purpose == "encode_document_policies"
            and self.confirmation == "unanswered_owner"
        ):
            body = {"items": []}
        elif request.purpose == "encode_document_policies":
            [claim] = payload["claims"]
            body = {
                "items": [
                    {
                        "claim_id": claim["claim_id"],
                        "resource_id": "document",
                        "action": "approve",
                        "effect": "deny" if self.confirmation == "repair_owner" else "allow",
                        "roles": [] if self.confirmation == "unencoded" else ["reviewer"],
                        "facts": (
                            [{"kind": "fact_equals", "fact": "actor_is_creator", "expected": True}]
                            if self.confirmation == "repair_owner"
                            else []
                        ),
                        "unrepresented": (
                            ["missing field"] if self.confirmation == "unrepresented" else []
                        ),
                    }
                ]
            }
        elif request.purpose == "reconcile_candidates":
            body = {
                "assessments": [
                    {
                        "candidate_id": item["candidate_id"],
                        "status": "supported",
                        "reason": "The cited document identifies this resource.",
                        "evidence": [payload["sources"][0]["span"]],
                    }
                    for item in payload["candidates"]
                ]
            }
        elif not payload.get("policy_claims"):
            assert request.purpose == "review_global_inventory"
            body = {"issues": []}
        else:
            assert request.purpose == "review_global_inventory"
            [claim] = payload["policy_claims"]
            revision = claim["revision"] + int(self.confirmation == "stale")
            evidence = claim["evidence"]
            if self.confirmation == "partial_evidence":
                evidence = [{**evidence[0], "end": evidence[0]["end"] - 1}]
            body = {
                "policy_confirmations": (
                    []
                    if self.confirmation == "omitted"
                    else [
                        {
                            "claim_id": claim["claim_id"],
                            "revision": revision,
                            "evidence": evidence,
                        }
                    ]
                )
            }
        return LlmResponse(
            parsed=request.response_schema.model_validate(body),
            raw_text="",
            model="gemini-fake",
            model_version="v1",
            duration_ms=1,
        )


def _frozen_inputs(
    *,
    with_candidate: bool,
    with_entity: bool = False,
    text: str = "Reviewers may approve the document.",
) -> StageContext:
    store = InMemoryRunStore()
    blocks = DocumentBlocks(
        run_id=RUN_ID,
        document_hash="h",
        document_bytes=len(text),
        unicode_policy_version="1",
        blocks=[
            Block(
                id="b",
                type="paragraph",
                text=text,
                section_no="1",
                block_no="1",
                line_start=1,
                line_end=1,
                source_start_byte=0,
                source_end_byte=len(text),
            )
        ],
    )
    model = {
        "schema_version": "1.0",
        "run_id": RUN_ID,
        "document_hash": "h",
        "cards": [{"local_id": "candidate-marker"}] if with_candidate else [],
    }
    if with_entity:
        model["entities"] = [
            {"local_id": "document", "name": "Document", "source_blocks": ["b"]},
        ]
    store.write_json(RUN_ID, "blocks.json", blocks.model_dump(mode="json"))
    store.write_json(RUN_ID, "model.json", model)
    intake = build_intake(
        RUN_ID, store.read_text(RUN_ID, "blocks.json"), store.read_text(RUN_ID, "model.json")
    )
    store.write_json(RUN_ID, "analysis_intake.json", intake.model_dump(mode="json"))
    return StageContext(run_id=RUN_ID, store=store)


def test_source_first_pass_persists_unreviewed_candidate_inventory() -> None:
    ctx = _frozen_inputs(with_candidate=True, with_entity=True)
    provider = ContextReviewer()
    result = run_source_review_pass(
        ctx, SourceReviewer(provider, FakeClock()), redact=lambda value: value
    )
    artifact = json.loads(ctx.store.read_text(RUN_ID, "source_review.json"))
    assert provider.payload["symbols"] == {
        "entities": [{"id": "document", "name": "Document", "aliases": []}]
    }
    assert result.coverage_complete
    assert artifact["windows"][0]["model"] == "gemini-fake"
    assert artifact["prompt_hash"].startswith("sha256:")
    assert artifact["candidate_dispositions"][0]["status"] == "pending"


@pytest.mark.parametrize("disposition", ["context_only", "uncertain"])
def test_empty_answer_does_not_hide_semantic_uncertainty(
    disposition: Literal["context_only", "uncertain"],
) -> None:
    ctx = _frozen_inputs(with_candidate=False)
    reviewer = ContextReviewer(disposition)
    semantic = SemanticJudgeStage(reviewer, reviewer, FakeClock(), lambda value: value)
    semantic.run(None, ctx)
    MatrixStage(lambda value: value).run(None, ctx)

    review = json.loads(ctx.store.read_text(RUN_ID, "semantic_review.json"))
    assert review["coverage_complete"] is True
    assert review["semantic_complete"] is (disposition == "context_only")
    manifest = json.loads(ctx.store.read_text(RUN_ID, "analysis_manifest.json"))
    assert manifest["complete"] is (disposition == "context_only")
    if disposition == "uncertain":
        assert review["unresolved"] == ["source_window:b:0:uncertain"]


def test_localized_semantic_gap_preserves_unrelated_matrix_family() -> None:
    ctx = _frozen_inputs(with_candidate=False)
    provider = DraftReviewer("explicit")
    SemanticJudgeStage(provider, provider, FakeClock(), lambda value: value).run(None, ctx)
    model = json.loads(ctx.store.read_text(RUN_ID, "semantic_model.json"))
    review = json.loads(ctx.store.read_text(RUN_ID, "semantic_review.json"))
    [confirmed] = model["snapshot"]["claims"]
    missing = {
        **confirmed,
        "claim_id": "unresolved-update",
        "semantic_status": "provisional",
        "encoding_status": "unresolved",
        "policy": None,
        "affected_scope": {**confirmed["policy"]["scope"], "action": "update"},
    }
    model["snapshot"]["claims"].append(missing)
    review["semantic_complete"] = False
    review["unresolved"] = ["claim:unresolved-update:provisional:unresolved"]
    ctx.store.write_json(RUN_ID, "semantic_model.json", model)
    ctx.store.write_json(RUN_ID, "semantic_review.json", review)

    MatrixStage(lambda value: value).run(None, ctx)

    matrix = json.loads(ctx.store.read_text(RUN_ID, "matrix.json"))
    manifest = json.loads(ctx.store.read_text(RUN_ID, "analysis_manifest.json"))
    by_action = {family["action"]: family for family in matrix["family_readiness"]}
    assert not by_action[confirmed["policy"]["scope"]["action"]]["reasons"]
    assert by_action["update"]["reasons"]
    assert not manifest["complete"]


def test_unscoped_semantic_gap_keeps_matrix_global_incomplete() -> None:
    ctx = _frozen_inputs(with_candidate=False)
    provider = DraftReviewer("explicit")
    SemanticJudgeStage(provider, provider, FakeClock(), lambda value: value).run(None, ctx)
    model = json.loads(ctx.store.read_text(RUN_ID, "semantic_model.json"))
    review = json.loads(ctx.store.read_text(RUN_ID, "semantic_review.json"))
    [confirmed] = model["snapshot"]["claims"]
    model["snapshot"]["claims"].append(
        {
            **confirmed,
            "claim_id": "unscoped-gap",
            "semantic_status": "provisional",
            "encoding_status": "unresolved",
            "relevance": "unknown",
            "policy": None,
            "affected_scope": None,
        }
    )
    review["semantic_complete"] = False
    review["unresolved"] = ["claim:unscoped-gap:provisional:unresolved"]
    ctx.store.write_json(RUN_ID, "semantic_model.json", model)
    ctx.store.write_json(RUN_ID, "semantic_review.json", review)

    MatrixStage(lambda value: value).run(None, ctx)

    matrix = json.loads(ctx.store.read_text(RUN_ID, "matrix.json"))
    manifest = json.loads(ctx.store.read_text(RUN_ID, "analysis_manifest.json"))
    assert matrix["claims"]
    assert all(family["reasons"] for family in matrix["family_readiness"])
    assert not manifest["complete"]


def test_partial_package_delivers_rules_with_resolvable_evidence() -> None:
    ctx = _frozen_inputs(with_candidate=False)
    provider = DraftReviewer("omitted")
    SemanticJudgeStage(provider, provider, FakeClock(), lambda value: value).run(None, ctx)
    model = json.loads(ctx.store.read_text(RUN_ID, "semantic_model.json"))
    review = json.loads(ctx.store.read_text(RUN_ID, "semantic_review.json"))
    [original] = model["snapshot"]["claims"]
    model["snapshot"]["claims"].append(
        {
            **original,
            "claim_id": "unresolvable",
            "policy": None,
            "evidence": [{**original["evidence"][0], "evidence_hash": "wrong"}],
        }
    )
    review["unresolved"].append("source_window:b:0:uncertain")
    ctx.store.write_json(RUN_ID, "semantic_model.json", model)
    ctx.store.write_json(RUN_ID, "semantic_review.json", review)

    MatrixStage(lambda value: value).run(None, ctx)
    package = load_package(ctx)
    matrix = package.artifacts["matrix.json"]
    assert not package.manifest.complete
    assert [claim["claim_id"] for claim in matrix["claims"]] == [original["claim_id"]]
    [candidate] = matrix["rule_candidates"]
    assert candidate["claim_id"] == original["claim_id"]
    assert candidate["semantic_status"] == "provisional"
    assert candidate["projection_status"] == "compiled"
    assert candidate["evidence"] == original["evidence"]
    assert candidate["policy"]["scope"]["action"] == "approve"


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("مشترک وضعیت عمومی پروندهٔ خودش را می‌بیند.", "public_status_scope_unrepresented"),
        (
            "مالک همان ساختمان می‌تواند گزارش را مشاهده کند.",
            "ownership_or_branch_scope_unrepresented",
        ),
        (
            "فهرست سفارش‌ها فقط سفارش‌های واحدهای همان مالک را نشان می‌دهد.",
            "ownership_or_branch_scope_unrepresented",
        ),
        (
            "فقط مالک ساختمان درخواست را تأیید می‌کند.",
            "ownership_or_branch_scope_unrepresented",
        ),
    ],
)
def test_review_candidate_preserves_a_rule_without_an_overbroad_grant(
    text: str,
    reason: str,
) -> None:
    ctx = _frozen_inputs(with_candidate=False, text=text)
    provider = DraftReviewer("explicit")
    SemanticJudgeStage(provider, provider, FakeClock(), lambda value: value).run(None, ctx)
    model = json.loads(ctx.store.read_text(RUN_ID, "semantic_model.json"))
    [original] = model["snapshot"]["claims"]
    original["policy"]["scope"]["action"] = "read"
    if reason == "public_status_scope_unrepresented":
        original["policy"]["predicates"].append(
            {"kind": "fact_equals", "fact": "actor_is_owner", "expected": True}
        )
    ctx.store.write_json(RUN_ID, "semantic_model.json", model)

    MatrixStage(lambda value: value).run(None, ctx)
    matrix = load_package(ctx).artifacts["matrix.json"]
    assert not matrix["claims"]
    [candidate] = matrix["rule_candidates"]
    assert candidate["policy"] is None
    assert candidate["evidence"] == original["evidence"]
    assert candidate["review_reason"] == reason


def test_public_listing_candidate_matches_the_scoped_matrix_rule() -> None:
    text = "گزارش با وضعیت `archived` در فهرست عمومی نمایش داده نمی‌شود."
    ctx = _frozen_inputs(with_candidate=False, text=text)
    provider = DraftReviewer("explicit")
    SemanticJudgeStage(provider, provider, FakeClock(), lambda value: value).run(None, ctx)
    model = json.loads(ctx.store.read_text(RUN_ID, "semantic_model.json"))
    [original] = model["snapshot"]["claims"]
    original["policy"]["scope"]["action"] = "read"
    original["policy"]["effect"] = "deny"
    original["policy"]["closed_roles"] = None
    original["policy"]["predicates"] = [
        {"kind": "fact_equals", "fact": "state", "expected": "archived"}
    ]
    ctx.store.write_json(RUN_ID, "semantic_model.json", model)

    MatrixStage(lambda value: value).run(None, ctx)
    matrix = load_package(ctx).artifacts["matrix.json"]

    [claim] = matrix["claims"]
    [candidate] = matrix["rule_candidates"]
    assert claim["scope"]["action"] == "list"
    assert candidate["policy"] == claim
    assert candidate["evidence"] == original["evidence"]


def test_ownership_condition_is_reencoded_before_global_confirmation() -> None:
    ctx = _frozen_inputs(with_candidate=False, text="بازبین سند خودش را تأیید نمی‌کند.")
    provider = DraftReviewer("repair_owner")
    SemanticJudgeStage(provider, provider, FakeClock(), lambda value: value).run(None, ctx)
    MatrixStage(lambda value: value).run(None, ctx)
    matrix = json.loads(ctx.store.read_text(RUN_ID, "matrix.json"))

    [claim] = matrix["claims"]
    assert claim["effect"] == "deny"
    assert any(p.get("fact") == "actor_is_creator" and p["expected"] for p in claim["predicates"])


@pytest.mark.parametrize("reason", ["unrepresented", "unencoded"])
def test_unencoded_condition_retains_its_canonical_family(reason: str) -> None:
    ctx = _frozen_inputs(with_candidate=False, with_entity=True)
    provider = DraftReviewer(reason)
    SemanticJudgeStage(provider, provider, FakeClock(), lambda value: value).run(None, ctx)
    MatrixStage(lambda value: value).run(None, ctx)

    matrix = json.loads(ctx.store.read_text(RUN_ID, "matrix.json"))
    assert not matrix["claims"]
    [gap] = matrix["uncertainties"]
    assert gap["scope"] == {"resource_id": "document", "action": "approve", "field_id": None}


def test_missing_replacement_does_not_erase_a_known_operation() -> None:
    ctx = _frozen_inputs(
        with_candidate=False, with_entity=True, text="بازبین سند خودش را تأیید نمی‌کند."
    )
    provider = DraftReviewer("unanswered_owner")
    SemanticJudgeStage(provider, provider, FakeClock(), lambda value: value).run(None, ctx)
    MatrixStage(lambda value: value).run(None, ctx)

    matrix = json.loads(ctx.store.read_text(RUN_ID, "matrix.json"))
    assert not matrix["claims"]
    [gap] = matrix["uncertainties"]
    assert gap["scope"] == {"resource_id": "document", "action": "approve", "field_id": None}


@pytest.mark.parametrize(
    "confirmation",
    [
        "explicit",
        "omitted",
        "stale",
        "partial_evidence",
        "ambiguous_source",
        "fallback",
        "unrepresented",
    ],
)
def test_source_only_policy_needs_an_explicit_matching_global_confirmation(
    confirmation: str,
) -> None:
    ctx = _frozen_inputs(with_candidate=False)
    provider = DraftReviewer(confirmation)
    stage = SemanticJudgeStage(provider, provider, FakeClock(), lambda value: value)
    stage.run(None, ctx)
    MatrixStage(lambda value: value).run(None, ctx)

    expected_calls = ["review_business_document_source"]
    if confirmation in {"fallback", "unrepresented"}:
        expected_calls.append("encode_document_policies")
    if confirmation not in {"ambiguous_source", "unrepresented"}:
        expected_calls.append("review_global_inventory")
    assert provider.purposes == expected_calls
    matrix = json.loads(ctx.store.read_text(RUN_ID, "matrix.json"))
    compiled = confirmation != "unrepresented"
    assert len(matrix["claims"]) == int(compiled)
    if not compiled:
        assert all(row["reasons"] for row in matrix["family_readiness"])
    if compiled:
        assert matrix["claims"][0]["predicates"][0]["roles"] == ["reviewer"]
    if confirmation in {"explicit", "fallback"}:
        report = json.loads(ctx.store.read_text(RUN_ID, "semantic_review.json"))
        [audit] = report["global_reviews"]
        [verified] = audit["policy_confirmations"]
        assert verified["claim_id"] == matrix["claims"][0]["claim_id"]
