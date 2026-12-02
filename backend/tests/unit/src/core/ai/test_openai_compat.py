"""vLLM (OpenAI-mos) klienti: so'rov formati, javobni o'qish, tool-calling, oqim."""

import json
from typing import Any

import httpx
import pytest

from src.core.ai.clients.openai_compat import (
    OpenAICompatClient,
    _clean_text,
    openai_error_message,
    to_openai_messages,
)


def _client(handler: Any) -> Any:
    client = OpenAICompatClient.__wrapped__(http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    client.base_url = "http://llm.test/v1"
    client.model = "qwen-test"
    client._headers = {"Authorization": "Bearer test-key"}
    return client


def _reply(content: str, **extra: Any) -> dict[str, Any]:
    return {
        "choices": [{"message": {"role": "assistant", "content": content, **extra}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7},
    }


@pytest.mark.asyncio
async def test_generate_text_request_and_usage() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_reply("Salom"))

    result = await _client(handler).generate_text_with_usage(
        "savol", system_prompt="tizim", max_tokens=50, temperature=0.2
    )

    assert seen["url"] == "http://llm.test/v1/chat/completions"
    assert seen["auth"] == "Bearer test-key"
    body = seen["body"]
    assert body["max_tokens"] == 50 and body["temperature"] == 0.2
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert "options" not in body and "keep_alive" not in body
    assert body["messages"][0] == {"role": "system", "content": "tizim"}
    assert (result.text, result.prompt_tokens, result.completion_tokens) == ("Salom", 11, 7)
    assert result.finish_reason == "stop"


@pytest.mark.asyncio
async def test_json_schema_and_think_tags_stripped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["response_format"]["type"] == "json_schema"
        assert body["chat_template_kwargs"] == {"enable_thinking": True}
        return httpx.Response(200, json=_reply('<think>o\'ylayapman</think>{"a": 1}'))

    res = await _client(handler).generate_json(
        "q", {"type": "object"}, max_tokens=100, think=True
    )
    assert res.data == {"a": 1}


def test_clean_text_only_closing_tag() -> None:
    assert _clean_text("mulohaza...</think>\n\nJavob") == "Javob"
    assert _clean_text(None) == ""


@pytest.mark.asyncio
async def test_tool_calls_parsed_from_json_string() -> None:
    call = {"id": "c1", "type": "function", "function": {"name": "search", "arguments": '{"q": "kredit"}'}}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_reply("", tool_calls=[call], reasoning=None))

    turn = await _client(handler).chat_tools(
        [{"role": "user", "content": "x"}], [{"type": "function"}], max_tokens=50
    )
    assert turn.tool_calls[0].name == "search"
    assert turn.tool_calls[0].arguments == {"q": "kredit"}
    assert "reasoning" not in turn.message


def test_tool_messages_get_call_ids_and_unanswered_dropped() -> None:
    msgs = [
        {"role": "user", "content": "x"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "a", "function": {"name": "rates", "arguments": {}}},
                {"id": "b", "function": {"name": "search", "arguments": {"q": 1}}},
            ],
        },
        {"role": "tool", "tool_name": "search", "content": "natija"},
    ]
    out = to_openai_messages(msgs)
    assert out[2] == {"role": "tool", "tool_call_id": "b", "content": "natija"}
    assert [c["id"] for c in out[1]["tool_calls"]] == ["b"]
    assert out[1]["tool_calls"][0]["function"]["arguments"] == '{"q": 1}'


@pytest.mark.asyncio
async def test_stream_sse() -> None:
    lines = [
        {"choices": [{"delta": {"content": "Sa"}}]},
        {"choices": [{"delta": {"content": "lom"}, "finish_reason": "stop"}]},
        {"choices": [], "usage": {"completion_tokens": 2}},
    ]
    body = "".join(f"data: {json.dumps(x)}\n\n" for x in lines) + "data: [DONE]\n\n"

    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["stream"] is True
        return httpx.Response(200, text=body)

    events = [e async for e in _client(handler).stream_generate("q", max_tokens=10)]
    assert "".join(e["text"] for e in events if e["type"] == "delta") == "Salom"
    assert events[-1] == {"type": "done", "completion_tokens": 2, "finish_reason": "stop"}


@pytest.mark.asyncio
async def test_context_window_from_models() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/models"
        return httpx.Response(200, json={"data": [{"id": "qwen-test", "max_model_len": 65536}]})

    assert await _client(handler).context_window() == 65536


def test_error_messages_hide_nothing_secret() -> None:
    assert "LLM_API_KEY" in openai_error_message(401, "{}", "m")
    assert "LLM_MODEL" in openai_error_message(
        404, json.dumps({"error": {"message": "The model `m` does not exist."}}), "m"
    )
    assert "/v1" in openai_error_message(404, '{"detail":"Not Found"}', "m")
