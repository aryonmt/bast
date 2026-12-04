"""Policy drafting passes canonical symbols/operations and safely builds closed_roles."""

import json

import pytest
from pydantic import BaseModel

from bast_agent.domain.blocks import Block, TableCell, TableContext
from bast_agent.domain.document_review import EvidenceSpan
from bast_agent.domain.semantic_model import SemanticClaim, SemanticSnapshot, SourceReviewAudit
from bast_agent.domain.symbol_inventory import OperationOccurrence, SymbolOccurrence
from bast_agent.kernel.hashing import sha256_hex
from bast_agent.modules.doc_analysis.policy_drafting import encode_policy_drafts
from bast_agent.ports.llm_provider import LlmRequest, LlmResponse

pytestmark = pytest.mark.unit


def test_encode_policy_drafts_includes_symbols_and_guards_closed_roles() -> None:
    text = "فقط مالک می‌تواند آگهی را ثبت کند."
    block = Block(
        id="B-01-01",
        type="paragraph",
        text=text,
        section_no="1",
        block_no="1",
        line_start=1,
        line_end=1,
        source_start_byte=0,
        source_end_byte=10,
    )
    span = EvidenceSpan(
        block_id="B-01-01",
        start=0,
        end=len(text),
        evidence_hash=f"sha256:{sha256_hex(text)}",
    )
    claim = SemanticClaim(
        claim_id="C-1",
        revision=1,
        text=text,
        evidence=(span,),
        semantic_status="provisional",
        relevance="permission",
        encoding_status="unresolved",
    )
    source = SourceReviewAudit(
        run_id="r1",
        document_hash="doc1",
        intake_digest="d1",
        prompt_hash="p1",
        coverage_complete=True,
        windows=(),
        candidate_dispositions=(),
        source_snapshot=SemanticSnapshot(snapshot_id="S-1", claims=(claim,)),
        encodable_policy_ids=("C-1",),
    )
    symbols = (
        SymbolOccurrence(
            candidate_id="cand_r1",
            kind="business_roles",
            local_id="s01_p01_role_01",
            name="مالک",
            aliases=(),
            source_blocks=("B-01-01",),
            occurrences=("B-01-01",),
        ),
        SymbolOccurrence(
            candidate_id="cand_r2",
            kind="business_roles",
            local_id="s01_p01_role_02",
            name="خریدار",
            aliases=(),
            source_blocks=("B-01-01",),
            occurrences=(),
        ),
        SymbolOccurrence(
            candidate_id="cand_e1",
            kind="entities",
            local_id="s01_p01_entity_01",
            name="آگهی",
            aliases=(),
            source_blocks=("B-01-01",),
            occurrences=("B-01-01",),
        ),
    )
    operations = (
        OperationOccurrence(
            candidate_id="cand_op1",
            kind="action",
            value="register",
            source_blocks=("B-01-01",),
        ),
    )

    class Provider:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            payload = json.loads(request.user_prompt)
            assert "symbols" in payload
            assert payload["symbols"]["business_roles"][0]["id"] == "s01_p01_role_01"
            assert payload["operations"] == ["register"]
            parsed = request.response_schema.model_validate(
                {
                    "items": [
                        {
                            "claim_id": "C-1",
                            "effect": "allow",
                            "resource_id": "s01_p01_entity_01",
                            "action": "register",
                            "field_id": None,
                            "roles": ["s01_p01_role_01"],
                            "role_mode": "any",
                            "role_universe": ["s01_p01_role_01", "s01_p01_role_02"],
                            "facts": [],
                            "limits": [],
                            "unrepresented": [],
                        }
                    ]
                }
            )
            return LlmResponse(
                parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=0
            )

    batches = encode_policy_drafts(
        source,
        (block,),
        Provider(),
        vocabulary=(symbols, operations),
    )
    assert len(batches) == 1
    assert batches[0].outcome == "answered"
    proposal = batches[0].proposals[0]
    assert proposal.scope.resource_id == "s01_p01_entity_01"
    assert proposal.closed_roles is not None
    assert proposal.closed_roles.allowed == ("s01_p01_role_01",)
    assert proposal.closed_roles.universe == ("s01_p01_role_01", "s01_p01_role_02")


def test_encode_policy_drafts_includes_table_headers_and_cells_for_table_rows() -> None:
    text = "پیکربندی و کاربران |  | بله"
    block = Block(
        id="B-12-33",
        type="table_row",
        text=text,
        section_no="12",
        block_no="33",
        line_start=33,
        line_end=33,
        source_start_byte=0,
        source_end_byte=len(text.encode()),
        table_context=TableContext(
            table_id="T-12-1",
            header_texts=["عملیات", "مشتری", "مدیر سیستم"],
            cells=[
                TableCell(column=0, header="عملیات", text="پیکربندی و کاربران"),
                TableCell(column=1, header="مشتری", text=""),
                TableCell(column=2, header="مدیر سیستم", text="بله"),
            ],
        ),
    )
    span = EvidenceSpan(
        block_id="B-12-33",
        start=0,
        end=len(text),
        evidence_hash=f"sha256:{sha256_hex(text)}",
    )
    claim = SemanticClaim(
        claim_id="C-tbl-1",
        revision=1,
        text=text,
        kind="reference",
        evidence=(span,),
        semantic_status="provisional",
        relevance="permission",
        encoding_status="unresolved",
    )
    source = SourceReviewAudit(
        run_id="r1",
        document_hash="doc1",
        intake_digest="d1",
        prompt_hash="p1",
        coverage_complete=True,
        windows=(),
        candidate_dispositions=(),
        source_snapshot=SemanticSnapshot(snapshot_id="S-1", claims=(claim,)),
        encodable_policy_ids=("C-tbl-1",),
    )
    seen_payloads: list[dict[str, object]] = []

    class Provider:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            seen_payloads.append(json.loads(request.user_prompt))
            parsed = request.response_schema.model_validate(
                {
                    "items": [
                        {
                            "claim_id": "C-tbl-1",
                            "effect": "allow",
                            "resource_id": "system_config",
                            "action": "manage",
                            "field_id": None,
                            "roles": ["system_admin"],
                            "role_mode": "any",
                            "role_universe": [],
                            "facts": [],
                            "limits": [],
                            "unrepresented": [],
                        }
                    ]
                }
            )
            return LlmResponse(
                parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=0
            )

    batches = encode_policy_drafts(source, (block,), Provider())
    assert len(batches) == 1
    assert batches[0].outcome == "answered"
    claims = seen_payloads[0]["claims"]
    assert isinstance(claims, list)
    row = claims[0]
    assert row["table_headers"] == ["عملیات", "مشتری", "مدیر سیستم"]
    assert row["table_cells"][2] == {"column": 2, "header": "مدیر سیستم", "text": "بله"}


def test_encode_policy_drafts_normalizes_multi_field_and_allow_only_roles() -> None:
    text = "قاعدهٔ BR-LS-07: اطلاعات تماس و شناسهٔ ملی مالک فقط برای خود مالک و بازبین مجاز است."
    block = Block(
        id="B-02-07",
        type="list_item",
        text=text,
        section_no="2",
        block_no="7",
        line_start=7,
        line_end=7,
        source_start_byte=0,
        source_end_byte=len(text.encode()),
    )
    span = EvidenceSpan(
        block_id="B-02-07",
        start=0,
        end=len(text),
        evidence_hash=f"sha256:{sha256_hex(text)}",
    )
    claim = SemanticClaim(
        claim_id="C-alt",
        revision=1,
        text=text,
        evidence=(span,),
        semantic_status="provisional",
        relevance="permission",
        encoding_status="unresolved",
    )
    source = SourceReviewAudit(
        run_id="r1",
        document_hash="doc1",
        intake_digest="d1",
        prompt_hash="p1",
        coverage_complete=True,
        windows=(),
        candidate_dispositions=(),
        source_snapshot=SemanticSnapshot(snapshot_id="S-1", claims=(claim,)),
        encodable_policy_ids=("C-alt",),
    )

    class Provider:
        def generate_structured[T: BaseModel](self, request: LlmRequest[T]) -> LlmResponse[T]:
            parsed = request.response_schema.model_validate(
                {
                    "items": [
                        {
                            "claim_id": "C-alt",
                            "effect": "allow_only",
                            "resource_id": "parcel",
                            "action": "view",
                            "field_id": "f1",
                            "field_ids": ["f1", "f2"],
                            "roles": ["owner", "reviewer"],
                            "role_mode": "any",
                            "role_universe": [],
                            "facts": [],
                            "limits": [],
                            "alternatives": [
                                {
                                    "predicates": [
                                        {
                                            "kind": "roles_required",
                                            "roles": ["owner"],
                                            "mode": "any",
                                        },
                                        {
                                            "kind": "fact_equals",
                                            "fact": "actor_is_owner",
                                            "expected": True,
                                        },
                                    ]
                                },
                                {
                                    "predicates": [
                                        {
                                            "kind": "roles_required",
                                            "roles": ["reviewer"],
                                            "mode": "any",
                                        }
                                    ]
                                },
                            ],
                            "unrepresented": [],
                        }
                    ]
                }
            )
            return LlmResponse(
                parsed=parsed, raw_text="", model="gemini-fake", model_version="v1", duration_ms=0
            )

    batches = encode_policy_drafts(source, (block,), Provider())
    assert len(batches) == 1
    assert batches[0].outcome == "answered"
    proposal = batches[0].proposals[0]
    assert proposal.scope.field_id is None
    assert proposal.field_ids == ("f1", "f2")
    assert len(proposal.predicates) == 1
    assert proposal.predicates[0].kind == "any_of"
