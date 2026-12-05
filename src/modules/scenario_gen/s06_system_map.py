"""Stage 6 (``s06_system_map``): map stage-5 business inventory onto OpenAPI and accounts."""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Any

from src.domain.run import StageResult
from src.domain.system_map import (
    AccountRef,
    ApiCatalog,
    SystemMapDraft,
    SystemMapHints,
)
from src.kernel.errors import OpenApiMissingError
from src.modules.doc_analysis.analysis_package import AnalysisPackage, load_package
from src.modules.doc_analysis.call_progress import CallProgress
from src.modules.scenario_gen.openapi_catalog import build_api_catalog
from src.modules.scenario_gen.system_map_prompts import (
    SYSTEM_PROMPT,
    build_system_map_repair_prompt,
    build_system_map_user_prompt,
)
from src.modules.scenario_gen.system_map_validator import (
    BusinessInventory,
    MapIdentity,
    validate_system_map,
)
from src.ports.llm_provider import (
    LlmError,
    LlmOutputInvalidError,
    LlmProvider,
    LlmRequest,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from src.modules.stage import StageContext

STAGE_NAME = "s06_system_map"
CATALOG_ARTIFACT = "api_catalog.json"
SYSTEM_MAP_ARTIFACT = "system_map.json"
NO_TARGET = "no_target"
NO_OPENAPI = "no_openapi"
_MAX_INVALID_RETRIES = 1
_MAX_OPS_PER_MAP_BATCH = 35


class SystemMapStage:
    """Connect the verified stage-5 business model to the target OpenAPI specification."""

    name = STAGE_NAME

    def __init__(
        self,
        *,
        llm: LlmProvider,
        redact: Callable[[object], object],
        openapi: Mapping[str, Any] | None,
        accounts: Sequence[AccountRef] = (),
        hints: SystemMapHints | None = None,
        require_openapi: bool = False,
    ) -> None:
        """Store stage-6 collaborators and target metadata."""
        self._llm = llm
        self._redact = redact
        self._openapi = openapi
        self._accounts = tuple(accounts)
        self._hints = hints
        self._require_openapi = require_openapi

    def run(self, _request: object, ctx: StageContext) -> StageResult:
        """Parse OpenAPI, map business symbols via LLM, validate deterministically and save."""
        package = load_package(ctx)
        if not self._openapi:
            if self._require_openapi:
                msg = "OpenAPI document is required when a target system is configured"
                raise OpenApiMissingError(msg)
            reason = NO_TARGET if self._openapi is None else NO_OPENAPI
            ref = ctx.write_json(SYSTEM_MAP_ARTIFACT, {"skipped": reason})
            return StageResult(
                stage=STAGE_NAME,
                artifacts=(ref,),
                summary={"skipped": reason},
            )

        catalog = build_api_catalog(self._openapi)
        catalog_ref = ctx.write_json(
            CATALOG_ARTIFACT, self._redact(catalog.model_dump(mode="json"))
        )

        inventory, prompt_inventory = _extract_business_inventory(package)
        identity = MapIdentity(
            run_id=package.manifest.run_id,
            document_hash=package.manifest.document_hash,
            snapshot_id=package.manifest.snapshot_id,
        )
        progress = CallProgress(
            ctx.store, ctx.run_id, lambda text: str(self._redact(text)), preserve_existing=True
        )
        user_prompt = build_system_map_user_prompt(
            business_inventory=prompt_inventory,
            catalog=catalog,
            accounts=self._accounts,
            hints=self._hints,
        )
        draft = self._map_in_batches(
            prompt_inventory=prompt_inventory,
            catalog=catalog,
            progress=progress,
        )
        system_map = validate_system_map(
            identity=identity,
            inventory=inventory,
            catalog=catalog,
            draft=draft,
            accounts=self._accounts,
            hints=self._hints,
        )
        if system_map.rejected_mappings:
            repair_prompt = build_system_map_repair_prompt(
                previous_prompt=user_prompt,
                rejected_mappings=[m.model_dump(mode="json") for m in system_map.rejected_mappings],
                valid_operation_ids=[op.operation_id for op in catalog.operations],
            )
            repaired = validate_system_map(
                identity=identity,
                inventory=inventory,
                catalog=catalog,
                draft=self._request_draft(repair_prompt, progress, tag="repair"),
                accounts=self._accounts,
                hints=self._hints,
            )
            if len(repaired.rejected_mappings) <= len(system_map.rejected_mappings):
                system_map = repaired
        map_ref = ctx.write_json(
            SYSTEM_MAP_ARTIFACT, self._redact(system_map.model_dump(mode="json"))
        )
        return StageResult(
            stage=STAGE_NAME,
            artifacts=(catalog_ref, map_ref),
            summary={
                "catalog_operations": system_map.catalog_operation_count,
                "operations_mapped": system_map.summary.operations_mapped,
                "operations_unmapped": system_map.summary.operations_unmapped,
                "roles_mapped": system_map.summary.roles_mapped,
                "rejected_mappings": system_map.summary.rejected_mappings,
            },
        )

    def _map_in_batches(
        self,
        *,
        prompt_inventory: dict[str, Any],
        catalog: ApiCatalog,
        progress: CallProgress,
    ) -> SystemMapDraft:
        ops = prompt_inventory.get("matrix_operations", [])
        if len(ops) <= _MAX_OPS_PER_MAP_BATCH:
            prompt = build_system_map_user_prompt(
                business_inventory=prompt_inventory,
                catalog=catalog,
                accounts=self._accounts,
                hints=self._hints,
            )
            return self._request_draft(prompt, progress, tag="map")
        drafts: list[SystemMapDraft] = []
        for idx in range(0, len(ops), _MAX_OPS_PER_MAP_BATCH):
            batch_num = (idx // _MAX_OPS_PER_MAP_BATCH) + 1
            batch_inv = {
                **prompt_inventory,
                "business_roles": prompt_inventory.get("business_roles", [])
                if batch_num == 1
                else [],
                "business_fields": prompt_inventory.get("business_fields", [])
                if batch_num == 1
                else [],
                "matrix_operations": ops[idx : idx + _MAX_OPS_PER_MAP_BATCH],
            }
            prompt = build_system_map_user_prompt(
                business_inventory=batch_inv,
                catalog=catalog,
                accounts=self._accounts if batch_num == 1 else (),
                hints=self._hints,
            )
            drafts.append(self._request_draft(prompt, progress, tag=f"map_{batch_num}"))
        return _merge_drafts(drafts)

    def _request_draft(
        self, user_prompt: str, progress: CallProgress, *, tag: str = "map"
    ) -> SystemMapDraft:
        last_error: LlmOutputInvalidError | None = None
        for attempt in range(_MAX_INVALID_RETRIES + 1):
            index, call_ref = progress.start_stage_call(
                "s06", "build_system_map", attempt=attempt + 1, label=tag
            )
            try:
                resp = self._llm.generate_structured(
                    LlmRequest(
                        system_prompt=SYSTEM_PROMPT,
                        user_prompt=user_prompt,
                        response_schema=SystemMapDraft,
                        temperature=0.0,
                        purpose="build_system_map",
                        call_ref=call_ref,
                        on_key_error=partial(progress.key_error, index),
                    )
                )
            except LlmOutputInvalidError as exc:
                progress.finish(index, "invalid", str(exc), raw_output=exc.raw_text)
                last_error = exc
            except LlmError as exc:
                progress.finish(index, "unavailable", str(exc))
                raise
            else:
                progress.finish(index, "ok")
                return resp.parsed
        if last_error is not None:
            raise last_error
        return SystemMapDraft()


def _extract_business_inventory(
    package: AnalysisPackage,
) -> tuple[BusinessInventory, dict[str, Any]]:
    model = package.artifacts["model.json"]
    matrix = package.artifacts["matrix.json"]

    entities, entities_prompt = _extract_symbols(model.get("entities"))
    roles, roles_prompt = _extract_symbols(model.get("business_roles"))
    fields, fields_prompt = _extract_fields(model.get("business_fields"))
    operations = _extract_matrix_operations(matrix)

    entity_map = dict(entities)
    for res_id, _ in operations:
        if res_id not in entity_map:
            entity_map[res_id] = res_id
            entities_prompt.append({"id": res_id, "name": res_id})

    inventory = BusinessInventory(
        entities=tuple(sorted(entity_map.items())),
        roles=roles,
        fields=fields,
        operations=operations,
    )
    prompt_payload: dict[str, Any] = {
        "entities": sorted(entities_prompt, key=lambda item: str(item["id"])),
        "business_roles": roles_prompt,
        "business_fields": fields_prompt,
        "matrix_operations": [
            {"resource_id": res_id, "action": action} for res_id, action in operations
        ],
    }
    return inventory, prompt_payload


def _extract_symbols(
    raw: object,
) -> tuple[tuple[tuple[str, str], ...], list[dict[str, Any]]]:
    if not isinstance(raw, list):
        return (), []
    pairs: dict[str, str] = {}
    prompt_items: dict[str, dict[str, Any]] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        item_id, name = item.get("local_id"), item.get("name")
        if not (isinstance(item_id, str) and item_id and isinstance(name, str) and name):
            continue
        pairs[item_id] = name
        entry: dict[str, Any] = {"id": item_id, "name": name}
        aliases = item.get("aliases")
        if isinstance(aliases, list) and aliases:
            entry["aliases"] = [str(a) for a in aliases if a]
        desc = item.get("description")
        if isinstance(desc, str) and desc.strip():
            entry["description"] = desc.strip()[:160]
        prompt_items[item_id] = entry
    return tuple(sorted(pairs.items())), [prompt_items[k] for k in sorted(prompt_items)]


def _extract_fields(
    raw: object,
) -> tuple[tuple[tuple[str, str, str], ...], list[dict[str, Any]]]:
    if not isinstance(raw, list):
        return (), []
    fields: dict[tuple[str, str], str] = {}
    prompt_items: dict[tuple[str, str], dict[str, Any]] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        res_id, fid, name = item.get("entity_ref"), item.get("local_id"), item.get("name")
        if not all(isinstance(v, str) and v for v in (res_id, fid, name)):
            continue
        key = (str(res_id), str(fid))
        fields[key] = str(name)
        entry: dict[str, Any] = {"resource_id": key[0], "field_id": key[1], "name": str(name)}
        aliases = item.get("aliases")
        if isinstance(aliases, list) and aliases:
            entry["aliases"] = [str(a) for a in aliases if a]
        prompt_items[key] = entry
    return (
        tuple((res_id, fid, fields[(res_id, fid)]) for res_id, fid in sorted(fields)),
        [prompt_items[k] for k in sorted(prompt_items)],
    )


def _extract_matrix_operations(matrix: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
    ops: set[tuple[str, str]] = set()
    for claim in matrix.get("claims", ()):
        _add_scope_op(ops, claim.get("scope") if isinstance(claim, dict) else None)
    for candidate in matrix.get("rule_candidates", ()):
        if not isinstance(candidate, dict):
            continue
        _add_scope_op(ops, candidate.get("affected_scope"))
        policy = candidate.get("policy")
        if isinstance(policy, dict):
            _add_scope_op(ops, policy.get("scope"))
    for family in matrix.get("family_readiness", ()):
        _add_scope_op(ops, family if isinstance(family, dict) else None)
    return tuple(sorted(ops))


def _add_scope_op(ops: set[tuple[str, str]], scope: object) -> None:
    if not isinstance(scope, dict):
        return
    res_id, action = scope.get("resource_id"), scope.get("action")
    if isinstance(res_id, str) and res_id and isinstance(action, str) and action:
        ops.add((res_id, action))


def _merge_by_key[K, V](items: list[tuple[K, V]], is_populated: Callable[[V], bool]) -> list[V]:
    merged: dict[K, V] = {}
    for key, value in items:
        existing = merged.get(key)
        if existing is None or is_populated(value) or not is_populated(existing):
            merged[key] = value
    return list(merged.values())


def _merge_drafts(drafts: list[SystemMapDraft]) -> SystemMapDraft:
    auth = next((d.auth for d in drafts if d.auth.operation_id), drafts[0].auth)
    ops = _merge_by_key(
        [((m.resource_id, m.action), m) for d in drafts for m in d.operation_mappings],
        lambda m: bool(m.operation_ids),
    )
    lcs = _merge_by_key(
        [(m.resource_id, m) for d in drafts for m in d.entity_lifecycles],
        lambda m: bool(m.create_op or m.read_op or m.list_search_ops or m.observer_role),
    )
    flds = _merge_by_key(
        [((m.resource_id, m.field_id), m) for d in drafts for m in d.field_mappings],
        lambda m: bool(m.api_field),
    )
    roles = _merge_by_key(
        [(m.role_id, m) for d in drafts for m in d.role_mappings],
        lambda m: bool(m.account_usernames),
    )
    return SystemMapDraft(
        auth=auth,
        operation_mappings=ops,
        entity_lifecycles=lcs,
        field_mappings=flds,
        role_mappings=roles,
    )
