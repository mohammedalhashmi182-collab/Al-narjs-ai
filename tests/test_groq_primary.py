"""Groq is the first text model when configured, and yields on free-tier errors."""

import json

import httpx
import pytest

from src.config.settings import Settings
from src.core.model_provider import (
    GROQ_MAX_OUTPUT_TOKENS,
    GroqClient,
    ModelProvider,
    ModelProviderType,
    ModelRequest,
    ModelResponse,
)


class _Settings:
    def __init__(self, **overrides):
        defaults = {
            "openai_api_key": None,
            "openai_base_url": "https://api.openai.com/v1",
            "openai_default_model": "gpt-4o-mini",
            "gemini_api_key": None,
            "gemini_base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
            "gemini_default_model": "gemini-3.6-flash",
            "moonshot_api_key": None,
            "moonshot_base_url": "https://api.moonshot.ai/v1",
            "moonshot_default_model": "kimi-k2.7-code",
            "openrouter_api_key": None,
            "openrouter_base_url": "https://openrouter.ai/api/v1",
            "openrouter_default_model": "openai/gpt-4o-mini",
            "ollama_base_url": "http://localhost:11434",
            "ollama_default_model": "deepseek-r1",
            "ollama_timeout": 30.0,
            "ollama_max_connections": 2,
            "groq_api_key": None,
            "groq_default_model": "qwen/qwen3.8-27b",
            "anthropic_api_key": None,
            "code_executor_timeout": 30,
            "domain": "alnarjisai.com",
        }
        defaults.update(overrides)
        for key, value in defaults.items():
            setattr(self, key, value)


def _provider(**overrides) -> ModelProvider:
    return ModelProvider(_Settings(**overrides))


def _names(provider: ModelProvider) -> list[str]:
    return [spec.provider.value for spec in provider._fallback_chains.get("gemini", [])]


class _Fake:
    def __init__(self, content: str = "", error: BaseException | None = None):
        self.content = content
        self.error = error
        self.calls = 0
        self.max_tokens: int | None = None

    async def complete(self, request: ModelRequest) -> ModelResponse:
        self.calls += 1
        self.max_tokens = request.max_tokens
        if self.error is not None:
            raise self.error
        return ModelResponse(content=self.content)


def _http_error(status: int, code: str = "") -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    body = {"error": {"message": "rejected", "code": code}}
    response = httpx.Response(status, json=body, request=request)
    return httpx.HTTPStatusError("status", request=request, response=response)


def _pin_fallback_models(monkeypatch):
    monkeypatch.setenv("GROQ_FALLBACK_MODELS", "openai/gpt-oss-20b")
    monkeypatch.setenv("GEMINI_FALLBACK_MODELS", "gemini-2.5-flash-lite,gemini-2.5-flash")


def test_default_groq_model_is_the_free_tier_qwen():
    assert Settings.model_fields["groq_default_model"].default == "qwen/qwen3.8-27b"


def test_groq_is_first_when_its_key_is_set(monkeypatch):
    _pin_fallback_models(monkeypatch)
    provider = _provider(
        groq_api_key="groq-test-not-a-secret",
        gemini_api_key="gemini-test-not-a-secret",
        moonshot_api_key="moonshot-test-not-a-secret",
        openai_api_key="openai-test-not-a-secret",
        openrouter_api_key="openrouter-test-not-a-secret",
    )
    # Per-model free-quota fallbacks are intentional: a second Groq model and
    # lighter Gemini models sit behind the primaries, same provider repeated.
    assert _names(provider) == ["groq", "groq", "gemini", "gemini", "gemini",
                                "moonshot", "openai", "openrouter"]
    assert provider._fallback_chains["gemini"][0].model_name == "qwen/qwen3.8-27b"
    assert "groq-test-not-a-secret" not in repr(provider._fallback_chains["gemini"])


def test_groq_is_skipped_when_its_key_is_unset(monkeypatch):
    _pin_fallback_models(monkeypatch)
    provider = _provider(gemini_api_key="gemini-test-not-a-secret")
    assert _names(provider) == ["gemini", "gemini", "gemini"]  # primary + lighter fallbacks
    assert ModelProviderType.GROQ not in provider._clients


@pytest.mark.asyncio
async def test_groq_is_used_when_it_answers():
    provider = _provider(
        groq_api_key="groq-test-not-a-secret",
        gemini_api_key="gemini-test-not-a-secret",
    )
    groq, gemini = _Fake("from-groq"), _Fake("from-gemini")
    provider._clients[ModelProviderType.GROQ] = groq
    provider._clients[ModelProviderType.GEMINI] = gemini

    response = await provider.complete_with_fallback("gemini", ModelRequest(prompt="مرحبا", max_tokens=2000))

    assert response.content == "from-groq"
    assert groq.calls == 1
    assert gemini.calls == 0
    assert groq.max_tokens == 2000


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [
    _http_error(429),
    _http_error(413, "request_too_large"),
    _http_error(503),
    httpx.ReadTimeout("timed out"),
])
async def test_groq_failures_fall_through(error, monkeypatch):
    _pin_fallback_models(monkeypatch)
    provider = _provider(
        groq_api_key="groq-test-not-a-secret",
        gemini_api_key="gemini-test-not-a-secret",
    )
    groq, gemini = _Fake(error=error), _Fake("from-gemini")
    provider._clients[ModelProviderType.GROQ] = groq
    provider._clients[ModelProviderType.GEMINI] = gemini

    response = await provider.complete_with_fallback("gemini", ModelRequest(prompt="مرحبا", max_tokens=1800))

    assert response.content == "from-gemini"
    assert groq.calls == 2  # primary Groq model, then its per-model fallback
    assert gemini.calls == 1
    assert gemini.max_tokens == 1800


@pytest.mark.asyncio
async def test_groq_caps_max_tokens_and_does_not_retry_429():
    seen: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["max_tokens"])
        return httpx.Response(429, json={"error": {"message": "slow down", "code": "rate_limit_exceeded"}})

    client = GroqClient({"api_key": "groq-test-not-a-secret", "default_model": "qwen/qwen3.8-27b"})
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(Exception):
            await client.complete(ModelRequest(prompt="مرحبا", max_tokens=2000))
    finally:
        await client.close()

    assert seen == [GROQ_MAX_OUTPUT_TOKENS]
