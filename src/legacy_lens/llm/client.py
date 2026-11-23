"""Model client with record, replay and live modes (ported from LedgerAgent).

Messages are plain JSON-serialisable dicts in the Anthropic content-block shape and tools
are ``{name, description, input_schema}``. The provider converts to and from the SDK, so
no SDK object enters a message and request keys stay stable across record and replay.

Every request is checked against the budget before it is sent, in replay too, so a
replay stops where the recorded run stopped and reports the same cost.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal, Protocol

from legacy_lens.llm.budget import Budget
from legacy_lens.llm.recording import load_recording, recording_exists, save_recording

DEFAULT_MODEL = "claude-sonnet-5-5"
API_MAX_RETRIES = 6  # seven attempts, about five minutes of backoff in all
BACKOFF_BASE_SECONDS = 5.0
MAX_RETRY_WAIT_SECONDS = 600.0
DEFAULT_MAX_TOKENS = 16000  # non-streaming: stays under the SDK's request-time limit
# The lowest thinking setting each model accepts; each refuses the other's spelling.
# Sonnet's between_tools still returns notes between tool calls as thinking blocks,
# which go back unchanged.
THINKING_BY_MODEL = {
    "claude-haiku-5-5": {"type": "disabled"},  # accepted at the default effort, medium
    "claude-sonnet-5-5": {"type": "between_tools"},
}
# Server-side refusal fallback, as Anthropic recommends for Sonnet 5.5. Haiku 5.5 has
# none: there a decline stays a decline. Neither is part of ModelRequest, so recordings
# keep their keys.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACKS_BY_MODEL = {"claude-sonnet-5-5": "default"}
CACHE = {"type": "ephemeral"}  # 5 minutes: a run's calls are seconds to minutes apart

Mode = Literal["replay", "record", "live"]
MODES = ("replay", "record", "live")


def model_from_env() -> str:
    """LENS_MODEL, or the default. Recordings are kept per model."""
    model = os.environ.get("LENS_MODEL") or DEFAULT_MODEL
    if model not in THINKING_BY_MODEL:
        raise ValueError(f"unknown LENS_MODEL {model!r}; use one of {sorted(THINKING_BY_MODEL)}")
    return model


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ModelRequest:
    model: str
    system: str
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]] = field(default_factory=list)
    max_tokens: int = DEFAULT_MAX_TOKENS


@dataclass
class ModelResponse:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0  # the uncached remainder of the prompt
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    stop_reason: str | None = None  # "refusal" and "max_tokens" are returned, not raised
    model: str = ""  # the model that answered, which a fallback can change
    # The reply's blocks exactly as sent, kept only when it has thinking or fallback
    # blocks, which must go back unchanged and in place. None rebuilds the message.
    content: list[dict[str, Any]] | None = None

    @property
    def prompt_tokens(self) -> int:
        return self.input_tokens + self.cache_write_tokens + self.cache_read_tokens


class TransientProviderError(Exception):
    """Rate limit, server or connection failure worth retrying. ``retry_after`` is the
    wait in seconds the server asked for, if it asked."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class Provider(Protocol):
    def complete(self, req: ModelRequest) -> ModelResponse: ...


def assistant_message(resp: ModelResponse) -> dict[str, Any]:
    """The neutral-format assistant message for a response, to append to history."""
    if resp.content is not None:
        return {"role": "assistant", "content": list(resp.content)}
    content: list[dict[str, Any]] = []
    if resp.text:
        content.append({"type": "text", "text": resp.text})
    for call in resp.tool_calls:
        content.append({"type": "tool_use", "id": call.id, "name": call.name,
                        "input": call.arguments})
    return {"role": "assistant", "content": content}


def _retry_after(headers: Any) -> float | None:
    """The retry-after header in seconds. The HTTP-date form is not used by this API and
    falls back to the normal backoff."""
    try:
        return float(headers.get("retry-after"))
    except (TypeError, ValueError):
        return None


_KEEP_CONTENT = ("thinking", "redacted_thinking", "fallback")


def traced(client: Any) -> Any:
    """The SDK client wrapped for LangSmith when tracing is on (LANGSMITH_TRACING=true and
    LANGSMITH_API_KEY set in the environment), else unchanged. A trace holds the request's
    arguments and the reply, prompts included, but no HTTP headers, so never the API key.
    Replayed calls never reach the SDK and are not traced here."""
    from langsmith.utils import tracing_is_enabled

    if not tracing_is_enabled():
        return client
    from langsmith.wrappers import wrap_anthropic

    return wrap_anthropic(client, chat_name="anthropic")


class AnthropicProvider:
    """Calls the Messages API. Construction needs credentials; replay never builds one.
    ``client`` is for tests: anything with ``beta.messages.create``."""

    def __init__(self, client: Any = None):
        import anthropic  # lazy: replay must work without a key or a client

        self._anthropic = anthropic
        # Retries are owned by ModelClient, so the SDK's own are off. The key comes from
        # the environment (ANTHROPIC_API_KEY) and is never passed through this code.
        self._client = client if client is not None else traced(
            anthropic.Anthropic(max_retries=0))

    def complete(self, req: ModelRequest) -> ModelResponse:
        a = self._anthropic
        if req.model not in THINKING_BY_MODEL:
            raise ValueError(f"no thinking setting for model {req.model!r}")
        kwargs: dict[str, Any] = {}
        if req.tools:
            kwargs["tools"] = req.tools
        if req.model in FALLBACKS_BY_MODEL:
            kwargs["betas"] = [FALLBACK_BETA]
            kwargs["fallbacks"] = FALLBACKS_BY_MODEL[req.model]
        try:
            msg = self._client.beta.messages.create(
                model=req.model,
                max_tokens=req.max_tokens,
                # One breakpoint caches tools and system, which render first; the
                # top-level marker caches the conversation so far, moving with each turn.
                system=[{"type": "text", "text": req.system, "cache_control": CACHE}],
                messages=req.messages,
                thinking=THINKING_BY_MODEL[req.model],
                cache_control=CACHE,
                **kwargs,
            )
        except a.APIConnectionError as e:  # includes timeouts
            raise TransientProviderError(str(e)) from e
        except a.APIStatusError as e:
            if e.status_code == 429 or e.status_code >= 500:
                raise TransientProviderError(
                    str(e), retry_after=_retry_after(e.response.headers)) from e
            raise
        return _response_from_message(msg)


def _response_from_message(msg: Any) -> ModelResponse:
    text = "".join(b.text for b in msg.content if b.type == "text")
    calls = [ToolCall(id=b.id, name=b.name, arguments=dict(b.input))
             for b in msg.content if b.type == "tool_use"]
    keep = any(b.type in _KEEP_CONTENT for b in msg.content)
    return ModelResponse(
        text=text,
        tool_calls=calls,
        input_tokens=msg.usage.input_tokens,
        output_tokens=msg.usage.output_tokens,
        cache_write_tokens=msg.usage.cache_creation_input_tokens or 0,
        cache_read_tokens=msg.usage.cache_read_input_tokens or 0,
        stop_reason=msg.stop_reason,
        model=msg.model,
        content=[b.model_dump(mode="json", by_alias=True, exclude_none=True)
                 for b in msg.content] if keep else None,
    )


class _NoProvider:
    def complete(self, req: ModelRequest) -> ModelResponse:
        raise RuntimeError("no provider configured; this client can only replay")


class ModelClient:
    def __init__(self, provider: Provider, mode: Mode, recordings: Path, namespace: str,
                 budget: Budget, sleep: Callable[[float], None] = time.sleep):
        if mode not in MODES:
            raise ValueError(f"unknown LLM mode {mode!r}; use replay, record or live")
        self.provider = provider
        self.mode = mode
        self.recordings = Path(recordings)
        self.namespace = namespace
        self.budget = budget
        self._sleep = sleep
        # The last prompt's size: a lower bound for the next prompt in this namespace.
        self._last_prompt_tokens: int | None = None

    def complete(self, req: ModelRequest) -> ModelResponse:
        self.budget.check(req, self._last_prompt_tokens)
        reuse = self.mode == "replay" or (
            self.mode == "record" and recording_exists(self.recordings, self.namespace, req))
        if reuse:  # record mode resumes: what is already paid for is not bought again
            resp = _response_from_dict(load_recording(self.recordings, self.namespace, req))
        else:
            resp = self._call_with_retry(req)
            if self.mode == "record":
                save_recording(self.recordings, self.namespace, req, resp)
        self.budget.add(req.model, resp)
        self._last_prompt_tokens = resp.prompt_tokens
        return resp

    def _call_with_retry(self, req: ModelRequest) -> ModelResponse:
        for attempt in range(API_MAX_RETRIES + 1):
            try:
                return self.provider.complete(req)
            except TransientProviderError as e:
                if attempt == API_MAX_RETRIES:
                    raise
                wait = max(BACKOFF_BASE_SECONDS * 2**attempt, e.retry_after or 0)
                self._sleep(min(wait, MAX_RETRY_WAIT_SECONDS))
        raise AssertionError("unreachable")


def _response_from_dict(d: dict[str, Any]) -> ModelResponse:
    return ModelResponse(
        text=d["text"],
        tool_calls=[ToolCall(**c) for c in d["tool_calls"]],
        input_tokens=d["input_tokens"],
        output_tokens=d["output_tokens"],
        cache_write_tokens=d["cache_write_tokens"],
        cache_read_tokens=d["cache_read_tokens"],
        stop_reason=d["stop_reason"],
        model=d["model"],
        content=d.get("content"),
    )


def recordings_dir() -> Path:
    env = os.environ.get("LENS_RECORDINGS_DIR")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[3] / "recordings"


def client_from_env(namespace: str, budget: Budget) -> ModelClient:
    mode = os.environ.get("LENS_LLM_MODE", "replay")
    if mode not in MODES:
        raise ValueError(f"unknown LENS_LLM_MODE {mode!r}; use replay, record or live")
    provider: Provider = _NoProvider() if mode == "replay" else AnthropicProvider()
    return ModelClient(provider, mode, recordings_dir(), namespace, budget)  # type: ignore[arg-type]
