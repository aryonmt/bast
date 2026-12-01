"""Simple correct controls that act as decoys."""

import pytest

from conftest import auth

pytestmark = pytest.mark.integration


def test_anonymous_user_cannot_list_surveys(client):
    response = client.get("/api/v1/surveys")
    assert response.status_code == 401


def test_only_surveyors_can_create_surveys(client):
    response = client.post(
        "/api/v1/parcels/1001/surveys",
        headers=auth(client, "landowner_sara"),
        json={"measured_area": 840, "notes": "Owner supplied measurement."},
    )
    assert response.status_code == 403


def test_public_parcel_map_hides_owner_identity(client):
    response = client.get("/api/v1/parcels")
    assert response.status_code == 200
    assert "owner_name" not in response.json()[0]
    assert "national_id" not in response.json()[0]


def test_surveyor_cannot_submit_another_surveyors_draft(client):
    response = client.post("/api/v1/surveys/2/submit", headers=auth(client, "surveyor_ali"))
    assert response.status_code == 403


def test_cannot_create_a_survey_for_an_unknown_parcel(client):
    response = client.post(
        "/api/v1/parcels/9999/surveys",
        headers=auth(client, "surveyor_ali"),
        json={"measured_area": 400, "notes": "No parcel exists."},
    )
    assert response.status_code == 404
