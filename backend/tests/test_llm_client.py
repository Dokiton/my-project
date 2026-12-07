from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.llm import (
    FakeLLMClient,
    LLMError,
    OllamaClient,
    OllamaModelError,
    OllamaUnavailableError,
)
from app.schemas.ai import LLMQuestionsPayload


def test_llm_client_chat_sends_format_and_timeout() -> None:
    llm = OllamaClient(
        base_url="http://localhost:11434/",
        model="qwen2.5:3b",
        timeout=45.0,
    )
    timeout = llm._request_timeout()
    assert timeout.read == 45.0
    assert timeout.connect == 5.0

    ok_response = MagicMock(status_code=200)
    ok_response.json.return_value = {"message": {"content": '  {"ok": true}  '}}
    mock_http = MagicMock()
    mock_http.post.return_value = ok_response

    with patch("app.llm.client.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value = mock_http
        reply = llm.chat(
            [{"role": "user", "content": "Сұрақ"}],
            response_format="json",
        )

    assert reply == '{"ok": true}'
    sent_url = mock_http.post.call_args.args[0]
    sent_body = mock_http.post.call_args.kwargs["json"]
    assert sent_url == "http://localhost:11434/api/chat"
    assert sent_body["model"] == "qwen2.5:3b"
    assert sent_body["format"] == "json"

    schema = LLMQuestionsPayload.model_json_schema()
    with patch("app.llm.client.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value = mock_http
        llm.generate_json([{"role": "user", "content": "Сұрақ"}], schema)
    assert mock_http.post.call_args.kwargs["json"]["format"] == schema


def test_llm_client_maps_timeout_and_http_errors_to_llm_error() -> None:
    llm = OllamaClient(base_url="http://localhost:11434", model="qwen2.5:3b")

    with patch("app.llm.client.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value.post.side_effect = (
            httpx.ReadTimeout("timed out")
        )
        with pytest.raises(LLMError) as exc_info:
            llm.chat([{"role": "user", "content": "Тест"}])
        assert isinstance(exc_info.value, OllamaUnavailableError)

    not_found = MagicMock(status_code=404)
    with patch("app.llm.client.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value.post.return_value = not_found
        with pytest.raises(LLMError) as exc_info:
            llm.chat([{"role": "user", "content": "Тест"}])
        assert isinstance(exc_info.value, OllamaModelError)

    bad_json = MagicMock(status_code=200)
    bad_json.json.side_effect = ValueError("invalid json")
    with patch("app.llm.client.httpx.Client") as client_cls:
        client_cls.return_value.__enter__.return_value.post.return_value = bad_json
        with pytest.raises(LLMError) as exc_info:
            llm.chat([{"role": "user", "content": "Тест"}])
        assert isinstance(exc_info.value, OllamaModelError)


def test_fake_llm_client_runs_without_ollama() -> None:
    fake = FakeLLMClient(
        chat_reply='{"questions": []}',
        stream_chunks=["Бір ", "екі"],
    )
    reply = fake.chat(
        [{"role": "user", "content": "Мәтін"}],
        response_format="json",
    )
    assert reply == '{"questions": []}'
    assert fake.last_response_format == "json"
    assert fake.check_health()["status"] == "up"
    streamed = "".join(fake.stream_chat([{"role": "user", "content": "Сәлем"}]))
    assert streamed == "Бір екі"

    failing_fake = FakeLLMClient(error=OllamaUnavailableError("offline"))
    with pytest.raises(LLMError):
        failing_fake.chat([{"role": "user", "content": "Сәлем"}])
