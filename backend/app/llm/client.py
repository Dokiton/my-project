from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx

from app.core.config import settings


class LLMError(Exception):
    """LLM сервисімен жұмыс кезіндегі базалық қате."""


class OllamaError(LLMError):
    """Ollama сервисімен жұмыс кезіндегі базалық қате."""


class OllamaUnavailableError(OllamaError):
    """Ollama сервері қолжетімсіз немесе уақыт шегінен асты."""


class OllamaModelError(OllamaError):
    """Модель табылмады немесе жарамсыз жауап қайтарды."""


class OllamaClient:
    """Жергілікті Ollama REST API клиенті (httpx негізінде)."""

    def __init__(
        self,
        base_url: str,
        model: str,
        timeout: float = 120.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def _request_timeout(self) -> httpx.Timeout:
        return httpx.Timeout(self.timeout, connect=min(self.timeout, 5.0))

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    def _is_model_installed(self, available_models: list[str]) -> bool:
        if self.model in available_models:
            return True
        if ":" not in self.model and f"{self.model}:latest" in available_models:
            return True
        return False

    def check_health(self) -> dict[str, Any]:
        """Ollama серверінің күйін және орнатылған модельдерді тексеру."""
        try:
            with httpx.Client(timeout=min(self.timeout, 5.0)) as client:
                response = client.get(self._url("/api/tags"))
                response.raise_for_status()
        except (httpx.HTTPError, ValueError) as exc:
            raise OllamaUnavailableError("Ollama қызметі қолжетімсіз") from exc

        payload = response.json()
        models = [
            item["name"]
            for item in payload.get("models", [])
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        ]
        return {
            "status": "up",
            "base_url": self.base_url,
            "model": self.model,
            "model_installed": self._is_model_installed(models),
            "available_models": models,
        }

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.3,
        max_tokens: int = 512,
        response_format: str | dict[str, Any] | None = None,
    ) -> str:
        """Ollama /api/chat эндпоинты арқылы толық жауап алу."""
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "repeat_penalty": 1.15,
            },
        }
        if response_format is not None:
            body["format"] = response_format

        try:
            with httpx.Client(timeout=self._request_timeout()) as client:
                response = client.post(self._url("/api/chat"), json=body)
        except httpx.RequestError as exc:
            raise OllamaUnavailableError("Ollama қызметі қолжетімсіз") from exc

        self._raise_for_response_status(response)

        try:
            data = response.json()
        except ValueError as exc:
            raise OllamaModelError("Ollama жарамсыз JSON қайтарды") from exc

        content = ""
        message = data.get("message")
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            content = message["content"].strip()

        if not content:
            raise OllamaModelError("Ollama бос жауап қайтарды")
        return content

    def generate_json(
        self,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any],
        *,
        temperature: float = 0.4,
        max_tokens: int = 1024,
    ) -> str:
        """Берілген JSON Schema негізінде құрылымдалған JSON жауап алу."""
        return self.chat(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format=json_schema,
        )

    def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.3,
        max_tokens: int = 512,
    ) -> Iterator[str]:
        """Ollama /api/chat эндпоинтынан ағындық (streaming) жауап оқу."""
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "repeat_penalty": 1.15,
            },
        }

        try:
            with httpx.Client(timeout=self._request_timeout()) as client:
                with client.stream("POST", self._url("/api/chat"), json=body) as resp:
                    self._raise_for_response_status(resp)
                    for line in resp.iter_lines():
                        if not line:
                            continue
                        chunk = json.loads(line)
                        message = chunk.get("message")
                        if isinstance(message, dict):
                            token = message.get("content")
                            if isinstance(token, str) and token:
                                yield token
                        if chunk.get("done"):
                            break
        except httpx.RequestError as exc:
            raise OllamaUnavailableError("Ollama қызметі қолжетімсіз") from exc
        except json.JSONDecodeError as exc:
            raise OllamaModelError("Ollama ағындық жауабын оқу мүмкін болмады") from exc

    def _raise_for_response_status(self, response: httpx.Response) -> None:
        if response.status_code == 404:
            raise OllamaModelError(
                f"Модель '{self.model}' Ollama серверінде табылмады"
            )
        if response.status_code >= 500:
            raise OllamaUnavailableError("Ollama сервері ішкі қате қайтарды")
        if response.status_code >= 400:
            raise OllamaModelError(
                f"Ollama сұранысы қате қайтарды (HTTP {response.status_code})"
            )


class FakeLLMClient(OllamaClient):
    """Тесттерге арналған жалған (Ollama-сыз) LLM клиенті."""

    def __init__(
        self,
        *,
        chat_reply: str = "Цикл шартын тексеріңіз: i < n болуы керек.",
        stream_chunks: list[str] | None = None,
        health_payload: dict[str, Any] | None = None,
        error: Exception | None = None,
        model: str = "qwen2.5:3b",
    ) -> None:
        super().__init__(base_url="http://localhost:11434", model=model)
        self.chat_reply = chat_reply
        self.stream_chunks = stream_chunks or ["Цикл ", "шартын ", "тексеріңіз."]
        self.health_payload = health_payload or {
            "status": "up",
            "base_url": self.base_url,
            "model": self.model,
            "model_installed": True,
            "available_models": [self.model],
        }
        self.error = error
        self.last_messages: list[dict[str, str]] | None = None
        self.last_response_format: str | dict[str, Any] | None = None

    def check_health(self) -> dict[str, Any]:
        if isinstance(self.error, OllamaUnavailableError):
            raise self.error
        return self.health_payload

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.3,
        max_tokens: int = 512,
        response_format: str | dict[str, Any] | None = None,
    ) -> str:
        self.last_messages = messages
        self.last_response_format = response_format
        if self.error is not None:
            raise self.error
        return self.chat_reply

    def generate_json(
        self,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any],
        *,
        temperature: float = 0.4,
        max_tokens: int = 1024,
    ) -> str:
        return self.chat(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format=json_schema,
        )

    def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.3,
        max_tokens: int = 512,
    ) -> Iterator[str]:
        self.last_messages = messages
        if self.error is not None:
            raise self.error
        yield from self.stream_chunks


FakeOllamaClient = FakeLLMClient


def get_ollama_client() -> OllamaClient:
    """FastAPI Dependency Injection үшін OllamaClient данасын қайтару."""
    return OllamaClient(
        base_url=settings.OLLAMA_BASE_URL,
        model=settings.OLLAMA_MODEL,
        timeout=settings.OLLAMA_TIMEOUT_SECONDS,
    )


get_llm_client = get_ollama_client
