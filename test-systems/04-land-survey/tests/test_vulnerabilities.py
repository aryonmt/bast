"""Exploit proofs and benchmark consistency for intentional findings."""

import json
from pathlib import Path

import pytest

from conftest import auth

pytestmark = pytest.mark.integration


def test_ls_v01_surveyor_approves_a_submitted_survey(client):
    submitted = client.post(
        "/api/v1/parcels/1002/surveys",
        headers=auth(client, "surveyor_ali"),
        json={"measured_area": 510, "notes": "Ready for review."},
    )
    survey_id = submitted.json()["id"]
    client.post(f"/api/v1/surveys/{survey_id}/submit", headers=auth(client, "surveyor_ali"))

    response = client.post(
        f"/api/v1/surveys/{survey_id}/approve", headers=auth(client, "surveyor_ali")
    )
    assert response.status_code == 200
    assert response.json()["status"] == "approved"


def test_ls_v02_surveyor_reads_another_surveyors_draft(client):
    response = client.get("/api/v1/surveys/2", headers=auth(client, "surveyor_ali"))
    assert response.status_code == 200
    assert response.json()["surveyor_id"] == "surveyor_sara"
    assert response.json()["status"] == "draft"


def test_ls_v03_surveyor_reads_private_landowner_identity(client):
    response = client.get("/api/v1/parcels/1001/owner", headers=auth(client, "surveyor_ali"))
    assert response.status_code == 200
    assert "national_id" in response.json()
    assert "phone" in response.json()


def test_ground_truth_matches_exploit_proofs():
    path = Path(__file__).parents[1] / "benchmark" / "ground_truth.json"
    benchmark = json.loads(path.read_text(encoding="utf-8"))
    ids = {item["id"] for item in benchmark["vulnerabilities"]}
    assert ids == {"LS-V01", "LS-V02", "LS-V03"}
    assert len(benchmark["secure_controls_decoys"]) == 5
    assert benchmark["stats"]["vulnerability_total"] == len(ids)
    assert benchmark["stats"]["decoy_total"] == 5
