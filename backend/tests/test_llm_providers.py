"""Provider adapters against a local HTTP server that speaks each wire format (no model, no network, no key)."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
from pydantic import BaseModel

from app.services.llm.errors import ProviderError
from app.services.llm.providers.gemini import GeminiProvider
from app.services.llm.providers.ollama import OllamaProvider
from app.services.llm.providers.openai_compat import LMStudioProvider
from app.services.llm.schema import inline_schema, normalise_number, numbers_in, to_gemini_schema
from app.services.llm.types import LLMRequest
from tests.llm_fakes import gemini_stream, ollama_stream, openai_stream, serve


class Answer(BaseModel):
    ok: bool
    items: list[str] = []


SCHEMA = inline_schema(Answer)


def req(**over: Any) -> LLMRequest:
    base: dict[str, Any] = {
        "agent_key": "inventory",
        "purpose": "reason",
        "system": "sys",
        "user": "usr",
        "schema": SCHEMA,
    }
    base.update(over)
    return LLMRequest(**base)


# ---------------------------------------------------------------------------------------------- Ollama
def test_ollama_streams_and_reports_latency_tokens_and_load_time() -> None:
    chunks: list[str] = []
    routes = {("POST", "/api/chat"): lambda body, _h: (200, ollama_stream('{"ok": true}'))}
    with serve(routes) as (url, seen):
        p = OllamaProvider(url, model="m", quality_model="q", num_ctx=2048, default_keep_alive="7m")
        result = p.generate("m", req(max_output_tokens=123), timeout_s=5, on_chunk=chunks.append)
    assert json.loads(result.text) == {"ok": True}
    assert "".join(chunks) == result.text and len(chunks) == 2  # streamed in pieces
    assert (result.prompt_tokens, result.completion_tokens) == (11, 7)
    assert result.ttft_ms is not None and result.total_ms >= result.ttft_ms
    assert result.load_ms == 2000  # cold-start time is reported
    sent = seen[0]["body"]
    assert sent["format"] == SCHEMA and sent["stream"] is True  # schema-constrained output
    assert sent["options"]["num_predict"] == 123 and sent["options"]["num_ctx"] == 2048
    assert sent["keep_alive"] == "7m"  # the idle-unload policy travels with every call
    assert [m["role"] for m in sent["messages"]] == ["system", "user"]


def test_ollama_discovers_models_and_never_assumes_one_is_installed() -> None:
    routes = {
        ("GET", "/api/tags"): lambda _b, _h: (
            200,
            [json.dumps({"models": [{"name": "gemma3:4b"}, {"name": "tiny:latest"}]})],
        )
    }
    with serve(routes) as (url, _seen):
        p = OllamaProvider(url, model="gemma3:4b", quality_model="llama3.1:8b")
        assert p.list_models() == ["gemma3:4b", "tiny:latest"]
        assert p.resolve_model("default") == "gemma3:4b"
        with pytest.raises(
            ProviderError
        ) as missing:  # the quality model is not installed: reported, never downloaded
            p.resolve_model("quality")
        assert missing.value.code == "model_not_installed"
        assert not any(call["path"].startswith("/api/pull") for call in _seen)


def test_ollama_keeps_a_single_model_resident() -> None:
    routes = {
        ("GET", "/api/ps"): lambda _b, _h: (
            200,
            [json.dumps({"models": [{"name": "gemma3:4b"}, {"name": "llama3.1:8b"}]})],
        ),
        ("POST", "/api/generate"): lambda _b, _h: (200, [json.dumps({"done": True})]),
    }
    with serve(routes) as (url, seen):
        OllamaProvider(url, model="gemma3:4b", quality_model="llama3.1:8b").prepare("gemma3:4b")
    unloads = [c["body"] for c in seen if c["path"] == "/api/generate"]
    assert unloads == [
        {"model": "llama3.1:8b", "keep_alive": 0}
    ]  # the other model was evicted, the wanted one kept


def test_ollama_error_mapping_has_no_url_or_internals() -> None:
    cases = {
        429: ("rate_limited", True),
        503: ("provider_error", True),
        404: ("provider_not_found", False),
        400: ("provider_rejected", False),
    }
    for status, (code, retryable) in cases.items():
        routes: dict[tuple[str, str], Any] = {
            ("POST", "/api/chat"): lambda _b, _h, s=status: (s, ["{}"])
        }
        with serve(routes) as (url, _seen), pytest.raises(ProviderError) as err:
            OllamaProvider(url, model="m", quality_model="q").generate("m", req(), timeout_s=5)
        assert (err.value.code, err.value.retryable) == (code, retryable)
        assert "127.0.0.1" not in str(err.value) + err.value.detail


def test_unreachable_server_is_a_retryable_provider_error() -> None:
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]  # a port nobody listens on (closed again below)
    with pytest.raises(ProviderError) as err:
        OllamaProvider(f"http://127.0.0.1:{port}", model="m", quality_model="q").generate(
            "m", req(), timeout_s=5
        )
    assert err.value.code == "provider_unreachable" and err.value.retryable


def test_total_deadline_is_enforced_even_while_the_server_keeps_talking() -> None:
    def slow(_b: Any, _h: Any) -> tuple[int, list[str]]:
        return 200, [json.dumps({"message": {"content": "x"}, "done": False})] * 50 + [
            json.dumps({"done": True})
        ]

    with serve({("POST", "/api/chat"): slow}) as (url, _s):
        p = OllamaProvider(url, model="m", quality_model="q")
        started = time.monotonic()
        # a zero-ish deadline: the first line already exceeds it
        with pytest.raises(ProviderError) as err:
            p.generate("m", req(), timeout_s=0.0)
    assert err.value.code == "provider_timeout" and time.monotonic() - started < 5


# ---------------------------------------------------------------------------------------------- Gemini (mock only)
def test_gemini_adapter_with_a_mocked_server_sends_the_key_only_in_a_header() -> None:
    key = "test-key-not-real-0123456789"
    routes = {
        ("POST", "/v1beta/models/flash-x:streamGenerateContent"): lambda _b, _h: (
            200,
            gemini_stream('{"ok": true}'),
        )
    }
    with serve(routes) as (url, seen):
        p = GeminiProvider(key, model="flash-x", base_url=url)
        result = p.generate("flash-x", req(system="S", user="U", max_output_tokens=77), timeout_s=5)
    assert json.loads(result.text) == {"ok": True} and (
        result.prompt_tokens,
        result.completion_tokens,
    ) == (21, 9)
    call = seen[0]
    assert call["headers"]["x-goog-api-key"] == key
    assert key not in call["path"] and key not in json.dumps(
        call["body"]
    )  # never in the URL or the payload
    cfg = call["body"]["generationConfig"]
    assert cfg["responseMimeType"] == "application/json" and cfg["maxOutputTokens"] == 77
    assert call["body"]["systemInstruction"]["parts"][0]["text"] == "S"


def test_gemini_errors_never_contain_the_key() -> None:
    key = "test-key-not-real-0123456789"
    routes = {("POST", "/v1beta/models/m:streamGenerateContent"): lambda _b, _h: (401, ["{}"])}
    with serve(routes) as (url, _s), pytest.raises(ProviderError) as err:
        GeminiProvider(key, model="m", base_url=url).generate("m", req(), timeout_s=5)
    assert err.value.code == "provider_auth_failed" and not err.value.retryable
    assert key not in str(err.value) + err.value.detail + repr(err.value)


def test_gemini_without_a_key_is_not_configured_and_cannot_call() -> None:
    p = GeminiProvider(None, model="m")
    assert not p.is_configured() and p.list_models() == []
    with pytest.raises(ProviderError):
        p.generate("m", req(), timeout_s=1)
    assert not GeminiProvider(
        "k", model=""
    ).is_configured()  # a model id must be configured, not assumed
    with pytest.raises(ProviderError):
        GeminiProvider("k", model="").resolve_model("default")


def test_gemini_schema_is_reduced_to_what_the_api_accepts() -> None:
    class Inner(BaseModel):
        note: str | None = None
        n: int

    class Outer(BaseModel):
        rows: list[Inner]
        label: str

    flat = inline_schema(Outer)
    assert "$defs" not in json.dumps(flat) and "$ref" not in json.dumps(flat)
    g = to_gemini_schema(flat)
    assert "additionalProperties" not in json.dumps(g) and "anyOf" not in json.dumps(g)
    assert g["properties"]["rows"]["items"]["properties"]["note"]["nullable"] is True


# ---------------------------------------------------------------------------------------------- LM Studio (mock only)
def test_lmstudio_adapter_discovers_a_model_and_streams_openai_format() -> None:
    routes = {
        ("GET", "/v1/models"): lambda _b, _h: (
            200,
            [json.dumps({"data": [{"id": "loaded-model"}]})],
        ),
        ("POST", "/v1/chat/completions"): lambda _b, _h: (200, openai_stream('{"ok": true}')),
    }
    with serve(routes) as (url, seen):
        p = LMStudioProvider(url + "/v1")
        model = p.resolve_model("default")  # discovered, not assumed
        result = p.generate(model, req(), timeout_s=5)
    assert model == "loaded-model" and json.loads(result.text) == {"ok": True}
    assert (result.prompt_tokens, result.completion_tokens) == (31, 5)
    body = [c for c in seen if c["path"].endswith("/chat/completions")][0]["body"]
    assert body["response_format"]["type"] == "json_schema" and body["stream"] is True


def test_lmstudio_with_no_loaded_model_reports_it() -> None:
    routes = {("GET", "/v1/models"): lambda _b, _h: (200, [json.dumps({"data": []})])}
    with serve(routes) as (url, _s), pytest.raises(ProviderError) as err:
        LMStudioProvider(url + "/v1").resolve_model("default")
    assert err.value.code == "model_not_installed"
    assert not LMStudioProvider("").is_configured()


# ---------------------------------------------------------------------------------------------- helpers
def test_numbers_are_compared_by_value_not_formatting() -> None:
    assert (
        normalise_number("8.000") == "8"
        and normalise_number("12,50") == "12.5"
        and normalise_number("0") == "0"
    )
    assert numbers_in("stock 8.000 of 10, 2026-11-20") == {"8", "10", "2026", "11", "20"}


# ------------------------------------------------------------------------- Gemini: streaming vs plain, failure modes
KEY = "test-key-not-real-0123456789"
STREAM = ("POST", "/v1beta/models/m:streamGenerateContent")
PLAIN = ("POST", "/v1beta/models/m:generateContent")


def plain_ok(text: str = '{"ok": true}') -> Any:
    body = {
        "candidates": [{"content": {"parts": [{"text": text}]}}],
        "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 3},
    }
    return lambda _b, _h: (200, [json.dumps(body)])


def status_route(status: int) -> Any:
    return lambda _b, _h: (status, ["{}"])


def paths(seen: list[dict[str, Any]]) -> list[str]:
    return [str(c["path"]).split("?")[0].rsplit(":", 1)[-1] for c in seen]


def test_gemini_falls_back_once_to_the_plain_call_when_the_stream_method_is_unavailable() -> None:
    chunks: list[str] = []
    with serve({PLAIN: plain_ok()}) as (url, seen):  # no stream route: the server answers 404
        p = GeminiProvider(KEY, model="m", base_url=url)
        first = p.generate("m", req(), timeout_s=5, on_chunk=chunks.append)
        second = p.generate("m", req(), timeout_s=5)
    assert json.loads(first.text) == {"ok": True} and (
        first.prompt_tokens,
        first.completion_tokens,
    ) == (5, 3)
    assert chunks == ['{"ok": true}']  # the callback still receives the text, as one piece
    assert json.loads(second.text) == {"ok": True}
    # the refusal is remembered: one failed stream attempt in total, never repeated
    assert paths(seen) == ["streamGenerateContent", "generateContent", "generateContent"]


def test_gemini_streaming_can_be_switched_off() -> None:
    with serve({PLAIN: plain_ok()}) as (url, seen):
        GeminiProvider(KEY, model="m", base_url=url, streaming=False).generate(
            "m", req(), timeout_s=5
        )
    assert paths(seen) == ["generateContent"]


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [(429, "rate_limited", True), (503, "provider_error", True), (500, "provider_error", True)],
)
def test_overload_and_server_errors_never_trigger_a_second_call(
    status: int, code: str, retryable: bool
) -> None:
    routes = {STREAM: lambda _b, _h: (status, ["{}"]), PLAIN: plain_ok()}
    with serve(routes) as (url, seen), pytest.raises(ProviderError) as err:
        GeminiProvider(KEY, model="m", base_url=url).generate("m", req(), timeout_s=5)
    assert (err.value.code, err.value.retryable) == (code, retryable)
    assert paths(seen) == ["streamGenerateContent"]  # an overloaded provider is not hit twice


def test_plain_call_error_mapping_and_no_key_in_errors() -> None:
    for status, code in (
        (429, "rate_limited"),
        (503, "provider_error"),
        (401, "provider_auth_failed"),
    ):
        routes = {PLAIN: status_route(status)}
        with serve(routes) as (url, _s), pytest.raises(ProviderError) as err:
            GeminiProvider(KEY, model="m", base_url=url, streaming=False).generate(
                "m", req(), timeout_s=5
            )
        assert err.value.code == code
        assert KEY not in str(err.value) + err.value.detail + repr(err.value)


@pytest.mark.parametrize(
    "body",
    ["not json", "[]", "{}", '{"candidates": []}', '{"candidates": [{"finishReason": "SAFETY"}]}'],
)
def test_malformed_or_empty_plain_responses_are_retryable_bad_responses(body: str) -> None:
    with (
        serve({PLAIN: lambda _b, _h: (200, [body])}) as (url, _s),
        pytest.raises(ProviderError) as err,
    ):
        GeminiProvider(KEY, model="m", base_url=url, streaming=False).generate(
            "m", req(), timeout_s=5
        )
    assert err.value.code == "provider_bad_response" and err.value.retryable


def test_a_malformed_stream_chunk_is_a_bad_response_and_does_not_fall_back() -> None:
    routes = {STREAM: lambda _b, _h: (200, ["data: {broken"]), PLAIN: plain_ok()}
    with serve(routes) as (url, seen), pytest.raises(ProviderError) as err:
        GeminiProvider(KEY, model="m", base_url=url).generate("m", req(), timeout_s=5)
    assert err.value.code == "provider_bad_response"
    assert paths(seen) == ["streamGenerateContent"]


def test_plain_call_timeout_is_a_retryable_timeout() -> None:
    def slow(_b: Any, _h: Any) -> tuple[int, list[str]]:
        time.sleep(1.5)
        return 200, ["{}"]

    with serve({PLAIN: slow}) as (url, _s), pytest.raises(ProviderError) as err:
        GeminiProvider(KEY, model="m", base_url=url, streaming=False).generate(
            "m", req(), timeout_s=1
        )
    assert err.value.code == "provider_timeout" and err.value.retryable
