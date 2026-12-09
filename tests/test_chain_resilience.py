"""Model chain: free sibling models in the chain, and one wait-and-retry when quota is hit."""
import asyncio

import httpx
import pytest

from src.core import model_provider as mp
from src.core.model_provider import (
    ModelProvider, ModelProviderError, ModelProviderType, ModelRequest, ModelResponse, ModelSpec,
)


def _quota_error():
    req = httpx.Request("POST", "https://x.test")
    return httpx.HTTPStatusError("429", request=req, response=httpx.Response(429, request=req))


def test_transient_detection():
    assert mp._is_transient_error(_quota_error())
    assert mp._is_transient_error(ModelProviderError("x", ModelProviderType.GEMINI, "m", _quota_error()))
    assert mp._is_transient_error(mp.CircuitBreakerOpen("open"))
    assert not mp._is_transient_error(ValueError("bad"))


def test_env_models(monkeypatch):
    monkeypatch.delenv("X_MODELS", raising=False)
    assert mp._env_models("X_MODELS", "a, b") == ["a", "b"]
    monkeypatch.setenv("X_MODELS", "")
    assert mp._env_models("X_MODELS", "a") == []


class _Client:
    def __init__(self, fail_times=0, exc=None):
        self.calls, self.fail_times, self.exc = 0, fail_times, exc

    async def complete(self, request):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise self.exc
        return ModelResponse(content="ok", model="m", provider=ModelProviderType.GROQ)


def _provider(client):
    p = ModelProvider.__new__(ModelProvider)
    p._clients = {ModelProviderType.GROQ: client}
    p._fallback_chains = {}
    p.register_fallback_chain("gemini", [ModelSpec(ModelProviderType.GROQ, "m1", priority=5)])
    return p


def test_retry_after_quota_then_success(monkeypatch):
    monkeypatch.setattr(mp, "CHAIN_RETRY_DELAY_S", 0.0)
    client = _Client(fail_times=1, exc=_quota_error())
    res = asyncio.run(_provider(client).complete_with_fallback("gemini", ModelRequest(prompt="hi")))
    assert res.content == "ok" and client.calls == 2


def test_non_quota_error_does_not_retry(monkeypatch):
    monkeypatch.setattr(mp, "CHAIN_RETRY_DELAY_S", 0.0)
    client = _Client(fail_times=5, exc=ValueError("bad"))
    with pytest.raises(ModelProviderError):
        asyncio.run(_provider(client).complete_with_fallback("gemini", ModelRequest(prompt="hi")))
    assert client.calls == 1
