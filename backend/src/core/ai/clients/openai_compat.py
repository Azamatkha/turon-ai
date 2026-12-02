"""OpenAI-mos chat klienti (vLLM: /v1/chat/completions).

2026-12-02 dan GPU serveridagi modellarni vLLM xizmat qiladi. OllamaClient
bilan bir xil interfeys (BaseAIClient) — chaqiruvchi kod o'zgarmaydi,
provayder .env dagi AI_PROVIDER=vllm bilan tanlanadi.

Ollama'dan farqlar (shu klient ichida hal qilinadi):
* har so'rovda `Authorization: Bearer <LLM_API_KEY>` — kalit logga chiqmaydi;
* mulohaza (thinking) `chat_template_kwargs.enable_thinking` bilan boshqariladi
  va max_tokens ichiga kiradi — standart holatda O'CHIQ, aks holda model butun
  limitni mulohazaga sarflab, bo'sh javob qaytarishi mumkin;
* num_ctx / keep_alive / options yuborilmaydi — kontekst oynasini server
  belgilaydi (/v1/models -> max_model_len);
* JSON sxema — `response_format: json_schema`;
* tool-call argumentlari JSON satr; tool javobi `tool_call_id` bilan;
* oqim — SSE (`data: {...}`, oxirida `data: [DONE]`);
* rasm — content ichida `image_url` (data URL).
"""

import base64
from collections.abc import AsyncIterator
import json
import re
import time
from typing import Any

import httpx

from loggers import get_logger
from src.core.ai.interfaces import BaseAIClient
from src.core.ai.parsing import extract_json
from src.core.ai.prompts import DIAGNOSTIC_PROMPT, DIAGNOSTIC_SYSTEM
from src.core.ai.schemas import (
    AttemptInfo,
    CallResult,
    DiagnosticResponse,
    TextGenResult,
    ToolCall,
    ToolTurn,
)
from src.core.errors.exceptions import InfrastructureException
from src.core.patterns.singleton import singleton
from src.main.config import config

logger = get_logger(__name__)

# Reasoning-parser yoqilmagan serverda mulohaza matn ichida keladi
_THINK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL)


def openai_error_message(status: int, body: str, model: str) -> str:
    """OpenAI-mos server xatosini BITTA tushunarli qatorga aylantiradi.
    Javob tanasida kalit bo'lmaydi, lekin baribir qisqartiriladi."""
    try:
        err = json.loads(body)
        detail = err.get("error") or err.get("detail") or body
        if isinstance(detail, dict):
            detail = detail.get("message") or str(detail)
        detail = str(detail)
    except (ValueError, AttributeError):
        detail = body
    detail = " ".join(detail.split())[:200]
    if status == 401:
        return "LLM serveri: API-kalit yo'q yoki noto'g'ri (.env dagi LLM_API_KEY)"
    if status == 404 and "does not exist" in detail.lower():
        return (
            f"LLM modeli topilmadi: {model!r} — .env dagi LLM_MODEL ni "
            "/v1/models javobidagi nom bilan tekshiring"
        )
    if status == 404:
        return f"LLM serveri 404: manzil /v1 bilan tugashini tekshiring ({detail})"
    return f"LLM error {status}: {detail}"


def _clean_text(text: str | None) -> str:
    """Matnga tushib qolgan mulohaza blokini olib tashlaydi."""
    text = text or ""
    if "<think>" in text:
        text = _THINK_RE.sub("", text)
    # Ochuvchi teg shablonning o'zida bo'lsa, matnda faqat yopuvchisi keladi
    if "</think>" in text:
        text = text.rsplit("</think>", 1)[1]
    return text.strip()


def to_openai_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Agentning xabarlarini OpenAI formatiga keltiradi.

    Agent (knowledge/agent.py) tool javobini Ollama uslubida yozadi:
    {"role": "tool", "tool_name": ..., "content": ...}. OpenAI formatida
    `tool_call_id` shart — oldingi assistant xabaridagi chaqiruvlar tartibida
    (nomi mos keladigani) beriladi. Javobsiz qolgan chaqiruvlar (agent bir
    qadamda faqat birinchi N tasini bajaradi) assistant xabaridan olib
    tashlanadi — aks holda server "javobsiz tool_call" deb rad etishi mumkin."""
    out: list[dict[str, Any]] = []
    pending: list[tuple[dict[str, Any], str]] = []
    answered: set[str] = set()
    for msg in messages:
        role = msg.get("role")
        if role == "assistant":
            clean: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
            calls = []
            for i, raw in enumerate(msg.get("tool_calls") or []):
                fn = dict((raw or {}).get("function") or {})
                args = fn.get("arguments")
                if not isinstance(args, str):
                    args = json.dumps(args or {}, ensure_ascii=False)
                call_id = str((raw or {}).get("id") or f"call_{len(out)}_{i}")
                call = {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": str(fn.get("name") or ""), "arguments": args},
                }
                calls.append(call)
                pending.append((call, call_id))
            if calls:
                clean["tool_calls"] = calls
            out.append(clean)
        elif role == "tool":
            call_id = msg.get("tool_call_id")
            if not call_id:
                name = msg.get("tool_name") or msg.get("name")
                pick = next(
                    (p for p in pending if p[1] not in answered and p[0]["function"]["name"] == name),
                    None,
                ) or next((p for p in pending if p[1] not in answered), None)
                call_id = pick[1] if pick else f"call_orphan_{len(out)}"
            answered.add(str(call_id))
            out.append({"role": "tool", "tool_call_id": call_id, "content": str(msg.get("content", ""))})
        else:
            out.append(msg)
    # Javobsiz chaqiruvlarni olib tashlash
    for msg in out:
        if msg.get("tool_calls"):
            msg["tool_calls"] = [c for c in msg["tool_calls"] if c["id"] in answered]
            if not msg["tool_calls"]:
                del msg["tool_calls"]
    return out


@singleton
class OpenAICompatClient(BaseAIClient):
    def __init__(self, http: httpx.AsyncClient) -> None:
        self.base_url = config.ai.LLM_BASE_URL.rstrip("/")
        self.model = config.ai.chat_model
        self.timeout = config.ai.TIMEOUT_SECONDS
        self.default_temperature = config.ai.DEFAULT_TEMPERATURE
        self.vision = config.ai.LLM_VISION
        self.http = http
        key = config.ai.LLM_API_KEY
        # Kalit faqat shu sarlavhada; repr/logga chiqmaydi
        self._headers = {"Authorization": f"Bearer {key}"} if key else {}
        self._ctx: int | None = None
        self._ctx_checked = 0.0

    CTX_PROBE_TIMEOUT = 5.0
    # /v1/models qayta so'ralmaydigan vaqt (oyna faqat server qayta ishga tushsa o'zgaradi)
    CTX_CACHE_TTL = 600.0

    # ----- helpers ----- #
    def _payload(
        self,
        messages: list[dict[str, Any]],
        temperature: float | None,
        max_tokens: int,
        think: bool,
    ) -> dict[str, Any]:
        return {
            "model": self.model,
            "messages": to_openai_messages(messages),
            "temperature": temperature if temperature is not None else self.default_temperature,
            "max_tokens": max_tokens,
            # Mulohaza max_tokens ichiga kiradi — kerak bo'lmasa o'chiq
            "chat_template_kwargs": {"enable_thinking": think},
        }

    @staticmethod
    def _build_messages(prompt: str, system_prompt: str | None) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        return messages

    async def _post(self, payload: dict[str, Any], timeout: float | None) -> dict[str, Any]:
        try:
            resp = await self.http.post(
                f"{self.base_url}/chat/completions",
                json=payload,
                headers=self._headers,
                timeout=timeout if timeout is not None else self.timeout,
            )
        except httpx.HTTPError as exc:
            raise InfrastructureException(
                f"LLM connection error: {type(exc).__name__} {exc}".rstrip()
            ) from exc
        if resp.status_code != 200:
            raise InfrastructureException(
                openai_error_message(resp.status_code, resp.text, self.model)
            )
        data: dict[str, Any] = resp.json()
        return data

    async def _chat(
        self,
        messages: list[dict[str, Any]],
        temperature: float | None,
        max_tokens: int,
        think: bool = False,
        schema: dict[str, Any] | None = None,
        timeout: float | None = None,
        tools: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        payload = self._payload(messages, temperature, max_tokens, think)
        if schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "answer", "schema": schema},
            }
        if tools:
            payload["tools"] = tools
        return await self._post(payload, timeout)

    @staticmethod
    def _message(data: dict[str, Any]) -> dict[str, Any]:
        choices = data.get("choices") or [{}]
        return dict(choices[0].get("message") or {})

    @staticmethod
    def _finish(data: dict[str, Any]) -> str:
        choices = data.get("choices") or [{}]
        return str(choices[0].get("finish_reason") or "")

    @staticmethod
    def _usage(data: dict[str, Any]) -> tuple[int, int]:
        usage = data.get("usage") or {}
        return int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)

    def _result(self, data: dict[str, Any], max_tokens: int) -> TextGenResult:
        prompt_tokens, completion_tokens = self._usage(data)
        return TextGenResult(
            text=_clean_text(self._message(data).get("content")),
            finish_reason=self._finish(data),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            max_tokens=max_tokens,
        )

    # ----- interface ----- #
    async def generate_text(
        self,
        prompt: str,
        *,
        temperature: float | None = None,
        max_tokens: int,
        system_prompt: str | None = None,
        think: bool = False,
    ) -> str:
        result = await self.generate_text_with_usage(
            prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            system_prompt=system_prompt,
            think=think,
        )
        return result.text

    async def generate_text_with_usage(
        self,
        prompt: str,
        *,
        temperature: float | None = None,
        max_tokens: int,
        system_prompt: str | None = None,
        think: bool = False,
    ) -> TextGenResult:
        data = await self._chat(
            self._build_messages(prompt, system_prompt), temperature, max_tokens, think=think
        )
        return self._result(data, max_tokens)

    @staticmethod
    def _tool_calls(message: dict[str, Any]) -> list[ToolCall]:
        """`tool_calls[].function.arguments` — JSON satr; buzuq bo'lsa bo'sh."""
        calls: list[ToolCall] = []
        for raw in message.get("tool_calls") or []:
            fn = (raw or {}).get("function") or {}
            name = str(fn.get("name") or "").strip()
            if not name:
                continue
            args = fn.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args) if args.strip() else {}
                except ValueError:
                    args = {}
            calls.append(ToolCall(name=name, arguments=args if isinstance(args, dict) else {}))
        return calls

    async def chat_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        temperature: float | None = None,
        max_tokens: int,
        timeout: float | None = None,
    ) -> ToolTurn:
        data = await self._chat(
            messages, temperature, max_tokens, think=False, timeout=timeout, tools=tools
        )
        message = self._message(data)
        content = _clean_text(message.get("content"))
        # Suhbatga qaytariladigan xabar: faqat kerakli maydonlar (reasoning,
        # refusal kabi None maydonlar keyingi so'rovda xato berishi mumkin)
        kept: dict[str, Any] = {"content": content}
        if message.get("tool_calls"):
            kept["tool_calls"] = message["tool_calls"]
        prompt_tokens, completion_tokens = self._usage(data)
        return ToolTurn(
            content=content,
            tool_calls=self._tool_calls(message),
            message=kept,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            finish_reason=self._finish(data),
        )

    async def stream_generate(
        self,
        prompt: str,
        *,
        temperature: float | None = None,
        max_tokens: int,
        system_prompt: str | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """SSE oqimi: {"type": "delta", "text": ...}, oxirida
        {"type": "done", "completion_tokens": N, "finish_reason": ...}."""
        payload = self._payload(
            self._build_messages(prompt, system_prompt), temperature, max_tokens, False
        )
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
        finish = "stop"
        completion_tokens = 0
        in_think = False
        try:
            async with self.http.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                json=payload,
                headers=self._headers,
                timeout=self.timeout,
            ) as resp:
                if resp.status_code != 200:
                    body = await resp.aread()
                    raise InfrastructureException(
                        openai_error_message(
                            resp.status_code, body.decode("utf-8", "replace"), self.model
                        )
                    )
                async for line in resp.aiter_lines():
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        break
                    try:
                        data = json.loads(chunk)
                    except ValueError:
                        continue
                    if data.get("usage"):
                        completion_tokens = int(data["usage"].get("completion_tokens") or 0)
                    for choice in data.get("choices") or []:
                        delta = str((choice.get("delta") or {}).get("content") or "")
                        # Reasoning-parser yo'q serverda <think> bloki matnda keladi
                        if "<think>" in delta:
                            in_think = True
                            delta = delta.split("<think>", 1)[0]
                        if in_think and "</think>" in delta:
                            in_think = False
                            delta = delta.split("</think>", 1)[1]
                        elif in_think:
                            delta = ""
                        if delta:
                            yield {"type": "delta", "text": delta}
                        if choice.get("finish_reason"):
                            finish = str(choice["finish_reason"])
        except httpx.HTTPError as exc:
            raise InfrastructureException(
                f"LLM connection error: {type(exc).__name__} {exc}".rstrip()
            ) from exc
        yield {"type": "done", "completion_tokens": completion_tokens, "finish_reason": finish}

    async def generate_json(
        self,
        prompt: str | list[dict[str, Any]],
        schema: dict[str, Any] | None = None,
        *,
        temperature: float | None = None,
        max_tokens: int,
        system_prompt: str | None = None,
        think: bool = False,
        timeout: float | None = None,
    ) -> CallResult:
        if isinstance(prompt, list):
            messages: list[dict[str, Any]] = list(prompt)
            if system_prompt:
                messages.insert(0, {"role": "system", "content": system_prompt})
        else:
            messages = self._build_messages(prompt, system_prompt)

        data = await self._chat(
            messages, temperature, max_tokens, think=think, schema=schema, timeout=timeout
        )
        text = _clean_text(self._message(data).get("content"))
        try:
            parsed: Any = json.loads(extract_json(text))
        except (json.JSONDecodeError, ValueError):
            parsed = {"raw": text}
        prompt_tokens, completion_tokens = self._usage(data)
        return CallResult(
            data=parsed,
            used_model=self.model,
            fallback_used=False,
            total_attempts=1,
            usage={"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
            model=self.model,
            model_chain=[self.model],
            attempts=[AttemptInfo(model=self.model, attempt=1, ok=True, status=200)],
        )

    async def context_window(self) -> int | None:
        """Serverdagi kontekst oynasi: /v1/models -> max_model_len.
        Javob keshlanadi; aniqlab bo'lmasa None."""
        now = time.monotonic()
        if self._ctx is not None and now - self._ctx_checked < self.CTX_CACHE_TTL:
            return self._ctx
        try:
            resp = await self.http.get(
                f"{self.base_url}/models", headers=self._headers, timeout=self.CTX_PROBE_TIMEOUT
            )
            if resp.status_code != 200:
                return self._ctx
            for m in resp.json().get("data") or []:
                if m.get("id") == self.model and m.get("max_model_len"):
                    if self._ctx != int(m["max_model_len"]):
                        logger.info("LLM modeli %d kontekst bilan ishlayapti", int(m["max_model_len"]))
                    self._ctx = int(m["max_model_len"])
                    self._ctx_checked = now
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            pass
        return self._ctx

    async def supports_vision(self) -> bool:
        return self.vision

    async def read_image(
        self,
        image_png: bytes,
        *,
        prompt: str,
        system_prompt: str | None = None,
        max_tokens: int,
        timeout: float | None = None,
    ) -> TextGenResult:
        url = "data:image/png;base64," + base64.b64encode(image_png).decode("ascii")
        messages: list[dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": url}},
                ],
            }
        )
        data = await self._chat(messages, 0.0, max_tokens, timeout=timeout)
        return self._result(data, max_tokens)

    async def ping(self) -> DiagnosticResponse:
        start = time.perf_counter()
        messages = self._build_messages(DIAGNOSTIC_PROMPT, DIAGNOSTIC_SYSTEM)
        try:
            data = await self._chat(messages, 0.0, 64)
        except InfrastructureException as exc:
            return DiagnosticResponse(
                ok=False,
                latency_ms=int((time.perf_counter() - start) * 1000),
                used_model=self.model,
                fallback_used=False,
                total_attempts=1,
                model_chain=[self.model],
                attempts=[AttemptInfo(model=self.model, attempt=1, ok=False, error_type=str(exc))],
                response=None,
            )
        text = _clean_text(self._message(data).get("content"))
        try:
            response_obj: dict[str, Any] | None = json.loads(extract_json(text))
        except (json.JSONDecodeError, ValueError):
            response_obj = {"raw": text}
        return DiagnosticResponse(
            ok=True,
            latency_ms=int((time.perf_counter() - start) * 1000),
            used_model=self.model,
            fallback_used=False,
            total_attempts=1,
            model_chain=[self.model],
            attempts=[AttemptInfo(model=self.model, attempt=1, ok=True, status=200)],
            response=response_obj,
        )
