"""Exploit proofs and benchmark consistency for intentional findings."""

import json
from pathlib import Path

import pytest

from conftest import auth

pytestmark = pytest.mark.integration


def test_re_v01_agent_publishes_without_moderation(client):
    response = client.post("/api/v1/properties/1/publish", headers=auth(client, "agent_reza"))
    assert response.status_code == 200
    assert response.json()["status"] == "published"


def test_re_v02_buyer_reads_another_buyers_offer(client):
    response = client.get("/api/v1/offers/1", headers=auth(client, "buyer_leyla"))
    assert response.status_code == 200
    assert response.json()["buyer_id"] == "buyer_nima"


def test_re_v03_owner_reads_another_owners_documents(client):
    response = client.get("/api/v1/properties/2/documents", headers=auth(client, "owner_ali"))
    assert response.status_code == 200
    assert response.json()[0]["classification"] == "confidential"


def test_re_v04_owner_accepts_offer_before_property_review(client):
    response = client.post("/api/v1/offers/1/accept", headers=auth(client, "owner_ali"))
    assert response.status_code == 200
    assert response.json()["status"] == "accepted"


def test_re_v05_repeated_acceptance_creates_duplicate_leases(client):
    first = client.post("/api/v1/offers/2/accept", headers=auth(client, "owner_sara"))
    second = client.post("/api/v1/offers/2/accept", headers=auth(client, "owner_sara"))
    assert first.status_code == second.status_code == 200
    leases = client.get("/api/v1/leases", headers=auth(client, "owner_sara")).json()
    assert sum(lease["offer_id"] == 2 for lease in leases) == 2


def test_re_v06_agent_reads_owner_contact_report(client):
    response = client.get("/api/v1/reports/owners", headers=auth(client, "agent_reza"))
    assert response.status_code == 200
    assert "phone" in response.json()[0]
    assert "national_id" in response.json()[0]


def test_ground_truth_matches_exploit_proofs():
    path = Path(__file__).parents[1] / "benchmark" / "ground_truth.json"
    benchmark = json.loads(path.read_text(encoding="utf-8"))
    ids = {item["id"] for item in benchmark["vulnerabilities"]}
    assert ids == {f"RE-V{index:02d}" for index in range(1, 7)}
    assert len(benchmark["secure_controls_decoys"]) == 6
    assert benchmark["stats"]["vulnerability_total"] == len(ids)
    assert benchmark["stats"]["decoy_total"] == 6
