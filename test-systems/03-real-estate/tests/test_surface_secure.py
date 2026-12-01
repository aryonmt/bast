"""Correct authorization controls that act as decoys."""

import pytest

from conftest import auth

pytestmark = pytest.mark.integration


def test_offer_list_is_scoped_to_the_current_buyer(client):
    response = client.get("/api/v1/offers", headers=auth(client, "buyer_leyla"))
    assert response.status_code == 200
    assert all(item["buyer_id"] == "buyer_leyla" for item in response.json())


def test_buyer_cannot_publish_a_property(client):
    response = client.post("/api/v1/properties/1/publish", headers=auth(client, "buyer_nima"))
    assert response.status_code == 403


def test_buyer_cannot_read_private_property_documents(client):
    response = client.get("/api/v1/properties/2/documents", headers=auth(client, "buyer_nima"))
    assert response.status_code == 403


def test_owner_cannot_accept_another_owners_offer(client):
    response = client.post("/api/v1/offers/2/accept", headers=auth(client, "owner_ali"))
    assert response.status_code == 403


def test_offer_creation_requires_a_published_property(client):
    response = client.post(
        "/api/v1/properties/1/offers",
        headers=auth(client, "buyer_nima"),
        json={"amount": 100000},
    )
    assert response.status_code == 409


def test_offer_routes_require_authentication(client):
    response = client.get("/api/v1/offers")
    assert response.status_code == 401
