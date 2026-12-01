from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.llm import FakeLLMClient, OllamaUnavailableError, get_ollama_client
from app.main import app

client = TestClient(app)


@pytest.fixture
def override_health_llm():
    def _apply(fake_llm: FakeLLMClient) -> None:
        app.dependency_overrides[get_ollama_client] = lambda: fake_llm

    try:
        yield _apply
    finally:
        app.dependency_overrides.pop(get_ollama_client, None)


def test_health_when_database_and_llm_are_up(override_health_llm) -> None:
    override_health_llm(FakeLLMClient())
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["services"] == {"database": "up", "llm": "up"}


def test_health_when_database_is_down(override_health_llm) -> None:
    override_health_llm(FakeLLMClient())
    with patch("app.routers.health.engine.connect") as mock_connect:
        mock_connect.side_effect = OperationalError("SELECT 1", {}, MagicMock())
        response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["services"] == {"database": "down", "llm": "up"}


def test_health_when_llm_is_down(override_health_llm) -> None:
    override_health_llm(FakeLLMClient(error=OllamaUnavailableError("offline")))
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["services"] == {"database": "up", "llm": "down"}
