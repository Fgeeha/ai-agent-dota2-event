"""LLM backends for the agent loop.

Each provider runs the same tool-calling loop in its own wire format:
  model answers -> we execute requested tools -> send results back -> repeat,
until the `dispatch` callback reports that the final tool was called.
"""

import base64
import json
import logging
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

import anthropic

logger = logging.getLogger(__name__)

MAX_STEPS = 6
MAX_ANSWER = 700  # tokens; the longest shop takes about 300
MAX_THINKING = 8000  # the same for models that reason before answering
LOCAL_TIMEOUT = 300  # first request loads the model into VRAM, can be slow

# (tool name, arguments) -> (json-serialisable result, loop finished?)
Dispatch = Callable[[str, dict], tuple[object, bool]]


class AgentError(Exception):
    """Human-readable failure (shown in the UI as is)."""


class BadRequest(AgentError):
    """The server rejected the request itself, e.g. a parameter it does not support."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict


def _b64(jpeg: bytes) -> str:
    return base64.standard_b64encode(jpeg).decode()


class OpenAICompatProvider:
    """Ollama, LM Studio, llama.cpp server, vLLM — anything speaking /v1/chat/completions."""

    def __init__(self, base_url: str, model: str, api_key: str = "") -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key or "local"  # Ollama requires the header but ignores it

    def _request(self, path: str, body: dict | None = None, timeout: float = LOCAL_TIMEOUT):
        req = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            if e.code == 404:
                raise AgentError(f"Модель «{self.model}» не найдена. Для Ollama: "
                                 f"ollama pull {self.model}") from e
            error = BadRequest if e.code in (400, 422) else AgentError
            raise error(f"Сервер модели ответил {e.code}: {detail}") from e
        except (urllib.error.URLError, TimeoutError) as e:
            raise AgentError(f"Нет связи с {self.base_url} ({e}). Запущен ли Ollama?") from e

    def list_models(self) -> list[str]:
        return [m["id"] for m in self._request("/models", timeout=5).get("data", [])]

    def run(self, system: str, text: str, jpeg: bytes, tools: list[Tool],
            dispatch: Dispatch) -> str:
        messages: list[dict] = [
            {"role": "system", "content": system},
            {"role": "user", "content": [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_b64(jpeg)}"}},
            ]},
        ]
        specs = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                   "parameters": t.schema}} for t in tools]
        text_out = ""
        retried, limit = False, MAX_ANSWER
        penalty = {"frequency_penalty": 0.3}
        for _ in range(MAX_STEPS):
            # Small models sometimes repeat one list item forever. The penalty prevents most of
            # that; the limit turns the rest into a short failure, which is worth another try.
            body = {"model": self.model, "messages": messages, "tools": specs,
                    "temperature": 0.2, "max_tokens": limit, "stream": False}
            try:
                resp = self._request("/chat/completions", body | penalty)
            except BadRequest:
                if not penalty:
                    raise
                penalty = {}  # some cloud models reject it
                resp = self._request("/chat/completions", body)
            choice = resp["choices"][0]
            msg = choice["message"]
            if choice.get("finish_reason") == "length":
                if retried:
                    return text_out  # half an answer must not be taken for an empty screen
                retried = True
                if (msg.get("reasoning") or msg.get("reasoning_content")
                        or "<think>" in (msg.get("content") or "")):
                    limit = MAX_THINKING  # it was still thinking, not looping
                continue
            messages.append(msg)
            text_out = msg.get("content") or text_out
            calls = msg.get("tool_calls") or []
            if not calls:
                return text_out
            finished = False
            for call in calls:
                fn = call["function"]
                args = fn.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args or "{}")
                    except ValueError:
                        args = {}
                result, done = dispatch(fn["name"], args)
                finished = finished or done
                messages.append({"role": "tool", "tool_call_id": call.get("id", fn["name"]),
                                 "content": json.dumps(result, ensure_ascii=False)})
            if finished:
                return text_out
        return text_out


class AnthropicProvider:
    """Claude via the official SDK (Messages API + client-side tools)."""

    FALLBACK_BETA = "server-side-fallback-2026-07-01"

    def __init__(self, model: str, api_key: str = "") -> None:
        self.model = model
        self.client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()

    def list_models(self) -> list[str]:
        try:
            return [m.id for m in self.client.models.list(limit=50)]
        except TypeError as e:  # SDK raises this when no credentials are configured
            raise AgentError("Нет API-ключа Anthropic.") from e
        except anthropic.APIError as e:
            raise AgentError(f"Anthropic API: {e}") from e

    def run(self, system: str, text: str, jpeg: bytes, tools: list[Tool],
            dispatch: Dispatch) -> str:
        messages: list[dict] = [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": _b64(jpeg)}},
            {"type": "text", "text": text},
        ]}]
        specs = [{"name": t.name, "description": t.description, "input_schema": t.schema}
                 for t in tools]
        text_out = ""
        for _ in range(MAX_STEPS):
            try:
                resp = self.client.beta.messages.create(
                    model=self.model, max_tokens=16000, system=system, tools=specs,
                    messages=messages, output_config={"effort": "low"},
                    betas=[self.FALLBACK_BETA], fallbacks="default",
                )
            except TypeError as e:
                raise AgentError("Нет API-ключа Anthropic: укажите его в настройках.") from e
            except anthropic.AuthenticationError as e:
                raise AgentError("API-ключ Anthropic не принят.") from e
            except anthropic.RateLimitError as e:
                raise AgentError("Лимит запросов Anthropic, повторите позже.") from e
            except anthropic.APIConnectionError as e:
                raise AgentError("Нет связи с Anthropic API.") from e
            except anthropic.APIStatusError as e:
                raise AgentError(f"Anthropic API ответил {e.status_code}.") from e
            if resp.stop_reason == "refusal":
                raise AgentError("Модель отказалась отвечать на этот запрос.")
            # Keep the assistant turn verbatim (thinking blocks must be passed back as is).
            messages.append({"role": "assistant", "content": resp.content})
            text_out = "".join(b.text for b in resp.content if b.type == "text") or text_out
            calls = [b for b in resp.content if b.type == "tool_use"]
            if not calls:
                return text_out
            results, finished = [], False
            for call in calls:
                result, done = dispatch(call.name, dict(call.input))
                finished = finished or done
                results.append({"type": "tool_result", "tool_use_id": call.id,
                                "content": json.dumps(result, ensure_ascii=False)})
            # All results of one turn go back in a single user message.
            messages.append({"role": "user", "content": results})
            if finished:
                return text_out
        return text_out
