"""Memory gate, capped uploads, and the per-model circuit breaker."""
import asyncio
import inspect

import httpx
import pytest

from src.core import model_provider as mp
from src.core.model_provider import (
    BaseModelClient,
    CircuitBreakerOpen,
    ModelProviderError,
    ModelProviderType,
    ModelRequest,
)
from src.services import heavy_tasks
from src.services.heavy_tasks import UploadTooLarge, read_upload_limited


class _Upload:
    def __init__(self, chunks, size=None):
        self._chunks = list(chunks)
        self.size = size
        self.read_sizes = []

    async def read(self, size=-1):
        self.read_sizes.append(size)
        return self._chunks.pop(0) if self._chunks else b""


def test_upload_declared_size_refused_before_reading():
    upload = _Upload([b"x" * 10], size=10_000)
    with pytest.raises(UploadTooLarge):
        asyncio.run(read_upload_limited(upload, 100))
    assert upload.read_sizes == []  # not a single byte was read


def test_upload_streamed_with_cap():
    upload = _Upload([b"x" * 10, b"y" * 10])
    with pytest.raises(UploadTooLarge):
        asyncio.run(read_upload_limited(upload, 15))
    ok = _Upload([b"ab", b"cd"])
    assert asyncio.run(read_upload_limited(ok, 15)) == b"abcd"
    assert all(0 < size <= 1024 * 1024 for size in ok.read_sizes)


def test_heavy_tasks_serialise_and_release_memory(monkeypatch):
    released = []
    monkeypatch.setattr(heavy_tasks, "HEAVY_TASK_SEMAPHORE", asyncio.Semaphore(1))
    monkeypatch.setattr(heavy_tasks, "release_memory", lambda: released.append(1))
    order = []

    async def job(name):
        async with heavy_tasks.heavy_task():
            order.append(f"{name}-start")
            await asyncio.sleep(0.01)
            order.append(f"{name}-end")

    async def run():
        await asyncio.gather(job("a"), job("b"))

    asyncio.run(run())
    assert order in (["a-start", "a-end", "b-start", "b-end"],
                     ["b-start", "b-end", "a-start", "a-end"])
    assert released == [1, 1]


def _http_error(status):
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return httpx.HTTPStatusError(
        "status", request=request, response=httpx.Response(status, request=request))


class _Client(BaseModelClient):
    def __init__(self, provider, **config):
        super().__init__(config)
        self._provider = provider
        self.calls = 0

    @property
    def provider_type(self):
        return self._provider

    async def _complete_raw(self, request):
        self.calls += 1
        if request.metadata.get("model_name") == "healthy":
            return {}
        if self._provider == ModelProviderType.GROQ:
            raise _http_error(429)  # quota: falls through, never retried
        raise ValueError("boom")

    async def _stream_raw(self, request):
        yield "ok"

    def _extract_content(self, response):
        return "ok"


def _request(model):
    return ModelRequest(prompt="hi", metadata={"model_name": model})


def test_breaker_is_per_model_not_per_provider():
    client = _Client(ModelProviderType.GROQ, circuit_breaker_threshold=2)

    async def run():
        for _ in range(2):
            with pytest.raises(ModelProviderError):
                await client.complete(_request("exhausted"))
        calls_before = client.calls
        with pytest.raises(CircuitBreakerOpen):
            await client.complete(_request("exhausted"))
        assert client.calls == calls_before  # open breaker fails fast
        # The sibling model on the same key is unaffected.
        response = await client.complete(_request("healthy"))
        assert response.content == "ok"

    asyncio.run(run())


def test_retries_count_as_one_breaker_failure():
    # 3 attempts (with the production backoff, ~6s) must count once, so two
    # failing logical calls no longer open a threshold-5 breaker early.
    client = _Client(ModelProviderType.GEMINI, circuit_breaker_threshold=5)

    async def run():
        with pytest.raises(ModelProviderError):
            await client.complete(_request("m"))

    asyncio.run(run())
    assert client.calls == 3
    assert client._breaker_for("m").failure_count == 1


def test_groq_fallback_defaults_are_not_retired_models():
    source = inspect.getsource(mp.ModelProvider._initialize_clients)
    assert "openai/gpt-oss-120b,openai/gpt-oss-20b" in source
    assert "llama-3.3-70b-versatile,llama-3.1-8b-instant" not in source
