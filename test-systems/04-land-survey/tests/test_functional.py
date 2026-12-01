"""Basic parcel and survey lifecycle checks."""

import pytest

from conftest import auth

pytestmark = pytest.mark.integration


def test_surveyor_submits_for_reviewer_approval(client):
    created = client.post(
        "/api/v1/parcels/1001/surveys",
        headers=auth(client, "surveyor_ali"),
        json={"measured_area": 840, "notes": "Boundary markers are visible."},
    )
    assert created.status_code == 201

    submitted = client.post(
        f"/api/v1/surveys/{created.json()['id']}/submit",
        headers=auth(client, "surveyor_ali"),
    )
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "submitted"

    approved = client.post(
        f"/api/v1/surveys/{created.json()['id']}/approve",
        headers=auth(client, "reviewer_mina"),
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"


def test_public_map_contains_parcel_geometry(client):
    response = client.get("/api/v1/parcels")
    assert response.status_code == 200
    assert response.json()[0]["parcel_id"] == 1001
    assert "boundary" in response.json()[0]


def test_openapi_has_unique_ids_for_all_routes(client):
    schema = client.get("/openapi.json").json()
    operation_ids = [
        operation["operationId"]
        for path_item in schema["paths"].values()
        for operation in path_item.values()
        if "operationId" in operation
    ]
    assert len(operation_ids) == len(set(operation_ids))
    assert "/api/v1/parcels/{parcel_id}/surveys" in schema["paths"]
