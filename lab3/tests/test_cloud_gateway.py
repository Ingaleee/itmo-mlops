"""Overlapping requests, recovery and destination-specific provider limits."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from app import generation
from app.generation import ModelGateway, ProviderFailure


MESSAGES = [{"role": "user", "content": "Synthetic public question"}]
SOURCES = [{"status": "Действует"}]
RESULT = "Synthetic answer [1]"


@pytest.fixture(autouse=True)
def cloud_environment(monkeypatch):
    for name in (
        "CLOUD_BASE_URL",
        "CLOUD_MODEL",
        "CLOUD_TIMEOUT_SECONDS",
        "CLOUD_QUOTA_FILE",
        "CLOUD_QUOTA_CODES",
        "LOCAL_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CLOUD_PROVIDER", "llm7")
    monkeypatch.setenv("LLM7_API_KEY", "fake-A")
    monkeypatch.setenv("PETRSU_API_KEY", "fake-B")


def install_transport(monkeypatch, handler):
    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: client(transport=httpx.MockTransport(handler), **kw),
    )


def valid_response():
    content = json.dumps({"answer": RESULT})
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def test_healthy_cloud_allows_overlap_and_late_success_preserves_quota(monkeypatch):
    async def scenario():
        started = asyncio.Event()
        release = asyncio.Event()
        gateway = ModelGateway()
        cloud_calls = 0

        async def generate(messages, local=False):
            nonlocal cloud_calls
            if not local:
                cloud_calls += 1
                if cloud_calls == 1:
                    started.set()
                    await release.wait()
                else:
                    raise ProviderFailure("cloud_quota", 60)
            return RESULT

        monkeypatch.setattr(gateway, "generate", generate)
        first = asyncio.create_task(gateway.answer(MESSAGES, SOURCES))
        await asyncio.wait_for(started.wait(), timeout=1)
        second = await gateway.answer(MESSAGES, SOURCES)
        release.set()
        assert (await first)[1] == "cloud"
        assert second[1:] == ("local", "cloud_quota")
        assert (await gateway.answer(MESSAGES, SOURCES))[1:] == ("local", "cloud_quota")
        assert cloud_calls == 2

    asyncio.run(scenario())


def test_failed_attempt_cannot_undo_a_later_recovery(monkeypatch):
    async def scenario():
        gateway = ModelGateway()
        started = asyncio.Event()
        release = asyncio.Event()
        cloud_calls = 0

        async def generate(messages, local=False):
            nonlocal cloud_calls
            if not local:
                cloud_calls += 1
                if cloud_calls == 1:
                    started.set()
                    await release.wait()
                    raise ProviderFailure("cloud_transport")
                if cloud_calls == 2:
                    raise ProviderFailure("cloud_rate_limit", 0)
            return RESULT

        monkeypatch.setattr(gateway, "generate", generate)
        first = asyncio.create_task(gateway.answer(MESSAGES, SOURCES))
        await asyncio.wait_for(started.wait(), timeout=1)
        assert (await gateway.answer(MESSAGES, SOURCES))[1:] == (
            "local",
            "cloud_rate_limit",
        )
        assert (await gateway.answer(MESSAGES, SOURCES))[1] == "cloud"
        release.set()
        assert (await first)[1:] == ("local", "cloud_transport")
        assert (await gateway.answer(MESSAGES, SOURCES))[1] == "cloud"
        assert cloud_calls == 4

    asyncio.run(scenario())


@pytest.mark.parametrize("recovering", [False, True])
def test_client_cancellation_releases_probe_without_reporting_failure(
    monkeypatch, recovering
):
    async def scenario():
        gateway = ModelGateway()
        started = asyncio.Event()
        if recovering:
            await gateway.circuit.complete(ProviderFailure("cloud_rate_limit", 0))

        async def generate(messages, local=False):
            if not local and not started.is_set():
                started.set()
                await asyncio.Event().wait()
            return RESULT

        monkeypatch.setattr(gateway, "generate", generate)
        first = asyncio.create_task(gateway.answer(MESSAGES, SOURCES))
        await asyncio.wait_for(started.wait(), timeout=1)
        if recovering:
            assert (await gateway.answer(MESSAGES, SOURCES))[1] == "local"
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert (await gateway.answer(MESSAGES, SOURCES))[1] == "cloud"

    asyncio.run(scenario())


@pytest.mark.parametrize("value", ["0", "121", "invalid"])
def test_invalid_cloud_timeout_stops_startup(monkeypatch, value):
    monkeypatch.setenv("CLOUD_TIMEOUT_SECONDS", value)
    with pytest.raises(ValueError):
        ModelGateway()


def test_cloud_deadline_covers_entire_call_and_preserves_cpu_budget(monkeypatch):
    cancelled = asyncio.Event()

    async def respond(request):
        if request.url.host == "api.llm7.io":
            try:
                await asyncio.sleep(0.25)
            except asyncio.CancelledError:
                cancelled.set()
                raise
        return valid_response()

    install_transport(monkeypatch, respond)
    gateway = ModelGateway()
    assert gateway.cloud_timeout == 12
    gateway.cloud_timeout = 0.05
    result = asyncio.run(gateway.answer(MESSAGES, SOURCES))
    assert result[1:] == ("local", "cloud_transport")
    assert cancelled.is_set()
    assert gateway.calls == {"cloud": 1, "local": 1}


@pytest.mark.parametrize(
    "provider,url",
    [
        ("petrsu", "https://api.llm7.io/v1"),
        ("petrsu", "https://llm.cs.petrsu.ru.example.org/v1"),
        ("petrsu", "http://127.0.0.1:8000/v1"),
        ("llm7", "https://llm.cs.petrsu.ru/v1"),
        ("llm7", "http://127.0.0.1:8000/v1"),
        ("unknown", "https://api.llm7.io/v1"),
    ],
)
def test_real_key_cannot_be_routed_to_another_provider(monkeypatch, provider, url):
    monkeypatch.setenv("CLOUD_PROVIDER", provider)
    monkeypatch.setenv("CLOUD_BASE_URL", url)
    with pytest.raises(ValueError):
        ModelGateway()


def test_fault_provider_accepts_only_synthetic_key_on_loopback(monkeypatch):
    monkeypatch.setenv("LLM7_API_KEY", "mock-key-not-secret")
    monkeypatch.setenv("CLOUD_BASE_URL", "http://127.0.0.1:8081/v1")
    gateway = ModelGateway()
    assert gateway.cloud_provider == "mock"
    monkeypatch.setenv("CLOUD_BASE_URL", "http://127.0.0.1:8081@other.invalid/v1")
    with pytest.raises(ValueError):
        ModelGateway()


def test_petrsu_never_substitutes_llm7_key(monkeypatch):
    monkeypatch.setenv("CLOUD_PROVIDER", "petrsu")
    monkeypatch.delenv("PETRSU_API_KEY")
    gateway = ModelGateway()
    assert not gateway.cloud_key
    install_transport(monkeypatch, lambda _: valid_response())
    assert asyncio.run(gateway.answer(MESSAGES, SOURCES))[1:] == (
        "local",
        "cloud_not_configured",
    )
    assert gateway.calls == {"cloud": 0, "local": 1}


def test_petrsu_limits_attempts_in_a_rolling_minute(monkeypatch):
    monkeypatch.setenv("CLOUD_PROVIDER", "petrsu")
    monkeypatch.setenv("CLOUD_TIMEOUT_SECONDS", "90")
    now = 15
    monkeypatch.setattr(generation, "time", SimpleNamespace(monotonic=lambda: now))
    cloud_attempts = []

    def respond(request):
        if request.url.host != "llm-local":
            assert str(request.url) == "https://llm.cs.petrsu.ru/v1/chat/completions"
            assert request.headers["authorization"] == "Bearer fake-B"
            assert request.extensions["timeout"]["read"] == 90
            assert json.loads(request.content)["model"] == "assistant-fast"
            cloud_attempts.append(now)
        return valid_response()

    install_transport(monkeypatch, respond)

    async def scenario():
        nonlocal now
        gateway = ModelGateway()
        await gateway.answer(MESSAGES, SOURCES, private=True)
        assert (await gateway.answer(MESSAGES, SOURCES))[1] == "cloud"
        now = 45
        two = await asyncio.gather(*(gateway.answer(MESSAGES, SOURCES) for _ in range(2)))
        assert [response[1] for response in two] == ["cloud", "cloud"]
        now = 74.99
        assert (await gateway.answer(MESSAGES, SOURCES))[1:] == (
            "local",
            "cloud_rpm_limit",
        )
        now = 75
        assert (await gateway.answer(MESSAGES, SOURCES))[1] == "cloud"
        assert (await gateway.answer(MESSAGES, SOURCES))[1] == "local"
        assert cloud_attempts == [15, 45, 45, 75]
        assert gateway.calls == {"cloud": 4, "local": 3}

    asyncio.run(scenario())
