"""OPT-IN live benchmark: every agent against a REAL model, with synthetic data only.

Skipped unless RUN_LIVE_LLM=1. It never runs in the normal suite, needs no key for the default local model, and only
touches a hosted provider if you configure one yourself (GEMINI_API_KEY + LLM_EXTERNAL_ENABLED=true) AND set
LIVE_PROVIDER=gemini. All rows are synthetic; nothing customer-identifiable is sent anywhere.

    RUN_LIVE_LLM=1 REQUIRE_DB_TESTS=1 python -m pytest tests/live -q -s -p no:cacheprovider

It records the measured wall-clock time of each run (cold or warm as found) and prints it; set LIVE_REPORT to a path
to also write the numbers as JSON. The assertions are about honesty and structure, not about the model being clever:
a small model may legitimately have its claims rejected, and that is recorded, not hidden.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

import pytest

from app.services.llm.gateway import set_gateway
from tests.agent_business_helpers import (
    appointment_at,
    checked,
    complaint,
    done_appointment,
    review,
    run_agent,
    schedule_input,
    stocked,
    weekly_hours,
)
from tests.agent_helpers import AG
from tests.phase4_helpers import P4

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_LLM") != "1", reason="live model benchmark: set RUN_LIVE_LLM=1"
)

RESULTS: list[dict[str, Any]] = []


@pytest.fixture(autouse=True)
def real_gateway() -> Any:
    set_gateway(None)  # drop the simulated model: the gateway is rebuilt from the real settings
    yield
    set_gateway(None)


def _record(name: str, seconds: float, result: dict[str, Any], run: dict[str, Any]) -> None:
    r = result["reasoning"]
    row = {
        "agent": name,
        "outcome": result.get("outcome"),
        "invoked": [i["agent"] for i in result.get("invoked", [])],
        "wall_seconds": round(seconds, 2),
        "provider": r["provider"],
        "model": r["model"],
        "calls": r["calls"],
        "ttft_ms": r["ttft_ms"],
        "load_ms": r["load_ms"],
        "model_ms": r["total_ms"],
        "prompt_tokens": r["prompt_tokens"],
        "completion_tokens": r["completion_tokens"],
        "summary_source": r["summary_source"],
        "validation_issues": [i["code"] for i in r["issues"]],
        "status": run["status"],
    }
    RESULTS.append(row)
    print("LIVE", json.dumps(row))
    path = os.environ.get("LIVE_REPORT")
    if path:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(RESULTS, fh, indent=1)


def _timed(
    ag: AG, agent: str, data: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any], float]:
    started = time.perf_counter()
    run = run_agent(ag, ag.world.manager_a1, agent, data)
    seconds = time.perf_counter() - started
    return run, checked(run), seconds


def test_inventory_live(ag: AG) -> None:
    stocked(ag.admin, ag.world, "Synthetic Shampoo", "20", "50", used="2")
    stocked(ag.admin, ag.world, "Synthetic Conditioner", "30", "40", used="1")
    run, result, secs = _timed(ag, "inventory", {})
    _record("inventory", secs, result, run)
    assert result["reasoning"]["mode"] == "llm" and result["low_stock"]


def test_scheduling_live(ag: AG, p4: P4) -> None:
    weekly_hours(ag.admin, ag.world, p4.stylist1)
    appointment_at(ag.admin, ag.world, p4, p4.stylist1, 10)
    appointment_at(ag.admin, ag.world, p4, p4.stylist1, 10)
    appointment_at(ag.admin, ag.world, p4, None, 12)
    ag.admin.commit()
    run, result, secs = _timed(ag, "scheduling", schedule_input())
    _record("scheduling", secs, result, run)
    assert result["reasoning"]["mode"] == "llm"


def test_quality_live(ag: AG, p4: P4) -> None:
    for _ in range(4):
        complaint(ag.admin, ag.world, p4, service=p4.svc_known, staff=p4.stylist1)
    ag.admin.commit()
    run, result, secs = _timed(ag, "quality", {})
    _record("quality", secs, result, run)
    assert result["reasoning"]["mode"] == "llm"


def test_customer_experience_live(ag: AG, p4: P4) -> None:
    complaint(ag.admin, ag.world, p4, status="IN_PROGRESS", overdue=True, days_ago=9)
    review(ag.admin, ag.world, p4, done_appointment(ag.admin, ag.world, p4, 1), 1)
    ag.admin.commit()
    run, result, secs = _timed(ag, "customer_experience", {})
    _record("customer_experience", secs, result, run)
    assert result["reasoning"]["mode"] == "llm" and result["drafts"]
    assert all(d["channel"] == "not_sent" for d in result["drafts"])


def test_orchestrator_live(ag: AG, p4: P4) -> None:
    stocked(ag.admin, ag.world, "Synthetic Shampoo", "20", "50", used="2")
    complaint(ag.admin, ag.world, p4, status="IN_PROGRESS", overdue=True, days_ago=9)
    ag.admin.commit()
    run, result, secs = _timed(
        ag,
        "orchestrator",
        {"request": "Give me a quick briefing on stock and open customer issues."},
    )
    _record("orchestrator", secs, result, run)
    assert result["reasoning"]["mode"] == "llm"
    assert {i["agent"] for i in result["invoked"]} <= {
        "inventory",
        "scheduling",
        "quality",
        "customer_experience",
    }
