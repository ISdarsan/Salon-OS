"""Gateway behaviour with scripted providers: routing, privacy, timeouts, retries, fallback, validation, limits."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import BaseModel

from app.services.llm.errors import (
    LLMBlockedError,
    LLMDisabledError,
    LLMInvalidOutputError,
    LLMUnavailableError,
    ProviderError,
)
from app.services.llm.schema import inline_schema
from app.services.llm.types import LLMRequest
from tests.llm_fakes import FakeProvider, make_gateway


class Out(BaseModel):
    ok: bool
    n: int = 0


def req(**over: Any) -> LLMRequest:
    base: dict[str, Any] = {
        "agent_key": "inventory",
        "purpose": "reason",
        "system": "s",
        "user": "u",
        "schema": inline_schema(Out),
    }
    base.update(over)
    return LLMRequest(**base)


GOOD = {"ok": True, "n": 3}


def test_a_valid_answer_is_parsed_and_metered() -> None:
    local = FakeProvider("ollama", responder=lambda _r: GOOD)
    result = make_gateway({"ollama": local}).complete(req(), Out)
    assert result.parsed == Out(ok=True, n=3) and (result.provider, result.model, result.tier) == (
        "ollama",
        "fake-default",
        "default",
    )
    (attempt,) = result.attempts
    assert (
        attempt.outcome == "succeeded"
        and attempt.external is False
        and attempt.total_ms == 10
        and attempt.cost_micro_usd is None
    )


def test_agent_routes_choose_provider_and_tier_per_agent() -> None:
    a, b = (
        FakeProvider("ollama", responder=lambda _r: GOOD),
        FakeProvider("lmstudio", responder=lambda _r: GOOD),
    )
    gw = make_gateway(
        {"ollama": a, "lmstudio": b},
        llm_agent_routes={
            "orchestrator": {"tier": "quality"},
            "inventory": {"provider": "lmstudio"},
        },
    )
    assert gw.complete(req(agent_key="inventory"), Out).provider == "lmstudio"
    r = gw.complete(req(agent_key="orchestrator"), Out)
    assert (r.provider, r.tier, r.model) == ("ollama", "quality", "fake-quality")
    assert gw.complete(req(agent_key="quality"), Out).tier == "default"


def test_transient_failures_are_retried_a_bounded_number_of_times_with_backoff() -> None:
    calls = {"n": 0}

    def flaky(_r: LLMRequest) -> Any:
        calls["n"] += 1
        return ProviderError("provider_timeout", retryable=True) if calls["n"] < 2 else GOOD

    sleeps: list[float] = []
    result = make_gateway(
        {"ollama": FakeProvider(responder=flaky)}, sleeps=sleeps, llm_max_retries=1
    ).complete(req(), Out)
    assert [a.outcome for a in result.attempts] == ["timeout", "succeeded"] and sleeps == [0.5]

    always = FakeProvider(responder=lambda _r: ProviderError("provider_timeout", retryable=True))
    with pytest.raises(LLMUnavailableError) as err:
        make_gateway({"ollama": always}, llm_max_retries=1).complete(req(), Out)
    assert len(always.calls) == 2  # one try + one retry, then stop
    assert [a.outcome for a in err.value.attempts] == ["timeout", "timeout"]


def test_a_permanent_error_is_not_retried() -> None:
    p = FakeProvider(responder=lambda _r: ProviderError("provider_auth_failed"))
    with pytest.raises(LLMUnavailableError):
        make_gateway({"ollama": p}, llm_max_retries=3).complete(req(), Out)
    assert len(p.calls) == 1


def test_fallback_goes_to_the_next_provider_and_records_where_it_came_from() -> None:
    down = FakeProvider(
        "ollama", responder=lambda _r: ProviderError("provider_unreachable", retryable=True)
    )
    up = FakeProvider("lmstudio", responder=lambda _r: GOOD)
    result = make_gateway(
        {"ollama": down, "lmstudio": up}, llm_fallback_providers="lmstudio", llm_max_retries=0
    ).complete(req(), Out)
    assert result.provider == "lmstudio"
    assert [(a.provider, a.outcome, a.fallback_from) for a in result.attempts] == [
        ("ollama", "unreachable", None),
        ("lmstudio", "succeeded", "ollama"),
    ]


def test_invalid_output_gets_one_repair_attempt_then_succeeds_or_fails() -> None:
    answers: Iterator[Any] = iter(["not json at all", GOOD])
    p = FakeProvider(responder=lambda _r: next(answers))
    result = make_gateway({"ollama": p}).complete(req(), Out)
    assert [a.outcome for a in result.attempts] == ["invalid_output", "succeeded"]
    assert (
        "not valid for the required JSON schema" in p.calls[1].user
    )  # the repair prompt names the problem

    bad = FakeProvider(responder=lambda _r: {"ok": "maybe"})
    with pytest.raises(LLMInvalidOutputError) as err:
        make_gateway({"ollama": bad}).complete(req(), Out)
    assert len(bad.calls) == 2 and [a.outcome for a in err.value.attempts] == ["invalid_output"] * 2


def test_wrong_types_extra_fields_and_missing_fields_are_all_rejected() -> None:
    payloads: list[Any] = [
        {"n": 1},
        {"ok": True, "n": "x"},
        [],
        "plain text",
        {"ok": True, "extra": 1, "n": "NaN"},
    ]
    for payload in payloads:
        provider = FakeProvider(responder=lambda _r, p=payload: p)  # type: ignore[misc]
        with pytest.raises(LLMInvalidOutputError):
            make_gateway({"ollama": provider}).complete(req(), Out)


def test_the_kill_switch_and_the_enabled_flag_stop_everything_before_any_call() -> None:
    p = FakeProvider(responder=lambda _r: GOOD)
    with pytest.raises(LLMDisabledError):
        make_gateway({"ollama": p}, kill_switch=True).complete(req(), Out)
    with pytest.raises(LLMDisabledError):
        make_gateway({"ollama": p}, llm_enabled=False).complete(req(), Out)
    assert p.calls == []


def test_a_hosted_provider_receives_nothing_unless_external_use_is_enabled() -> None:
    hosted = FakeProvider("gemini", external=True, responder=lambda _r: GOOD)
    gw = make_gateway({"gemini": hosted}, llm_primary_provider="gemini")
    with pytest.raises(LLMBlockedError):
        gw.complete(req(sensitivity="none"), Out)
    assert hosted.calls == []


def test_customer_and_personal_data_never_goes_to_a_hosted_provider_by_default() -> None:
    hosted = FakeProvider("gemini", external=True, responder=lambda _r: GOOD)
    gw = make_gateway({"gemini": hosted}, llm_primary_provider="gemini", llm_external_enabled=True)
    assert (
        gw.complete(req(sensitivity="none"), Out).provider == "gemini"
    )  # synthetic / non-personal is allowed
    for level in ("personal", "customer"):
        with pytest.raises(LLMBlockedError):
            gw.complete(req(sensitivity=level), Out)
    assert len(hosted.calls) == 1
    opened = make_gateway(
        {"gemini": hosted},
        llm_primary_provider="gemini",
        llm_external_enabled=True,
        llm_allow_customer_data_external=True,
    )
    assert (
        opened.complete(req(sensitivity="customer"), Out).provider == "gemini"
    )  # only after the explicit decision


def test_local_fallback_still_works_when_the_hosted_provider_is_blocked_for_customer_data() -> None:
    hosted = FakeProvider("gemini", external=True, responder=lambda _r: GOOD)
    local = FakeProvider("ollama", responder=lambda _r: GOOD)
    gw = make_gateway(
        {"gemini": hosted, "ollama": local},
        llm_primary_provider="gemini",
        llm_fallback_providers="ollama",
        llm_external_enabled=True,
    )
    result = gw.complete(req(sensitivity="customer"), Out)
    assert result.provider == "ollama" and hosted.calls == []


def test_hosted_cost_is_estimated_only_when_a_price_table_exists() -> None:
    hosted = FakeProvider("gemini", external=True, responder=lambda _r: GOOD)
    gw = make_gateway(
        {"gemini": hosted},
        llm_primary_provider="gemini",
        llm_external_enabled=True,
        llm_price_input_usd_per_mtok=0.1,
        llm_price_output_usd_per_mtok=0.4,
    )
    (attempt,) = gw.complete(req(user="x" * 400), Out).attempts
    assert (
        attempt.cost_micro_usd
        == round(attempt.prompt_tokens * 0.1 + attempt.completion_tokens * 0.4)
        and attempt.cost_micro_usd > 0
    )
    free = make_gateway(
        {"gemini": hosted}, llm_primary_provider="gemini", llm_external_enabled=True
    )
    assert free.complete(req(), Out).attempts[0].cost_micro_usd is None


def test_the_quality_tier_falls_back_to_the_default_model_when_ram_is_low() -> None:
    p = FakeProvider(responder=lambda _r: GOOD)
    low = make_gateway({"ollama": p}, free_ram=1.2, llm_min_free_ram_gb=3.0).complete(
        req(tier="quality"), Out
    )
    assert (low.tier, low.model) == ("default", "fake-default") and "below" in (
        low.attempts[0].note or ""
    )
    roomy = make_gateway({"ollama": p}, free_ram=8.0, llm_min_free_ram_gb=3.0).complete(
        req(tier="quality"), Out
    )
    assert (roomy.tier, roomy.model) == ("quality", "fake-quality")
    unknown = make_gateway({"ollama": p}, free_ram=None).complete(req(tier="quality"), Out)
    assert unknown.tier == "quality"  # unknown RAM never blocks work


def test_a_local_provider_is_prepared_before_each_call_so_only_one_model_is_resident() -> None:
    p = FakeProvider(responder=lambda _r: GOOD)
    gw = make_gateway({"ollama": p}, free_ram=16.0)
    gw.complete(req(tier="default"), Out)
    gw.complete(req(tier="quality"), Out)
    assert p.prepared == ["fake-default", "fake-quality"]
    gw.unload_local()
    assert p.unloaded == [None]


def test_local_calls_run_one_at_a_time_and_hosted_calls_at_most_two_at_a_time() -> None:
    local = FakeProvider("ollama", responder=lambda _r: GOOD, delay_s=0.05)
    gw = make_gateway({"ollama": local})
    results = gw.complete_many([(req(), Out)] * 4)
    assert all(not isinstance(r, Exception) for r in results) and local.max_active == 1

    hosted = FakeProvider("gemini", external=True, responder=lambda _r: GOOD, delay_s=0.08)
    gw2 = make_gateway({"gemini": hosted}, llm_primary_provider="gemini", llm_external_enabled=True)
    gw2.complete_many([(req(), Out)] * 6)
    assert hosted.max_active == 2  # the bound, reached but never exceeded


def test_a_call_that_cannot_get_a_slot_in_time_fails_instead_of_hanging() -> None:
    hold = threading.Event()
    slow = FakeProvider(responder=lambda _r: (hold.wait(2), GOOD)[1])
    gw = make_gateway({"ollama": slow}, llm_queue_timeout_s=0.2)
    t = threading.Thread(target=lambda: gw.complete(req(), Out))
    t.start()
    while not slow.calls:
        pass
    with pytest.raises(LLMUnavailableError) as err:
        gw.complete(req(), Out)
    hold.set()
    t.join()
    assert err.value.attempts[0].error_code == "queue_timeout"


def test_nothing_configured_is_reported_as_unavailable_not_as_a_crash() -> None:
    with pytest.raises(LLMUnavailableError):
        make_gateway({"ollama": FakeProvider(configured=False)}).complete(req(), Out)
    with pytest.raises(LLMUnavailableError):
        make_gateway({}).complete(req(), Out)


def test_describe_lists_providers_without_any_secret() -> None:
    hosted = FakeProvider("gemini", external=True)
    gw = make_gateway(
        {"ollama": FakeProvider("ollama"), "gemini": hosted}, gemini_api_key="super-secret-test-key"
    )
    text = repr(gw.describe())
    assert "super-secret-test-key" not in text and "gemini" in text and "fake-default" in text


def test_settings_never_print_the_gemini_key() -> None:
    from app.core.config import Settings

    s = Settings(_env_file=None, gemini_api_key="super-secret-test-key")
    assert "super-secret-test-key" not in repr(s) and "super-secret-test-key" not in str(
        s.model_dump()
    )


def test_blank_price_settings_mean_no_price_table_not_a_crash() -> None:
    from app.core.config import Settings

    settings = Settings(llm_price_input_usd_per_mtok="", llm_price_output_usd_per_mtok="  ")
    assert settings.llm_price_input_usd_per_mtok is None
    assert settings.llm_price_output_usd_per_mtok is None
