"""OPT-IN live latency measurement for scenarios S1-S5 against the REAL local model (Stage 10).

Skipped unless RUN_LIVE_LLM=1. The five scenario tests of `tests/test_scenarios.py` are re-run with the real gateway: once
COLD (the local model is unloaded first) and once WARM (loaded by the previous run). With LIVE_WITH_VISION=1 a background
thread keeps the vision detector busy during the runs, so the numbers include the two models sharing the machine.
Everything is synthetic. The time measured is "case started" -> "case ready" (all agent steps, model calls included).

    RUN_LIVE_LLM=1 LIVE_WITH_VISION=1 LIVE_REPORT=scenario_latency.json REQUIRE_DB_TESTS=1 \
        python -m pytest tests/live/test_live_scenarios.py -q -s -p no:cacheprovider
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from app.services.llm.gateway import get_gateway, set_gateway
from tests import test_scenarios as sc
from tests.agent_helpers import AG
from tests.phase4_helpers import P4

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_LLM") != "1", reason="live model benchmark: set RUN_LIVE_LLM=1"
)

SCENARIOS: dict[str, Callable[..., None]] = {
    "S1": lambda ag, p4: sc.test_s1_shelf_discrepancy_end_to_end(ag),
    "S2": sc.test_s2_stylist_on_leave_end_to_end_only_a_named_free_stylist_can_take_the_booking,
    "S3": sc.test_s3_low_rating_end_to_end_and_free_text_never_enters_a_case,
    "S4": sc.test_s4_product_shortfall_end_to_end,
    "S5": sc.test_s5_churn_winback_end_to_end_consent_decides_who_is_messaged,
    # cross-agent conflict cases (Phase A2): the Orchestrator must flag them while the real model writes the text
    "S2-pending-leave": sc.test_s2_reassignment_against_a_leave_nobody_has_finally_approved_is_a_conflict_for_a_person,
    "S2-clash": sc.test_s2_a_stylist_with_a_clashing_booking_is_removed_from_the_choices_and_flagged,
    "S4-limit": sc.test_s4_reorder_against_the_manager_limit_is_flagged_for_the_admin,
}
RESULTS: list[dict[str, Any]] = []


@pytest.fixture(autouse=True)
def real_gateway() -> Iterator[None]:
    set_gateway(None)
    yield
    set_gateway(None)


@pytest.fixture
def vision_load() -> Iterator[bool]:
    """With LIVE_WITH_VISION=1: run the shelf detector in a loop in the background for the whole test."""
    if os.environ.get("LIVE_WITH_VISION") != "1":
        yield False
        return
    from app.services.vision.load import background_inference

    stop = threading.Event()
    thread = threading.Thread(target=background_inference, args=(stop,), daemon=True)
    thread.start()
    try:
        yield True
    finally:
        stop.set()
        thread.join(timeout=30)


@pytest.mark.parametrize("temperature", ["cold", "warm"])
@pytest.mark.parametrize("name", list(SCENARIOS))
def test_cold_then_warm(name: str, temperature: str, ag: AG, p4: P4, vision_load: bool) -> None:
    """Each (scenario, temperature) runs in a fresh synthetic world; `cold` unloads the model first, `warm` follows a
    cold run of the same scenario straight away (parametrisation order: all colds of a scenario come before its warm)."""
    if temperature == "cold":
        get_gateway().unload_local()
    sc.TIMINGS.clear()
    SCENARIOS[name](ag, p4)
    timing = sc.TIMINGS[-1]
    row = {
        "scenario": name,
        "temperature": temperature,
        "vision_model_running": vision_load,
        "seconds": timing["seconds"],
        "case_status": timing["status"],
        "steps": timing["steps"],
        "model_use": timing["model_use"],
    }
    RESULTS.append(row)
    print("LIVE", json.dumps(row))
    path = os.environ.get("LIVE_REPORT")
    if path:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(RESULTS, fh, indent=1)
