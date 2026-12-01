"""Fixtures for isolated land survey service tests."""

from collections.abc import Iterator

import pytest
from app.main import create_app
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path) -> Iterator[TestClient]:
    """Create a fresh service and database for each test."""
    with TestClient(create_app(tmp_path / "land-survey-test.db")) as test_client:
        yield test_client


def auth(client: TestClient, username: str) -> dict[str, str]:
    """Log in as a synthetic account and return its temporary header."""
    response = client.post("/api/v1/auth/login", json={"username": username})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}
