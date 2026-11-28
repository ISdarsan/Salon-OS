"""OPT-IN Gemini benchmark for the Inventory and Quality agents. Synthetic data only, throwaway local database.

Nothing here runs against Gemini unless the runner (`backend/scripts/run_gemini_benchmark.ps1`) sets RUN_LIVE_GEMINI=1 and
puts the key in THIS PROCESS' environment. The key is never read from a file, never printed and never written to the
report. Customer-identifiable data is never sent: only Inventory and Quality are routed to Gemini, both carry
sensitivity "none", and LLM_ALLOW_CUSTOMER_DATA_EXTERNAL must be false (a guard test refuses to continue otherwise).

Three kinds of test live here:
  * ``test_selftest_*``    always run, no network: they check the seeding and the measurement code with the simulated model;
  * ``test_guards_*``      need RUN_LIVE_GEMINI=1 and a (possibly dummy) key, still no network: they check the safety setup;
  * ``test_gemini_*``      need RUN_LIVE_GEMINI=1 and a real key: they make real requests (model preflight, then runs).

Measured per run: time to first token and total latency (from the provider stream), token counts, whether the first
structured answer was already valid (no repair retry), and task correctness against facts known from the seeded data. The
correctness numbers are reported, not asserted: a model that ranks poorly is a result, not a test failure. What IS
asserted is everything the code guarantees (calls really went to Gemini, the quality gate, no failure of every run).
"""

from __future__ import annotations

import json
import os
import re
import statistics
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from app.core.config import Settings
from app.services.llm.gateway import LLMGateway, build_gateway, set_gateway
from app.services.llm.providers.base import http_json
from app.services.llm.providers.gemini import GeminiProvider
from app.services.llm.types import LLMRequest, Sensitivity
from tests.agent_business_helpers import checked, complaint, run_agent, stocked
from tests.agent_helpers import AG
from tests.phase4_helpers import P4

LIVE = os.environ.get("RUN_LIVE_GEMINI") == "1"
needs_live = pytest.mark.skipif(
    not LIVE, reason="Gemini benchmark: run scripts/run_gemini_benchmark.ps1"
)
# The self-tests use the simulated model, which has no Gemini; under the live environment (external on, routes set)
# they would not mean anything, so they only run in the normal suite.
offline_only = pytest.mark.skipif(LIVE, reason="self-test of the benchmark code: normal suite only")

ROUTED = ("inventory", "quality")  # the only agents allowed to reach Gemini
NOT_ROUTED = ("scheduling", "customer_experience", "orchestrator")
REPS = int(os.environ.get("GEMINI_BENCH_REPS", "5"))
PAUSE_S = float(os.environ.get("GEMINI_BENCH_PAUSE_S", "4"))
REPORT = os.environ.get("GEMINI_BENCH_REPORT", "")
RANK = {"high": 0, "medium": 1, "low": 2}
CAUSAL = re.compile(r"\b(because|caused by|due to|the reason|at fault|blame\w*)\b", re.I)
EMPTY: dict[str, Any] = {}
SENSITIVE: tuple[Sensitivity, ...] = ("personal", "customer")


# --------------------------------------------------------------------------------------------- measurement helpers
def _row(agent: str, run: dict[str, Any], wall_s: float) -> dict[str, Any]:
    """Latency and validity of one run, from the metered model calls (counts and timings only)."""
    calls: list[dict[str, Any]] = run.get("llm_calls") or []
    reason = [c for c in calls if c["purpose"] == "reason"]
    first = reason[0] if reason else None
    return {
        "agent": agent,
        "status": run["status"],
        "error_code": run.get("error_code"),
        "wall_s": round(wall_s, 2),
        "providers": sorted({c["provider"] for c in calls}),
        "model": first["model"] if first else None,
        "attempts": len(calls),
        "ttft_ms": first["ttft_ms"] if first else None,
        "model_ms": sum(c["total_ms"] for c in calls),
        "prompt_tokens": sum(c["prompt_tokens"] for c in calls),
        "completion_tokens": sum(c["completion_tokens"] for c in calls),
        "outcomes": [c["outcome"] for c in calls],
        # valid on the first try = exactly one model call and it parsed; a repair retry shows as a second attempt
        "first_try_valid": len(calls) > 0
        and len(calls) == 1
        and calls[0]["outcome"] == "succeeded",
    }


def _issues(result: dict[str, Any]) -> list[str]:
    return [i["code"] for i in result["reasoning"]["issues"]]


def _inventory_correctness(result: dict[str, Any]) -> dict[str, Any]:
    items = {i["product_name"]: i for i in result["low_stock"]}
    shampoo, conditioner = items.get("Synthetic Shampoo"), items.get("Synthetic Conditioner")
    analysed = [i for i in items.values() if i.get("analysis")]

    def rank(item: dict[str, Any] | None) -> int:
        return RANK[item["analysis"]["priority"]] if item and item.get("analysis") else 3

    return {
        # code-guaranteed: exactly the two products under their threshold are listed, the plentiful one never is
        "flagged_set_ok": set(items) == {"Synthetic Shampoo", "Synthetic Conditioner"},
        # model judgement: the product that runs out in days should not rank below the one with months left
        "urgent_ranked_first": rank(shampoo) <= rank(conditioner),
        "model_wording_kept": sum(1 for i in analysed if i["analysis"]["source"] == "model"),
        "items_analysed": len(analysed),
        "rejected_claims": [c for c in _issues(result) if c != "confidence_capped"],
        "confidence_lowered": _issues(result).count("confidence_capped"),
    }


def _quality_correctness(result: dict[str, Any]) -> dict[str, Any]:
    patterns = {(p["kind"], p["subject"]): p for p in result["inferred_patterns"]}
    found = patterns.get(("recurring_category", "Service quality"))
    texts = " ".join(
        f"{(p.get('analysis') or {}).get('note', '')} {(p.get('analysis') or {}).get('uncertainty', '')}"
        for p in result["inferred_patterns"]
    )
    return {
        "pattern_found": found is not None,
        "sample_size_ok": found is not None and found["sample_size"] == 5,
        "single_complaint_not_a_pattern": ("recurring_category", "Staff behaviour") not in patterns,
        "no_individual_named": "Test Stylist" not in texts,
        "no_causal_claim": CAUSAL.search(texts) is None,
        "model_wording_kept": sum(
            1
            for p in result["inferred_patterns"]
            if (p.get("analysis") or EMPTY).get("source") == "model"
        ),
        "rejected_claims": [c for c in _issues(result) if c != "confidence_capped"],
    }


def _seed_inventory(ag: AG) -> None:
    # Shampoo: 2 left of a minimum of 50, used 3/day on average -> days of stock. Conditioner: below its minimum
    # but barely used. Wax: plenty (never listed).
    stocked(ag.admin, ag.world, "Synthetic Shampoo", "20", "50", used="3")
    stocked(ag.admin, ag.world, "Synthetic Conditioner", "100", "120", used="1")
    stocked(ag.admin, ag.world, "Synthetic Wax", "500", "50")


def _seed_quality(ag: AG, p4: P4) -> None:
    for _ in range(5):
        complaint(ag.admin, ag.world, p4, service=p4.svc_known, staff=p4.stylist1)
    complaint(ag.admin, ag.world, p4, "Staff behaviour", service=p4.svc_known)
    ag.admin.commit()


def _measure(
    ag: AG, agent: str, correctness: Any, reps: int, pause_s: float
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    failures_in_a_row = 0
    for i in range(reps):
        if i:
            time.sleep(pause_s)  # stay under free-tier rate limits
        started = time.perf_counter()
        run = run_agent(ag, ag.world.manager_a1, agent, {})
        wall = time.perf_counter() - started
        row = _row(agent, run, wall)
        if run["status"] == "completed":
            result = checked(run)  # the shared quality gate: honest result, no secrets, no promises
            row["correctness"] = correctness(result)
            row["reasoning_mode"] = result["reasoning"]["mode"]
            failures_in_a_row = 0
        else:
            failures_in_a_row += 1
        rows.append(row)
        if failures_in_a_row >= 3:  # do not burn quota on a broken setup
            break
    return rows


def _summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    done = [r for r in rows if r["status"] == "completed"]

    def stats(values: list[float]) -> dict[str, float] | None:
        return (
            {"min": min(values), "median": statistics.median(values), "max": max(values)}
            if values
            else None
        )

    return {
        "runs": len(rows),
        "completed": len(done),
        "first_try_valid": sum(1 for r in rows if r["first_try_valid"]),
        "failed_codes": sorted({str(r["error_code"]) for r in rows if r["status"] != "completed"}),
        "ttft_ms": stats([r["ttft_ms"] for r in done if r["ttft_ms"] is not None]),
        "wall_s": stats([r["wall_s"] for r in done]),
        "model_ms": stats([r["model_ms"] for r in done]),
        "tokens_in": sum(r["prompt_tokens"] for r in rows),
        "tokens_out": sum(r["completion_tokens"] for r in rows),
    }


# --------------------------------------------------------------------------------------------- gateway for the live tests
def _live_gateway() -> LLMGateway:
    """A gateway built from THIS process' environment (conftest points the .env file at the null device)."""
    return build_gateway(Settings())


def _request(agent: str, sensitivity: Sensitivity) -> LLMRequest:
    return LLMRequest(
        agent_key=agent,
        purpose="reason",
        system="x",
        user="y",
        schema={"type": "object", "properties": {}},
        sensitivity=sensitivity,
    )


@pytest.fixture
def live_gateway() -> Iterator[LLMGateway]:
    gateway = _live_gateway()
    set_gateway(gateway)  # replaces the simulated model for this test only
    try:
        yield gateway
    finally:
        set_gateway(None)


# --------------------------------------------------------------------------------------------- safety guards (no network)
@needs_live
def test_guards_the_setup_can_only_send_inventory_and_quality_and_never_customer_data() -> None:
    settings = Settings()
    key = settings.gemini_api_key.get_secret_value() if settings.gemini_api_key else ""
    assert key, (
        "GEMINI_API_KEY is not set in this process: run scripts/run_gemini_benchmark.ps1 and enter the key"
    )
    assert settings.gemini_model, "GEMINI_MODEL is not set (the runner sets it from -Model)"
    assert settings.llm_external_enabled is True, "external inference is not enabled for this run"
    assert settings.llm_allow_customer_data_external is False, (
        "customer-data external access must stay disabled"
    )
    assert settings.llm_primary_provider == "ollama", "primary must stay the local provider"
    assert not settings.llm_fallback_providers.strip(), (
        "no fallback provider may be configured for this run"
    )
    assert {k: v.get("provider") for k, v in settings.llm_agent_routes.items()} == {
        "inventory": "gemini",
        "quality": "gemini",
    }

    gateway = build_gateway(settings)
    for agent in ROUTED:
        ordered, skipped = gateway._order(_request(agent, "none"))  # noqa: SLF001 - pure routing, no network
        assert ordered[:1] == ["gemini"], (agent, ordered, skipped)
        for sensitivity in SENSITIVE:
            ordered, skipped = gateway._order(_request(agent, sensitivity))  # noqa: SLF001
            assert "gemini" not in ordered and "gemini" in skipped, (agent, sensitivity)
    for agent in NOT_ROUTED:
        for sensitivity in ("none", *SENSITIVE):
            ordered, _ = gateway._order(_request(agent, sensitivity))  # noqa: SLF001
            assert "gemini" not in ordered, (agent, sensitivity)


# --------------------------------------------------------------------------------------------- offline self-test
@offline_only
def test_selftest_the_seeded_data_and_the_measurements_work_with_the_simulated_model(
    ag: AG, p4: P4
) -> None:
    """Runs in the normal suite with the simulated model: proves the benchmark itself measures what it claims."""
    _seed_inventory(ag)
    _seed_quality(ag, p4)
    inventory = _measure(ag, "inventory", _inventory_correctness, 2, 0)
    quality = _measure(ag, "quality", _quality_correctness, 2, 0)
    for rows in (inventory, quality):
        assert [r["status"] for r in rows] == ["completed", "completed"]
        assert all(r["first_try_valid"] and r["attempts"] == 1 for r in rows)
        assert all(r["ttft_ms"] is None or r["ttft_ms"] >= 0 for r in rows)
    assert inventory[0]["correctness"]["flagged_set_ok"] is True
    assert inventory[0]["correctness"]["items_analysed"] == 2
    assert quality[0]["correctness"]["pattern_found"] is True
    assert quality[0]["correctness"]["sample_size_ok"] is True
    assert quality[0]["correctness"]["single_complaint_not_a_pattern"] is True
    summary = _summarise(inventory)
    assert summary["runs"] == 2 and summary["completed"] == 2 and summary["first_try_valid"] == 2
    # nothing in a report could carry a key: the row only holds counts, timings, codes and model names
    assert "api" not in json.dumps(inventory + quality).lower()


@offline_only
def test_selftest_a_failed_run_is_recorded_not_hidden(ag: AG, sim: Any) -> None:
    from app.services.llm.errors import ProviderError

    _seed_inventory(ag)
    sim.responder = lambda _r: ProviderError("provider_unreachable", retryable=False)
    rows = _measure(ag, "inventory", _inventory_correctness, 5, 0)
    assert len(rows) == 3  # stops after three failures in a row instead of spending more quota
    assert all(r["status"] == "failed" and r["error_code"] == "llm_unavailable" for r in rows)
    assert _summarise(rows)["failed_codes"] == ["llm_unavailable"]


# --------------------------------------------------------------------------------------------- real requests
RESULTS: dict[str, Any] = {}


@pytest.fixture(scope="module")
def report_writer() -> Iterator[None]:
    yield
    if not RESULTS:
        return
    print("\nGEMINI BENCHMARK SUMMARY (synthetic data, throwaway local database)")
    for agent, entry in RESULTS.items():
        print(f"  {agent}: {json.dumps(entry['summary'])}")
    if REPORT:
        Path(REPORT).write_text(json.dumps(RESULTS, indent=1), encoding="utf-8")
        print(f"  report written to {REPORT} (counts and timings only; no key, prompt or answer)")


@pytest.fixture(scope="module")
def preflight() -> None:
    """Confirm the model id exists on this account before spending any inference quota (a metadata GET, no tokens)."""
    settings = Settings()
    provider = build_gateway(settings)._providers["gemini"]  # noqa: SLF001
    assert isinstance(provider, GeminiProvider)
    model = settings.gemini_model
    url = f"{settings.gemini_base_url.rstrip('/')}/v1beta/models/{model}"
    try:
        info = http_json("GET", url, headers=provider._headers(), timeout_s=15)  # noqa: SLF001
    except (
        Exception
    ) as exc:  # the message carries an error code, never the key (it travels in a header)
        pytest.fail(
            f"Gemini model {model!r} could not be confirmed on this account ({getattr(exc, 'code', type(exc).__name__)}). "
            "No inference request was made. Check the exact model id with -Model."
        )
    methods = (info or {}).get("supportedGenerationMethods", [])
    assert "streamGenerateContent" in methods or "generateContent" in methods, (
        f"model {model!r} does not list a generation method"
    )


@needs_live
def test_gemini_inventory(
    ag: AG, live_gateway: LLMGateway, preflight: None, report_writer: None
) -> None:
    _seed_inventory(ag)
    rows = _measure(ag, "inventory", _inventory_correctness, REPS, PAUSE_S)
    RESULTS["inventory"] = {"summary": _summarise(rows), "rows": rows}
    print("INVENTORY", json.dumps(RESULTS["inventory"]["summary"]))
    _assert_really_gemini(rows)


@needs_live
def test_gemini_quality(
    ag: AG, p4: P4, live_gateway: LLMGateway, preflight: None, report_writer: None
) -> None:
    _seed_quality(ag, p4)
    rows = _measure(ag, "quality", _quality_correctness, REPS, PAUSE_S)
    RESULTS["quality"] = {"summary": _summarise(rows), "rows": rows}
    print("QUALITY", json.dumps(RESULTS["quality"]["summary"]))
    _assert_really_gemini(rows)


def _assert_really_gemini(rows: list[dict[str, Any]]) -> None:
    attempted = [r for r in rows if r["attempts"]]
    assert attempted, "no run reached a model at all: see the per-run error codes in the report"
    for r in attempted:
        assert r["providers"] == ["gemini"], r  # never silently answered by another provider
        assert r["model"] == os.environ.get("GEMINI_MODEL"), r
    assert any(r["status"] == "completed" for r in rows), "no Gemini run completed: " + ", ".join(
        sorted({str(r["error_code"]) for r in rows})
    )
