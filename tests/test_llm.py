import json
from types import SimpleNamespace

import pytest

from legacy_lens.llm.budget import Budget, BudgetExceeded, Cap
from legacy_lens.llm.client import (
    AnthropicProvider, ModelClient, ModelRequest, ModelResponse, TransientProviderError,
    assistant_message, client_from_env)
from legacy_lens.llm.recording import RecordingMissing, request_key, save_recording

SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"


def budget(dollars=10.0):
    return Budget({SONNET: Cap(10**9, dollars), HAIKU: Cap(10**9, dollars)})


def req(text="hello", model=SONNET, max_tokens=1000):
    return ModelRequest(model=model, system="sys",
                        messages=[{"role": "user", "content": text}], max_tokens=max_tokens)


def answer(text="ok", stop_reason="end_turn", model=SONNET):
    return ModelResponse(text=text, input_tokens=10, output_tokens=5, stop_reason=stop_reason,
                         model=model)


class Scripted:
    """Returns or raises the scripted items in order and counts the calls."""

    def __init__(self, *items):
        self.items = list(items)
        self.calls = 0

    def complete(self, req):
        self.calls += 1
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class Explodes:
    def complete(self, req):
        raise AssertionError("replay must never call the provider")


def test_request_key_ignores_dict_order():
    a = ModelRequest(model=SONNET, system="s", messages=[{"role": "user", "content": "x"}],
                     tools=[{"name": "t", "description": "d", "input_schema": {"a": 1, "b": 2}}])
    b = ModelRequest(model=SONNET, system="s", messages=[{"content": "x", "role": "user"}],
                     tools=[{"input_schema": {"b": 2, "a": 1}, "description": "d", "name": "t"}])
    assert request_key(a) == request_key(b)


def test_request_key_covers_max_tokens_and_model():
    assert request_key(req(max_tokens=1000)) != request_key(req(max_tokens=2000))
    assert request_key(req(model=SONNET)) != request_key(req(model=HAIKU))


def test_replay_never_calls_the_provider(tmp_path):
    save_recording(tmp_path, "UtilAccounting", req(), answer("recorded"))
    client = ModelClient(Explodes(), "replay", tmp_path, "UtilAccounting", budget())
    assert client.complete(req()).text == "recorded"
    with pytest.raises(RecordingMissing) as missing:
        client.complete(req("never recorded"))
    assert missing.value.namespace == "UtilAccounting"
    assert missing.value.key == request_key(req("never recorded"))
    assert "UtilAccounting" in str(missing.value) and missing.value.key in str(missing.value)


def test_recordings_are_kept_per_model_and_namespace(tmp_path):
    path = save_recording(tmp_path, "UtilAccounting", req(), answer())
    assert path == tmp_path / SONNET / "UtilAccounting" / f"{request_key(req())}.json"
    assert not list(tmp_path.rglob("*.partial"))


def test_record_resumes(tmp_path):
    save_recording(tmp_path, "ns", req("old"), answer("from disk"))
    provider = Scripted(answer("bought"))
    client = ModelClient(provider, "record", tmp_path, "ns", budget())
    assert client.complete(req("old")).text == "from disk"
    assert provider.calls == 0
    assert client.complete(req("new")).text == "bought"
    assert provider.calls == 1
    replay = ModelClient(Explodes(), "replay", tmp_path, "ns", budget())
    assert replay.complete(req("new")).text == "bought"


def test_live_does_not_write(tmp_path):
    client = ModelClient(Scripted(answer()), "live", tmp_path, "ns", budget())
    client.complete(req())
    assert not list(tmp_path.rglob("*"))


def test_recording_has_no_key_or_headers(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    client = ModelClient(Scripted(answer()), "record", tmp_path, "ns", budget())
    client.complete(req())
    [path] = tmp_path.rglob("*.json")
    text = path.read_text(encoding="utf-8")
    assert "sk-test" not in text
    assert "x-api-key" not in text.lower() and "anthropic-version" not in text.lower()
    assert set(json.loads(text)) == {"key", "model", "response", "metadata"}


def test_recording_is_deterministic(tmp_path):
    a = save_recording(tmp_path / "a", "ns", req(), answer()).read_bytes()
    b = save_recording(tmp_path / "b", "ns", req(), answer()).read_bytes()
    assert a == b and a.endswith(b"}\n") and b"\r\n" not in a


def test_retries_transient_then_succeeds(tmp_path):
    waits = []
    provider = Scripted(TransientProviderError("429"), TransientProviderError("529"), answer())
    client = ModelClient(provider, "live", tmp_path, "ns", budget(), sleep=waits.append)
    assert client.complete(req()).text == "ok"
    assert waits == [5, 10]


def test_retry_after_wins(tmp_path):
    waits = []
    provider = Scripted(TransientProviderError("429", retry_after=30), answer())
    client = ModelClient(provider, "live", tmp_path, "ns", budget(), sleep=waits.append)
    client.complete(req())
    assert waits == [30]


def test_retries_give_up(tmp_path):
    waits = []
    provider = Scripted(*[TransientProviderError("500")] * 7)
    client = ModelClient(provider, "live", tmp_path, "ns", budget(), sleep=waits.append)
    with pytest.raises(TransientProviderError):
        client.complete(req())
    assert provider.calls == 7
    assert waits == [5, 10, 20, 40, 80, 160]


def test_refusal_is_returned_not_raised(tmp_path):
    client = ModelClient(Scripted(answer("", stop_reason="refusal")), "record", tmp_path,
                         "ns", budget())
    assert client.complete(req()).stop_reason == "refusal"
    replay = ModelClient(Explodes(), "replay", tmp_path, "ns", budget())
    assert replay.complete(req()).stop_reason == "refusal"


def test_budget_is_checked_before_replay(tmp_path):
    save_recording(tmp_path, "ns", req(), answer())
    tight = Budget({SONNET: Cap(10**9, 0.001)})  # 1000 output tokens could cost $0.01
    client = ModelClient(Explodes(), "replay", tmp_path, "ns", tight)
    with pytest.raises(BudgetExceeded):
        client.complete(req())


def test_replay_reports_the_recorded_cost(tmp_path):
    recorded = ModelClient(Scripted(answer(), answer("second")), "record", tmp_path, "ns",
                           budget())
    recorded.complete(req("a"))
    recorded.complete(req("b"))
    replayed = ModelClient(Explodes(), "replay", tmp_path, "ns", budget())
    replayed.complete(req("a"))
    replayed.complete(req("b"))
    assert replayed.budget.spent() == recorded.budget.spent()


def test_the_next_check_counts_the_last_prompt(tmp_path):
    big = ModelResponse(text="", input_tokens=400_000, output_tokens=0, model=SONNET)
    b = Budget({SONNET: Cap(10**9, 1.0)})
    client = ModelClient(Scripted(big), "live", tmp_path, "ns", b)
    client.complete(req(max_tokens=1000))  # $0.80 spent
    with pytest.raises(BudgetExceeded):  # 0.80 + 400K prompt (0.80) + output: over
        client.complete(req(max_tokens=1000))


def test_replay_needs_no_key(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("LENS_LLM_MODE", "replay")
    monkeypatch.setenv("LENS_RECORDINGS_DIR", str(tmp_path))
    client = client_from_env("ns", budget())
    assert client.mode == "replay" and client.recordings == tmp_path


def test_unknown_mode_is_refused(monkeypatch):
    monkeypatch.setenv("LENS_LLM_MODE", "repaly")
    with pytest.raises(ValueError, match="LENS_LLM_MODE"):
        client_from_env("ns", budget())


# The provider against a fake SDK client: what is sent, and how the reply is read.

class FakeMessages:
    def __init__(self, message):
        self.message = message
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return self.message


def fake_sdk(message):
    messages = FakeMessages(message)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def beta_message(content, model=SONNET, stop_reason="end_turn"):
    from anthropic.types.beta import BetaMessage

    return BetaMessage.model_validate({
        "id": "msg_1", "type": "message", "role": "assistant", "model": model,
        "content": content, "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 11, "output_tokens": 7,
                  "cache_creation_input_tokens": 3, "cache_read_input_tokens": 2},
    })


def test_sonnet_request_sends_fallbacks_thinking_and_cache():
    sdk, messages = fake_sdk(beta_message([{"type": "text", "text": "hi"}]))
    AnthropicProvider(client=sdk).complete(req())
    k = messages.kwargs
    assert k["model"] == SONNET and k["max_tokens"] == 1000
    assert k["thinking"] == {"type": "between_tools"}
    assert k["betas"] == ["server-side-fallback-2026-07-01"] and k["fallbacks"] == "default"
    assert k["cache_control"] == {"type": "ephemeral"}
    assert k["system"] == [{"type": "text", "text": "sys", "cache_control": {"type": "ephemeral"}}]
    assert "tool_choice" not in k and "tools" not in k


def test_haiku_request_has_no_fallbacks():
    sdk, messages = fake_sdk(beta_message([{"type": "text", "text": "hi"}], model=HAIKU))
    AnthropicProvider(client=sdk).complete(req(model=HAIKU))
    assert messages.kwargs["thinking"] == {"type": "disabled"}
    assert "fallbacks" not in messages.kwargs and "betas" not in messages.kwargs


def test_reply_is_read_with_usage_and_answering_model():
    sdk, _ = fake_sdk(beta_message([{"type": "text", "text": "a"}, {"type": "text", "text": "b"}],
                                   model="claude-sonnet-5", stop_reason="end_turn"))
    r = AnthropicProvider(client=sdk).complete(req())
    assert (r.text, r.model, r.stop_reason) == ("ab", "claude-sonnet-5", "end_turn")
    assert (r.input_tokens, r.output_tokens, r.cache_write_tokens, r.cache_read_tokens) == (11, 7, 3, 2)
    assert r.prompt_tokens == 16
    assert r.content is None  # plain text: rebuilt from text when sent back


def test_thinking_blocks_are_kept_to_send_back_unchanged():
    content = [{"type": "thinking", "thinking": "", "signature": "sig"},
               {"type": "text", "text": "done"}]
    sdk, _ = fake_sdk(beta_message(content))
    r = AnthropicProvider(client=sdk).complete(req())
    assert r.content == content
    assert assistant_message(r) == {"role": "assistant", "content": content}


def test_refusal_from_the_api_is_a_response():
    sdk, _ = fake_sdk(beta_message([], stop_reason="refusal"))
    r = AnthropicProvider(client=sdk).complete(req())
    assert r.stop_reason == "refusal" and r.text == ""


def test_api_errors_map_to_transient_or_raise():
    import anthropic
    import httpx2

    def status(code, headers=None):
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        response = httpx2.Response(code, headers=headers or {}, request=request)
        return anthropic.APIStatusError("boom", response=response, body=None)

    class Raises:
        def __init__(self, error):
            self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))
            self.error = error

        def create(self, **kwargs):
            raise self.error

    with pytest.raises(TransientProviderError) as limited:
        AnthropicProvider(client=Raises(status(429, {"retry-after": "12"}))).complete(req())
    assert limited.value.retry_after == 12
    with pytest.raises(TransientProviderError):
        AnthropicProvider(client=Raises(status(529))).complete(req())
    with pytest.raises(anthropic.APIStatusError):
        AnthropicProvider(client=Raises(status(400))).complete(req())
    conn = anthropic.APIConnectionError(
        request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    with pytest.raises(TransientProviderError):
        AnthropicProvider(client=Raises(conn)).complete(req())


def test_langsmith_wraps_the_sdk_only_when_tracing_is_on(monkeypatch):
    import anthropic

    from legacy_lens.llm.client import traced

    for var in ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING",
                "LANGCHAIN_TRACING_V2"):
        monkeypatch.delenv(var, raising=False)
    plain = anthropic.Anthropic(api_key="sk-test", max_retries=0)
    original = plain.beta.messages.create
    assert traced(plain).beta.messages.create == original
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    wrapped = traced(anthropic.Anthropic(api_key="sk-test", max_retries=0))
    assert wrapped.beta.messages.create != original
    assert getattr(wrapped.beta.messages.create, "__wrapped__", None) is not None
