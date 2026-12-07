"""Safe, deterministic OpenAPI 3.0/3.1 parser producing a compact ``ApiCatalog``.

Security boundary:
1. Every ``$ref`` in the document is scanned before resolution; any external reference
   (anything not starting with ``#/``) raises ``OpenApiExternalRefError``.
2. Only local JSON Pointer references inside the same document are resolved, with cycle guards.
3. No HTTP client or YAML/external network loader is used here.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any, cast

from src.domain.system_map import (
    ApiCatalog,
    ApiField,
    ApiOperation,
    ApiParam,
    HttpMethod,
    ParamLocation,
)
from src.kernel.errors import OpenApiExternalRefError, OpenApiMissingError
from src.kernel.hashing import sha256_hex

if TYPE_CHECKING:
    from collections.abc import Mapping

_HTTP_METHODS: frozenset[str] = frozenset(
    {"get", "post", "put", "patch", "delete", "head", "options"}
)
_PARAM_LOCATIONS: frozenset[str] = frozenset({"path", "query", "header", "cookie"})
_SUCCESS_STATUSES: tuple[str, ...] = ("200", "201", "202", "203", "204")
_NON_ALNUM = re.compile(r"[^a-zA-Z0-9]+")


def reject_external_refs(node: object, pointer: str = "#") -> None:
    """Walk an OpenAPI structure and reject any ``$ref`` pointing outside the document.

    Args:
        node: Current JSON object, array, or scalar.
        pointer: Current JSON Pointer path for diagnostics.

    Raises:
        OpenApiExternalRefError: If any ``$ref`` does not start with ``#/``.
    """
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and not ref.startswith("#/"):
            msg = f"External OpenAPI $ref rejected at {pointer}: {ref}"
            raise OpenApiExternalRefError(msg)
        for key, value in node.items():
            reject_external_refs(value, f"{pointer}/{key}")
    elif isinstance(node, list):
        for index, item in enumerate(node):
            reject_external_refs(item, f"{pointer}/{index}")


def build_api_catalog(openapi: Mapping[str, Any]) -> ApiCatalog:
    """Validate and summarize an OpenAPI document into a deterministic ``ApiCatalog``.

    Args:
        openapi: Parsed OpenAPI 3.x document dictionary.

    Returns:
        A compact, sorted ``ApiCatalog`` safe to feed into stage 6 mapping and validation.

    Raises:
        OpenApiMissingError: If the OpenAPI document or its ``paths`` map is empty.
        OpenApiExternalRefError: If any external ``$ref`` is detected.
    """
    paths = openapi.get("paths")
    if not isinstance(paths, dict) or not paths:
        msg = "OpenAPI document is missing or defines no paths"
        raise OpenApiMissingError(msg)
    reject_external_refs(openapi)

    canonical = json.dumps(openapi, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    openapi_hash = f"sha256:{sha256_hex(canonical)}"
    raw_info = openapi.get("info")
    info: Mapping[str, Any] = raw_info if isinstance(raw_info, dict) else {}
    global_security = bool(openapi.get("security"))

    operations: list[ApiOperation] = []
    for path in sorted(paths):
        path_item = _resolve_if_ref(paths[path], openapi, frozenset())
        if not isinstance(path_item, dict):
            continue
        shared_params = path_item.get("parameters")
        for method_key in sorted(path_item):
            if method_key.lower() not in _HTTP_METHODS:
                continue
            raw_op = _resolve_if_ref(path_item[method_key], openapi, frozenset())
            if not isinstance(raw_op, dict):
                continue
            operations.append(
                _parse_operation(
                    path=str(path),
                    method_key=method_key,
                    raw_op=raw_op,
                    shared_params=shared_params if isinstance(shared_params, list) else (),
                    root=openapi,
                    global_security=global_security,
                )
            )
    if not operations:
        msg = "OpenAPI document contains no HTTP operations"
        raise OpenApiMissingError(msg)

    return ApiCatalog(
        openapi_version=str(openapi.get("openapi") or openapi.get("swagger") or ""),
        openapi_hash=openapi_hash,
        title=str(info.get("title") or ""),
        operations=_unique_operation_ids(operations),
    )


def _unique_operation_ids(operations: list[ApiOperation]) -> tuple[ApiOperation, ...]:
    """Suffix repeated operation IDs in document order so every ID names one operation."""
    used = {op.operation_id for op in operations}
    seen: set[str] = set()
    result: list[ApiOperation] = []
    for original in operations:
        op = original
        if op.operation_id in seen:
            counter = 2
            while f"{original.operation_id}_{counter}" in used:
                counter += 1
            op = original.model_copy(update={"operation_id": f"{original.operation_id}_{counter}"})
            used.add(op.operation_id)
        seen.add(op.operation_id)
        result.append(op)
    return tuple(result)


def _parse_operation(
    *,
    path: str,
    method_key: str,
    raw_op: Mapping[str, Any],
    shared_params: list[Any] | tuple[Any, ...],
    root: Mapping[str, Any],
    global_security: bool,
) -> ApiOperation:
    method = cast("HttpMethod", method_key.upper())
    op_id = str(raw_op.get("operationId") or _fallback_operation_id(method, path))
    raw_params = [*shared_params, *(raw_op.get("parameters") or ())]
    params = _extract_params(raw_params, root)
    path_params = tuple(p for p in params if p.location == "path")
    query_params = tuple(p for p in params if p.location == "query")
    has_auth_header = any(
        p.location == "header" and p.name.lower() in {"authorization", "x-api-key"} for p in params
    )
    op_security = raw_op.get("security")
    requires_auth = (
        bool(op_security) if op_security is not None else global_security
    ) or has_auth_header
    body_fields = _extract_request_body_fields(raw_op.get("requestBody"), root)
    resp_fields, resp_untyped = _extract_response_fields(raw_op.get("responses"), root)
    raw_tags = raw_op.get("tags")
    tags = tuple(str(t) for t in raw_tags) if isinstance(raw_tags, list) else ()
    return ApiOperation(
        operation_id=op_id,
        method=method,
        path=path,
        tags=tags,
        summary=str(raw_op.get("summary") or "").strip(),
        description=str(raw_op.get("description") or "").strip(),
        path_params=path_params,
        query_params=query_params,
        request_body_fields=body_fields,
        response_fields=resp_fields,
        response_schema_untyped=resp_untyped,
        is_destructive=method == "DELETE",
        requires_auth=requires_auth,
    )


def _fallback_operation_id(method: str, path: str) -> str:
    slug = _NON_ALNUM.sub("_", path.strip("/")).strip("_").lower() or "root"
    return f"{method.lower()}_{slug}"


def _extract_params(raw_params: list[Any], root: Mapping[str, Any]) -> list[ApiParam]:
    deduped: dict[tuple[str, str], ApiParam] = {}
    for item in raw_params:
        resolved = _resolve_if_ref(item, root, frozenset())
        if not isinstance(resolved, dict):
            continue
        name = resolved.get("name")
        location = resolved.get("in")
        if not isinstance(name, str) or not name or location not in _PARAM_LOCATIONS:
            continue
        schema = _resolve_if_ref(resolved.get("schema"), root, frozenset())
        schema_type = _schema_type_name(schema, root) if isinstance(schema, dict) else "string"
        param = ApiParam(
            name=name,
            location=cast("ParamLocation", location),
            required=bool(resolved.get("required", location == "path")),
            schema_type=schema_type,
        )
        deduped[(location, name)] = param
    return [deduped[key] for key in sorted(deduped)]


def _extract_request_body_fields(
    request_body: object, root: Mapping[str, Any]
) -> tuple[ApiField, ...]:
    resolved = _resolve_if_ref(request_body, root, frozenset())
    if not isinstance(resolved, dict):
        return ()
    schema = _json_media_schema(resolved.get("content"), root)
    if schema is None:
        return ()
    fields, _ = _schema_object_fields(schema, root, frozenset())
    return fields


def _extract_response_fields(
    responses: object, root: Mapping[str, Any]
) -> tuple[tuple[ApiField, ...], bool]:
    if not isinstance(responses, dict):
        return (), False
    for code in _SUCCESS_STATUSES:
        if code not in responses:
            continue
        resolved = _resolve_if_ref(responses[code], root, frozenset())
        if not isinstance(resolved, dict):
            continue
        schema = _json_media_schema(resolved.get("content"), root)
        if schema is None:
            continue
        return _schema_object_fields(schema, root, frozenset())
    return (), False


def _json_media_schema(content: object, root: Mapping[str, Any]) -> dict[str, Any] | None:
    if not isinstance(content, dict):
        return None
    for media_type in ("application/json", "application/problem+json"):
        entry = content.get(media_type)
        if isinstance(entry, dict) and "schema" in entry:
            resolved = _resolve_if_ref(entry["schema"], root, frozenset())
            return resolved if isinstance(resolved, dict) else None
    for media_type, entry in sorted(content.items()):
        if "json" in str(media_type).lower() and isinstance(entry, dict) and "schema" in entry:
            resolved = _resolve_if_ref(entry["schema"], root, frozenset())
            return resolved if isinstance(resolved, dict) else None
    return None


def _resolve_with_visited(
    node: object, root: Mapping[str, Any], visited: frozenset[str]
) -> tuple[dict[str, Any] | None, frozenset[str]]:
    if not isinstance(node, dict):
        return None, visited
    ref = node.get("$ref")
    if isinstance(ref, str):
        if ref in visited:
            return None, visited
        next_visited = visited | {ref}
        resolved = _resolve_if_ref(node, root, visited)
        return (resolved if isinstance(resolved, dict) else None), next_visited
    return node, visited


def _direct_property_fields(
    schema: dict[str, Any], root: Mapping[str, Any], visited: frozenset[str]
) -> tuple[ApiField, ...]:
    props = schema.get("properties")
    if not isinstance(props, dict) or not props:
        return ()
    required_raw = schema.get("required")
    required = set(required_raw) if isinstance(required_raw, list) else set()
    return tuple(
        ApiField(
            name=str(name),
            schema_type=_schema_type_name(_resolve_if_ref(prop, root, visited), root),
            required=name in required,
        )
        for name, prop in sorted(props.items())
    )


def _schema_object_fields(
    schema: dict[str, Any], root: Mapping[str, Any], visited: frozenset[str]
) -> tuple[tuple[ApiField, ...], bool]:
    if schema.get("type") == "array" and isinstance(schema.get("items"), dict):
        item_schema, next_visited = _resolve_with_visited(schema["items"], root, visited)
        if item_schema is not None:
            return _schema_object_fields(item_schema, root, next_visited)
        return (), False

    direct = _direct_property_fields(schema, root, visited)
    if isinstance(schema.get("allOf"), list):
        all_of_fields, all_of_untyped = _merge_all_of(schema["allOf"], root, visited)
        combined = _combine_fields((*all_of_fields, *direct))
        return combined, all_of_untyped and not combined

    if direct:
        return direct, False

    props = schema.get("properties")
    untyped = schema.get("additionalProperties") is True or (
        schema.get("type") == "object" and not props
    )
    return (), untyped


def _combine_fields(fields: tuple[ApiField, ...]) -> tuple[ApiField, ...]:
    merged: dict[str, ApiField] = {}
    for field in fields:
        prev = merged.get(field.name)
        merged[field.name] = (
            ApiField(
                name=field.name,
                schema_type=field.schema_type,
                required=prev.required or field.required,
            )
            if prev
            else field
        )
    return tuple(merged[name] for name in sorted(merged))


def _merge_all_of(
    parts: list[Any], root: Mapping[str, Any], visited: frozenset[str]
) -> tuple[tuple[ApiField, ...], bool]:
    collected: list[ApiField] = []
    any_untyped = False
    for part in parts:
        resolved, next_visited = _resolve_with_visited(part, root, visited)
        if resolved is None:
            continue
        fields, untyped = _schema_object_fields(resolved, root, next_visited)
        any_untyped = any_untyped or untyped
        collected.extend(fields)
    combined = _combine_fields(tuple(collected))
    return combined, any_untyped and not combined


def _schema_type_name(schema: object, root: Mapping[str, Any]) -> str:
    if not isinstance(schema, dict):
        return "any"
    raw_type = schema.get("type")
    if isinstance(raw_type, str):
        return raw_type
    if isinstance(raw_type, list):
        non_null_types = [str(item) for item in raw_type if item != "null"]
        if non_null_types:
            return non_null_types[0]
    for combinator in ("anyOf", "oneOf"):
        variants = schema.get(combinator)
        if isinstance(variants, list):
            non_null = [
                _schema_type_name(_resolve_if_ref(v, root, frozenset()), root)
                for v in variants
                if not (isinstance(v, dict) and v.get("type") == "null")
            ]
            if non_null:
                return non_null[0]
    return "object" if isinstance(schema.get("properties"), dict) else "any"


def _resolve_if_ref(node: object, root: Mapping[str, Any], visited: frozenset[str]) -> object:
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if not isinstance(ref, str):
        return node
    if not ref.startswith("#/"):
        msg = f"External OpenAPI $ref rejected: {ref}"
        raise OpenApiExternalRefError(msg)
    if ref in visited:
        return {}
    current: object = root
    for segment in ref[2:].split("/"):
        decoded = segment.replace("~1", "/").replace("~0", "~")
        if not isinstance(current, dict) or decoded not in current:
            return {}
        current = current[decoded]
    return _resolve_if_ref(current, root, visited | {ref})
