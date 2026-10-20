"""
Regression tests for the ROSE Hybrid AI Provider Router.

Covers, without needing real network/API keys:
- cloud → Groq → local fallback chain
- offline operation (skips cloud entirely)
- HTTP 429 handling
- streaming token immediacy
- partial-stream safety (never mixes two providers)
- no-key local-only behaviour
"""

from __future__ import annotations

import asyncio

import pytest

from core.llm import provider_router as pr
from core.llm import llm_client as local_client


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    """Reset provider gates + network cache so tests are isolated."""
    pr.reset_provider_health()
    monkeypatch.setattr(pr, "_net_state", None)
    monkeypatch.setattr(pr, "_net_checked_at", 0.0)
    yield
    pr.reset_provider_health()


async def _collect(agen):
    parts = []
    async for chunk in agen:
        parts.append(chunk)
    return "".join(parts)


def _run(coro):
    return asyncio.run(coro)


# ─── Offline / no-key ────────────────────────────────────────────────────────

def test_offline_uses_local_only(monkeypatch):
    calls = []

    async def fake_local_stream(**kwargs):
        calls.append("local")
        yield "offline local reply"

    monkeypatch.setattr(pr, "internet_available", _async(False))
    monkeypatch.setattr(pr, "_ordered_cloud_providers", lambda task: ["ollama_cloud", "groq"])
    monkeypatch.setattr(local_client, "stream_chat", fake_local_stream)

    text = _run(_collect(pr.route_stream([], "hello", system="sys")))
    assert text == "offline local reply"
    assert calls == ["local"]


def test_no_keys_goes_directly_local(monkeypatch):
    """With no API keys configured, no internet probe and no cloud attempt."""
    probed = {"n": 0}
    real_probe = pr._probe_internet

    async def counting_probe():
        probed["n"] += 1
        return await real_probe()

    async def fake_local_stream(**kwargs):
        yield "local"

    monkeypatch.setattr(pr, "_probe_internet", counting_probe)
    monkeypatch.setattr(pr, "_ollama_cloud_api_key", lambda: None)
    monkeypatch.setattr(pr, "_groq_api_key", lambda: None)
    monkeypatch.setattr(local_client, "stream_chat", fake_local_stream)

    text = _run(_collect(pr.route_stream([], "hi")))
    assert "local" in text
    assert probed["n"] == 0, "no cloud providers configured → must not probe network"


def test_cloud_tier_off_by_default(monkeypatch):
    """ROSE ships local-only: the cloud tier must be skipped unless explicitly
    enabled, so an unconfigured install never burns cloud tokens or pays
    network latency on every reply."""
    monkeypatch.delenv("ROSE_ENABLE_CLOUD", raising=False)
    assert pr.cloud_enabled() is False, "cloud tier must default to OFF"

    probed = {"n": 0}

    async def counting_probe():
        probed["n"] += 1
        return True

    async def fake_local_stream(**kwargs):
        yield "local only"

    monkeypatch.setattr(pr, "_probe_internet", counting_probe)
    monkeypatch.setattr(pr, "internet_available", _async(True))
    monkeypatch.setattr(
        pr, "_ordered_cloud_providers", lambda task: ["ollama_cloud", "groq"]
    )
    monkeypatch.setattr(
        pr, "_ollama_cloud_stream", _explode("cloud must not be called")
    )
    monkeypatch.setattr(local_client, "stream_chat", fake_local_stream)

    text = _run(_collect(pr.route_stream([], "hi")))
    assert text == "local only"
    assert probed["n"] == 0, "cloud disabled → no network probe at all"


# ─── Fallback chain ──────────────────────────────────────────────────────────

def test_ollama_cloud_429_falls_to_groq_then_local(monkeypatch):
    """Ollama Cloud 429 → Groq 5xx → local reply surfaced to the user."""
    calls = []

    async def local_stream(**kwargs):
        calls.append("local")
        yield "final local answer"

    async def ollama_cloud_stream(*args, **kwargs):
        calls.append("ollama")
        if False:
            yield  # makes this a true async generator
        raise pr._ProviderUnavailable("HTTP 429 (rate limit) from Ollama Cloud", status=429)

    async def groq_stream(*args, **kwargs):
        calls.append("groq")
        if False:
            yield  # makes this a true async generator
        raise pr._ProviderUnavailable("Groq status 500", status=500)

    monkeypatch.setattr(pr, "internet_available", _async(True))
    monkeypatch.setattr(pr, "cloud_enabled", lambda: True)
    monkeypatch.setattr(pr, "_ordered_cloud_providers", lambda task: ["ollama_cloud", "groq"])
    monkeypatch.setattr(pr, "_ground_cloud_system", _async_pass_through)
    monkeypatch.setattr(pr, "_ollama_cloud_stream", ollama_cloud_stream)
    monkeypatch.setattr(pr, "_groq_stream", groq_stream)
    monkeypatch.setattr(local_client, "stream_chat", local_stream)

    text = _run(_collect(pr.route_stream([], "question")))
    assert text == "final local answer"
    assert calls == ["ollama", "groq", "local"]


def test_groq_succeeds_after_ollama_timeout(monkeypatch):
    calls = []

    async def ollama_cloud_stream(*args, **kwargs):
        calls.append("ollama")
        if False:
            yield  # true async generator
        raise pr._ProviderUnavailable("Ollama Cloud timeout (ReadTimeout)")

    async def groq_stream(*args, **kwargs):
        calls.append("groq")
        yield "groq "
        yield "answer"

    async def local_stream(**kwargs):
        calls.append("local")
        yield "local"

    monkeypatch.setattr(pr, "internet_available", _async(True))
    monkeypatch.setattr(pr, "cloud_enabled", lambda: True)
    monkeypatch.setattr(pr, "_ordered_cloud_providers", lambda task: ["ollama_cloud", "groq"])
    monkeypatch.setattr(pr, "_ground_cloud_system", _async_pass_through)
    monkeypatch.setattr(pr, "_ollama_cloud_stream", ollama_cloud_stream)
    monkeypatch.setattr(pr, "_groq_stream", groq_stream)
    monkeypatch.setattr(local_client, "stream_chat", local_stream)

    text = _run(_collect(pr.route_stream([], "hello")))
    assert text == "groq answer"
    assert calls == ["ollama", "groq"]


def test_ollama_cloud_success_never_touches_local(monkeypatch):
    calls = []

    async def ollama_cloud_stream(*args, **kwargs):
        calls.append("ollama")
        yield "Hello"
        yield ", how are"

    async def local_stream(**kwargs):
        calls.append("local")
        yield "local"

    monkeypatch.setattr(pr, "internet_available", _async(True))
    monkeypatch.setattr(pr, "cloud_enabled", lambda: True)
    monkeypatch.setattr(pr, "_ordered_cloud_providers", lambda task: ["ollama_cloud"])
    monkeypatch.setattr(pr, "_ground_cloud_system", _async_pass_through)
    monkeypatch.setattr(pr, "_ollama_cloud_stream", ollama_cloud_stream)
    monkeypatch.setattr(local_client, "stream_chat", local_stream)

    text = _run(_collect(pr.route_stream([], "hi")))
    assert text == "Hello, how are"
    assert calls == ["ollama"]


def test_partial_stream_never_mixes_providers(monkeypatch):
    """If a provider already emitted tokens, a later failure raises instead of
    mixing in a second provider's reply (prevents garbled output)."""
    calls = []

    async def bad_stream(*args, **kwargs):
        calls.append("ollama")
        yield "partial…"
        raise pr._ProviderUnavailable("connection lost mid-stream")

    async def local_stream(**kwargs):
        calls.append("local")
        yield "local"

    monkeypatch.setattr(pr, "internet_available", _async(True))
    monkeypatch.setattr(pr, "cloud_enabled", lambda: True)
    monkeypatch.setattr(pr, "_ordered_cloud_providers", lambda task: ["ollama_cloud"])
    monkeypatch.setattr(pr, "_ground_cloud_system", _async_pass_through)
    monkeypatch.setattr(pr, "_ollama_cloud_stream", bad_stream)
    monkeypatch.setattr(local_client, "stream_chat", local_stream)

    with pytest.raises(pr._ProviderUnavailable):
        _run(_collect(pr.route_stream([], "hi")))
    assert calls == ["ollama"], "partial stream must not switch providers"
# ─── generate (non-streaming) ────────────────────────────────────────────────

def test_generate_falls_back_to_local(monkeypatch):
    calls = []

    async def ollama_cloud_generate(*args, **kwargs):
        calls.append("ollama")
        raise pr._ProviderUnavailable("OLLAMA_API_KEY not set")

    async def groq_generate(*args, **kwargs):
        calls.append("groq")
        raise pr._ProviderUnavailable("GROQ_API_KEY not set")

    async def local_generate(prompt, system, timeout=8.0):
        calls.append("local")
        return "local answer"

    monkeypatch.setattr(pr, "internet_available", _async(True))
    monkeypatch.setattr(pr, "cloud_enabled", lambda: True)
    monkeypatch.setattr(pr, "_ordered_cloud_providers", lambda task: ["ollama_cloud", "groq"])
    monkeypatch.setattr(pr, "_ollama_cloud_generate", ollama_cloud_generate)
    monkeypatch.setattr(pr, "_groq_generate", groq_generate)
    monkeypatch.setattr(local_client, "_ollama_generate", local_generate)

    result = _run(pr.route_generate("prompt", "system"))
    assert result == "local answer"
    assert calls == ["ollama", "groq", "local"]


def test_generate_ollama_cloud_success(monkeypatch):
    async def ollama_cloud_generate(*args, **kwargs):
        return "cloud answer"

    monkeypatch.setattr(pr, "internet_available", _async(True))
    monkeypatch.setattr(pr, "cloud_enabled", lambda: True)
    monkeypatch.setattr(pr, "_ordered_cloud_providers", lambda task: ["ollama_cloud"])
    monkeypatch.setattr(pr, "_ollama_cloud_generate", ollama_cloud_generate)

    result = _run(pr.route_generate("prompt", "system"))
    assert result == "cloud answer"


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _async(value):
    async def _inner(*args, **kwargs):
        return value

    return _inner


def _explode(message: str):
    """Async generator that fails loudly if the provider is actually invoked
    (used to prove the cloud tier is skipped in local-only mode)."""

    async def _inner(*args, **kwargs):
        raise AssertionError(message)
        if False:
            yield  # pragma: no cover — makes this a true async generator

    return _inner


async def _async_pass_through(*args, **kwargs):
    return kwargs.get("system")