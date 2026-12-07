"""Stage 3 (``s03_structural_check``): pure deterministic structural validation and coverage.

Reads ``blocks.json``, stage 2 ``model.json``, and optional ``rules_override.json``. Validates
base lists, rule cards, and explicit principles in isolation, assigns stable ``rule_key`` and
``rule_version`` identifiers, applies human overrides, reconciles 1-to-1 block coverage, and
writes ``structural_model.json``, ``structural_report.md``, and ``analysis_intake.json``.
Stage 2 files are left as they were. No LLM is called.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from src.domain.blocks import DocumentBlocks
from src.domain.business_model import ExtractionMetadata, UnresolvedItem
from src.domain.run import StageResult
from src.domain.structural_model import (
    OverrideOutcome,
    StructuralError,
    ValidatedBusinessModel,
)
from src.kernel.errors import RunNotFoundError, Stage3DocumentMismatchError
from src.kernel.hashing import sha256_hex
from src.modules.doc_analysis.analysis_intake import build_intake
from src.modules.doc_analysis.s3_coverage_check import reconcile_coverage
from src.modules.doc_analysis.s3_intake_overrides import build_override_directives
from src.modules.doc_analysis.s3_overrides import apply_rules_overrides
from src.modules.doc_analysis.s3_structural_checks import run_structural_checks
from src.modules.doc_analysis.s3_structural_report import render_structural_report_fa
from src.modules.doc_analysis.s3_structural_warnings import cross_card_warnings
from src.modules.doc_analysis.s3_validation_summary import build_validation_summary

if TYPE_CHECKING:
    from collections.abc import Callable

    from src.domain.request import RunRequest
    from src.modules.stage import StageContext


def _parse_existing_unresolved(raw_items: object) -> list[UnresolvedItem]:
    if not isinstance(raw_items, list):
        return []
    parsed: list[UnresolvedItem] = []
    for item in raw_items:
        if isinstance(item, dict):
            try:
                parsed.append(UnresolvedItem.model_validate(item))
            except Exception:  # noqa: BLE001, S112 - ignore malformed legacy items safely
                continue
    return parsed


def _parse_extraction_metadata(raw_meta: object) -> ExtractionMetadata:
    if isinstance(raw_meta, dict):
        try:
            return ExtractionMetadata.model_validate(raw_meta)
        except ValidationError:
            return ExtractionMetadata(model="unknown", model_version="unknown", prompt_hash="")
    return ExtractionMetadata(model="unknown", model_version="unknown", prompt_hash="")


def _verify_document_match(doc_blocks: DocumentBlocks, raw_model: dict[str, Any]) -> None:
    model_run_id = raw_model.get("run_id")
    model_hash = raw_model.get("document_hash")
    if model_run_id != doc_blocks.run_id or model_hash != doc_blocks.document_hash:
        msg = (
            f"blocks.json (run_id={doc_blocks.run_id}, hash={doc_blocks.document_hash}) "
            f"does not match model.json (run_id={model_run_id}, hash={model_hash})"
        )
        raise Stage3DocumentMismatchError(msg)


def _load_optional_override(
    ctx: StageContext,
) -> tuple[object | None, StructuralError | None, str | None]:
    try:
        raw_bytes = ctx.store.read_bytes(ctx.run_id, "rules_override.json")
    except RunNotFoundError:
        return None, None, None
    digest = f"sha256:{sha256_hex(raw_bytes)}"
    try:
        payload = json.loads(raw_bytes)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return (
            None,
            StructuralError(
                code="INVALID_OVERRIDE_JSON",
                message=f"rules_override.json is not valid UTF-8 JSON: {type(exc).__name__}",
                field="rules_override",
            ),
            digest,
        )
    if payload is None:
        return (
            None,
            StructuralError(
                code="INVALID_OVERRIDE_PAYLOAD",
                message="rules_override.json must contain a list or override object, not null",
                field="rules_override",
            ),
            digest,
        )
    return payload, None, digest


def validate_business_model(
    doc_blocks: DocumentBlocks,
    raw_model: dict[str, Any],
    raw_override: object | None = None,
    override_parse_error: StructuralError | None = None,
    *,
    applied_slots: dict[int, int] | None = None,
) -> ValidatedBusinessModel:
    """Run stage 3 structural validation, overrides, and coverage on in-memory inputs.

    Args:
        doc_blocks: Stage 1 ``blocks.json`` model.
        raw_model: Raw JSON dict loaded from stage 2 ``model.json``.
        raw_override: Optional parsed JSON payload from ``rules_override.json``.
        override_parse_error: Optional parse error if ``rules_override.json`` was invalid JSON.
        applied_slots: Optional output mapping from applied action indices to card slots.

    Returns:
        Validated business model ready to serialize as ``structural_model.json``.

    Raises:
        Stage3DocumentMismatchError: If ``run_id`` or ``document_hash`` differ between
            ``blocks.json`` and ``model.json``.
    """
    _verify_document_match(doc_blocks, raw_model)
    allowed_blocks = {b.id for b in doc_blocks.blocks}
    checked = run_structural_checks(raw_model, allowed_blocks)

    override_results: list[OverrideOutcome] = []
    if override_parse_error is not None:
        override_results.append(
            OverrideOutcome(
                index=0,
                action="parse",
                applied=False,
                errors=[override_parse_error],
            )
        )
    elif raw_override is not None:
        override_results = apply_rules_overrides(
            raw_override,
            checked.cards,
            checked.ref_index,
            checked.name_lookup,
            applied_slots=applied_slots,
        )

    split_warnings = cross_card_warnings(checked.cards)
    coverage = reconcile_coverage(
        blocks=list(doc_blocks.blocks),
        raw_coverage=(
            list(raw_cov) if isinstance(raw_cov := raw_model.get("block_coverage"), list) else []
        ),
        cards=checked.cards,
        principles=checked.explicit_principles,
        existing_unresolved=_parse_existing_unresolved(raw_model.get("unresolved_items")),
    )
    all_warnings = [*split_warnings, *coverage.warnings]
    summary = build_validation_summary(
        checked.entities,
        checked.business_roles,
        checked.business_fields,
        checked.cards,
        checked.explicit_principles,
        all_warnings,
    )
    return ValidatedBusinessModel(
        run_id=doc_blocks.run_id,
        document_hash=doc_blocks.document_hash,
        entities=checked.entities,
        business_roles=checked.business_roles,
        business_fields=checked.business_fields,
        cards=checked.cards,
        explicit_principles=checked.explicit_principles,
        block_coverage=coverage.block_coverage,
        unresolved_items=coverage.unresolved_items,
        extraction_metadata=_parse_extraction_metadata(raw_model.get("extraction_metadata")),
        structural_validation=summary,
        coverage_summary=coverage.summary,
        override_results=override_results,
    )


class StructuralCheckStage:
    """Stage 3 implementation: deterministic structural validation, overrides, and coverage."""

    name: str = "s03_structural_check"

    def __init__(self, redact: Callable[[object], object]) -> None:
        """Store the secret redactor applied before writing artifacts.

        Args:
            redact: Callable that redacts secrets from strings and nested containers.
        """
        self._redact = redact

    def run(self, request: RunRequest, ctx: StageContext) -> StageResult:
        """Validate stage 2 ``model.json`` against ``blocks.json`` and optional overrides.

        Args:
            request: Run request (unused directly; artifacts are read from ``ctx.store``).
            ctx: Run-scoped storage context.

        Returns:
            ``StageResult`` referencing ``structural_model.json``, ``structural_report.md``,
            and ``analysis_intake.json``.

        Raises:
            Stage3DocumentMismatchError: If ``blocks.json`` and ``model.json`` do not match.
        """
        del request
        blocks_text = ctx.store.read_bytes(ctx.run_id, "blocks.json").decode("utf-8")
        model_text = ctx.store.read_bytes(ctx.run_id, "model.json").decode("utf-8")
        ctx.log(
            self.name,
            "در حال ساخت سبد نامزدها و اعتبارسنجی ساختاری کارتها...",
            level="running",
        )
        intake = build_intake(ctx.run_id, blocks_text, model_text)
        ctx.log(
            self.name,
            f"سبد تحلیل آماده شد ({len(intake.candidates)} نامزد)؛ بررسی ارجاعات و ساختار مدل...",
            level="info",
        )
        doc_blocks = DocumentBlocks.model_validate_json(blocks_text)
        raw_model = json.loads(model_text)
        if not isinstance(raw_model, dict):
            msg = "model.json root must be a JSON object"
            raise Stage3DocumentMismatchError(msg)

        # The legacy structural validators expect objects; the immutable ledger above
        # retains non-object occurrences and their original positions for semantic review.
        legacy_model = _legacy_object_lists(raw_model)

        raw_override, parse_err, override_digest = _load_optional_override(ctx)
        slots: dict[int, int] = {}
        validated = validate_business_model(
            doc_blocks,
            legacy_model,
            raw_override=raw_override,
            override_parse_error=parse_err,
            applied_slots=slots,
        )
        card_positions = _card_dict_positions(raw_model)
        collection = ""
        if isinstance(raw_override, dict):
            if isinstance(raw_override.get("overrides"), list):
                collection = "/overrides"
            elif isinstance(raw_override.get("actions"), list):
                collection = "/actions"
        intake = intake.model_copy(
            update={
                "override_digest": override_digest,
                "override_outcomes": tuple(validated.override_results),
                "override_directives": build_override_directives(
                    intake, validated.override_results, slots, card_positions, collection=collection
                ),
            }
        )
        report_md = str(self._redact(render_structural_report_fa(validated)))
        model_ref = ctx.write_json(
            "structural_model.json", self._redact(validated.model_dump(mode="json"))
        )
        report_ref = ctx.write_text("structural_report.md", report_md)
        intake_ref = ctx.write_json(
            "analysis_intake.json", self._redact(intake.model_dump(mode="json"))
        )

        sv = validated.structural_validation
        cs = validated.coverage_summary
        return StageResult(
            stage=self.name,
            artifacts=(model_ref, report_ref, intake_ref),
            summary={
                "valid_cards": sv.valid_cards,
                "valid_text_only_cards": sv.valid_text_only_cards,
                "rejected_cards": sv.rejected_cards,
                "disabled_cards": sv.disabled_cards,
                "valid_principles": sv.valid_principles,
                "rejected_principles": sv.rejected_principles,
                "unresolved_blocks": cs.unresolved,
                "non_security_pending": cs.non_security_pending,
                "overrides_applied": sum(1 for o in validated.override_results if o.applied),
                "overrides_rejected": sum(1 for o in validated.override_results if not o.applied),
                "warnings": len(sv.warnings),
            },
        )


def _legacy_object_lists(raw_model: dict[str, Any]) -> dict[str, Any]:
    legacy_model = dict(raw_model)
    for kind in (
        "entities",
        "business_roles",
        "business_fields",
        "cards",
        "explicit_principles",
    ):
        raw_list = raw_model.get(kind)
        legacy_model[kind] = (
            [item for item in raw_list if isinstance(item, dict)]
            if isinstance(raw_list, list)
            else []
        )
    return legacy_model


def _card_dict_positions(raw_model: dict[str, Any]) -> tuple[int, ...]:
    raw_cards = raw_model.get("cards")
    if not isinstance(raw_cards, list):
        return ()
    return tuple(index for index, item in enumerate(raw_cards) if isinstance(item, dict))
