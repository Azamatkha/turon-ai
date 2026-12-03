"""Asosiy LLM (vLLM) ishlamasa — zaxira (Ollama) ishlatiladi."""

from collections.abc import AsyncIterator
from typing import Any

import pytest

from src.core.ai.clients import fallback as fb
from src.core.ai.schemas import AttemptInfo, DiagnosticResponse, TextGenResult
from src.core.errors.exceptions import InfrastructureException


class _Fake:
    def __init__(self, name: str, fail: bool = False, fail_after: int | None = None) -> None:
        self.name = name
        self.fail = fail
        self.fail_after = fail_after
        self.calls = 0

    async def generate_text_with_usage(self, prompt: str, **_: Any) -> TextGenResult:
        self.calls += 1
        if self.fail:
            raise InfrastructureException("LLM connection error: ConnectError")
        return TextGenResult(
            text=self.name, finish_reason="stop", prompt_tokens=0, completion_tokens=0, max_tokens=10
        )

    async def stream_generate(self, prompt: str, **_: Any) -> AsyncIterator[dict[str, Any]]:
        self.calls += 1
        for i, part in enumerate(["a", "b"]):
            if self.fail or (self.fail_after is not None and i >= self.fail_after):
                raise InfrastructureException("uzildi")
            yield {"type": "delta", "text": f"{self.name}{part}"}
        yield {"type": "done"}

    async def ping(self) -> DiagnosticResponse:
        return DiagnosticResponse(
            ok=not self.fail,
            latency_ms=1,
            used_model=self.name,
            fallback_used=False,
            total_attempts=1,
            model_chain=[self.name],
            attempts=[AttemptInfo(model=self.name, attempt=1, ok=not self.fail)],
        )


def _client(primary: _Fake, secondary: _Fake) -> Any:
    return fb.FallbackAIClient.__wrapped__(primary, secondary, "vllm", "ollama")


@pytest.mark.asyncio
async def test_uses_primary_when_ok() -> None:
    client = _client(_Fake("vllm"), _Fake("ollama"))
    assert (await client.generate_text_with_usage("q", max_tokens=10)).text == "vllm"


@pytest.mark.asyncio
async def test_switches_and_skips_dead_primary_during_cooldown() -> None:
    primary, secondary = _Fake("vllm", fail=True), _Fake("ollama")
    client = _client(primary, secondary)

    assert (await client.generate_text_with_usage("q", max_tokens=10)).text == "ollama"
    assert (await client.generate_text_with_usage("q", max_tokens=10)).text == "ollama"
    # Ikkinchi so'rovda o'lik server qayta so'ralmadi
    assert primary.calls == 1

    # Muddat tugagach asosiy yana sinaladi va tiklanadi
    primary.fail = False
    client._down_until = 0.0
    assert (await client.generate_text_with_usage("q", max_tokens=10)).text == "vllm"


@pytest.mark.asyncio
async def test_stream_falls_back_before_first_chunk() -> None:
    client = _client(_Fake("vllm", fail=True), _Fake("ollama"))
    events = [e async for e in client.stream_generate("q", max_tokens=10)]
    assert [e.get("text") for e in events if e["type"] == "delta"] == ["ollamaa", "ollamab"]


@pytest.mark.asyncio
async def test_stream_error_after_text_is_not_mixed() -> None:
    client = _client(_Fake("vllm", fail_after=1), _Fake("ollama"))
    with pytest.raises(InfrastructureException):
        _ = [e async for e in client.stream_generate("q", max_tokens=10)]


@pytest.mark.asyncio
async def test_ping_reports_fallback() -> None:
    res = await _client(_Fake("vllm", fail=True), _Fake("ollama")).ping()
    assert res.ok and res.fallback_used
    assert res.model_chain == ["vllm", "ollama"]


@pytest.mark.asyncio
async def test_secondary_error_is_raised() -> None:
    client = _client(_Fake("vllm", fail=True), _Fake("ollama", fail=True))
    with pytest.raises(InfrastructureException):
        await client.generate_text_with_usage("q", max_tokens=10)
