"""Unit tests for the safe deterministic OpenAPI catalog builder."""

import json
from pathlib import Path

import pytest

from src.kernel.errors import OpenApiExternalRefError, OpenApiMissingError
from src.modules.scenario_gen.openapi_catalog import (
    build_api_catalog,
    reject_external_refs,
)

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[3]
TEST_SYSTEMS = (
    "01-bank-loans",
    "02-procurement",
    "03-real-estate",
    "04-land-survey",
)


@pytest.mark.parametrize("system_dir", TEST_SYSTEMS)
def test_builds_catalog_deterministically_for_every_test_system(system_dir: str) -> None:
    spec_path = REPO_ROOT / "test-systems" / system_dir / "docs" / "api" / "openapi.json"
    openapi = json.loads(spec_path.read_text(encoding="utf-8"))

    first = build_api_catalog(openapi)
    second = build_api_catalog(openapi)

    assert first == second
    assert first.openapi_hash.startswith("sha256:")
    assert len(first.operations) > 0
    assert all(op.operation_id for op in first.operations)


def test_rejects_missing_or_empty_openapi() -> None:
    with pytest.raises(OpenApiMissingError):
        build_api_catalog({})
    with pytest.raises(OpenApiMissingError):
        build_api_catalog({"openapi": "3.1.0", "paths": {}})


@pytest.mark.parametrize(
    "bad_ref",
    [
        "https://evil.example/schema.json",
        "http://169.254.169.254/latest/meta-data",
        "file:///etc/passwd",
        "./other.yaml#/components/schemas/User",
    ],
)
def test_rejects_external_refs_before_resolution(bad_ref: str) -> None:
    doc = {
        "openapi": "3.1.0",
        "paths": {
            "/items": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {"schema": {"$ref": bad_ref}},
                            },
                        }
                    }
                }
            }
        },
    }
    with pytest.raises(OpenApiExternalRefError):
        reject_external_refs(doc)
    with pytest.raises(OpenApiExternalRefError):
        build_api_catalog(doc)


def test_resolves_local_refs_marks_untyped_and_destructive_ops() -> None:
    doc = {
        "openapi": "3.1.0",
        "info": {"title": "Demo"},
        "paths": {
            "/items/{item_id}": {
                "parameters": [
                    {
                        "name": "item_id",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "integer"},
                    }
                ],
                "post": {
                    "operationId": "update_item",
                    "requestBody": {
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/ItemUpdate"}
                            }
                        }
                    },
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"type": "object", "additionalProperties": True}
                                }
                            },
                        }
                    },
                },
                "delete": {
                    "operationId": "delete_item",
                    "responses": {"204": {"description": "deleted"}},
                },
            }
        },
        "components": {
            "schemas": {
                "ItemUpdate": {
                    "type": "object",
                    "required": ["amount"],
                    "properties": {
                        "amount": {"type": "number"},
                        "note": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                    },
                }
            }
        },
    }
    catalog = build_api_catalog(doc)
    by_id = {op.operation_id: op for op in catalog.operations}

    update = by_id["update_item"]
    assert [p.name for p in update.path_params] == ["item_id"]
    assert [(f.name, f.required, f.schema_type) for f in update.request_body_fields] == [
        ("amount", True, "number"),
        ("note", False, "string"),
    ]
    assert update.response_schema_untyped is True
    assert update.is_destructive is False

    delete = by_id["delete_item"]
    assert delete.is_destructive is True


def test_handles_circular_local_ref_safely() -> None:
    doc = {
        "openapi": "3.1.0",
        "paths": {
            "/nodes": {
                "post": {
                    "operationId": "create_node",
                    "requestBody": {
                        "content": {
                            "application/json": {"schema": {"$ref": "#/components/schemas/Node"}}
                        }
                    },
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
        "components": {
            "schemas": {
                "Node": {
                    "type": "object",
                    "properties": {"parent": {"$ref": "#/components/schemas/Node"}},
                }
            }
        },
    }
    catalog = build_api_catalog(doc)
    assert len(catalog.operations) == 1
    assert [f.name for f in catalog.operations[0].request_body_fields] == ["parent"]


def test_colliding_operation_ids_are_made_unique_deterministically() -> None:
    spec = {
        "openapi": "3.0.0",
        "paths": {
            "/a-b": {"get": {"responses": {}}},
            "/a_b": {"get": {"responses": {}}},
            "/x": {"get": {"operationId": "dup"}, "post": {"operationId": "dup"}},
        },
    }

    first = build_api_catalog(spec)
    ids = [op.operation_id for op in first.operations]

    assert len(set(ids)) == len(ids) == 4
    assert ids == [op.operation_id for op in build_api_catalog(spec).operations]
    assert {"get_a_b", "dup"} <= set(ids)
