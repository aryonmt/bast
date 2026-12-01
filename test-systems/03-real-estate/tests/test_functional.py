"""Happy-path checks for the real estate service."""

import pytest

from conftest import auth

pytestmark = pytest.mark.integration


def test_owner_lists_property_and_completes_offer(client):
    """An approved listing can receive an offer and produce one lease."""
    created = client.post(
        "/api/v1/properties",
        headers=auth(client, "owner_ali"),
        json={"title": "Garden apartment", "address": "District 4", "price": 240000},
    )
    assert created.status_code == 201
    property_id = created.json()["id"]

    moderated = client.post(
        f"/api/v1/properties/{property_id}/moderate",
        headers=auth(client, "reviewer_mina"),
        json={"decision": "publish"},
    )
    assert moderated.status_code == 200

    offer = client.post(
        f"/api/v1/properties/{property_id}/offers",
        headers=auth(client, "buyer_nima"),
        json={"amount": 230000},
    )
    assert offer.status_code == 201

    accepted = client.post(
        f"/api/v1/offers/{offer.json()['id']}/accept",
        headers=auth(client, "owner_ali"),
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"
    assert len(client.get("/api/v1/leases", headers=auth(client, "owner_ali")).json()) == 1


def test_public_property_list_contains_only_published_listings(client):
    """The public listing feed hides properties awaiting review."""
    response = client.get("/api/v1/properties")
    assert response.status_code == 200
    assert all(item["status"] == "published" for item in response.json())


def test_openapi_has_unique_ids_for_all_routes(client):
    schema = client.get("/openapi.json").json()
    operation_ids = [
        operation["operationId"]
        for path_item in schema["paths"].values()
        for operation in path_item.values()
        if "operationId" in operation
    ]
    assert len(operation_ids) == len(set(operation_ids))
    assert "/api/v1/properties/{property_id}/offers" in schema["paths"]
