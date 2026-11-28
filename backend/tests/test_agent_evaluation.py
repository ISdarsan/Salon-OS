"""The evaluation framework itself: scenario coverage is complete and the quality gate catches dishonest output.

This module must sort AFTER the per-agent modules (it does: test_agent_evaluation > test_agent_customer_experience,
test_agent_inventory, test_agent_orchestrator, test_agent_quality, test_agent_scheduling), because it reads the
coverage they register at import time.
"""

import importlib

import pytest

from app.services.agents import evaluation
from app.services.agents.evaluation import (
    AGENT_SCENARIOS,
    ORCHESTRATOR_SCENARIOS,
    REQUIRED_SCENARIOS,
    covers,
    invariant_violations,
    missing_coverage,
)

MODULES = (
    "tests.test_agent_inventory",
    "tests.test_agent_scheduling",
    "tests.test_agent_quality",
    "tests.test_agent_customer_experience",
    "tests.test_agent_orchestrator",
)


def test_every_agent_has_a_test_for_every_required_scenario() -> None:
    for module in MODULES:
        importlib.import_module(module)
    assert missing_coverage() == {}


def test_the_catalogue_matches_the_registered_agents() -> None:
    from app.services.agents.tools import build_default_registry

    registered = {a.key for a in build_default_registry().agents()} - {"runtime_probe"}
    assert set(REQUIRED_SCENARIOS) == registered
    assert REQUIRED_SCENARIOS["orchestrator"] == ORCHESTRATOR_SCENARIOS
    assert all(REQUIRED_SCENARIOS[k] == AGENT_SCENARIOS for k in registered - {"orchestrator"})


def test_unknown_scenarios_cannot_be_claimed() -> None:
    with pytest.raises(ValueError, match="not a known scenario"):
        covers("inventory", "made_up")
    with pytest.raises(ValueError, match="not a known scenario"):
        covers("nope", "normal")


def _good() -> dict[str, object]:
    return {
        "agent": "inventory",
        "summary": "ok",
        "limitations": [],
        "freshness": {"data_read_at": "2031-01-01T00:00:00Z"},
        "status": "ok",
        "reasoning": {"mode": "skipped_no_candidates"},
    }


def test_a_clean_result_passes_the_gate() -> None:
    assert invariant_violations(_good()) == []


@pytest.mark.parametrize(
    ("patch", "expected"),
    [
        ({"summary": " "}, "missing summary"),
        ({"limitations": None}, "missing limitations list"),
        ({"freshness": {}}, "missing freshness stamp"),
        ({"status": "great"}, "invalid status"),
        ({"note": "password=hunter2"}, "secret-looking value in result"),
        ({"staff_ranking": []}, "per-person judgment field in result"),
        (
            {
                "drafts": [
                    {
                        "text": "We will refund you and offer a discount",
                        "channel": "not_sent",
                        "status": "draft_for_human_review",
                    }
                ]
            },
            "draft contains an offer or promise",
        ),
        (
            {"drafts": [{"text": "Hello", "channel": "sms", "status": "sent"}]},
            "draft is not marked as an unsent human-review draft",
        ),
        (
            {"findings": [{"suggestion": "Offer compensation to the customer"}]},
            "suggestion contains an offer or promise",
        ),
    ],
)
def test_the_gate_catches_each_kind_of_dishonest_output(
    patch: dict[str, object], expected: str
) -> None:
    assert expected in invariant_violations({**_good(), **patch})


def test_the_gate_checks_an_orchestrator_does_not_overclaim() -> None:
    base = {
        "agent": "orchestrator",
        "note": "Proposals only.",
        "reasoning": {"mode": "llm", "provider": "ollama", "calls": 2},
        "results": {},
        "invoked": [{"agent": "a", "status": "failed"}, {"agent": "b", "status": "completed"}],
    }
    assert "claims complete although an agent did not complete" in invariant_violations(
        {**base, "outcome": "complete"}
    )
    assert invariant_violations({**base, "outcome": "partial"}) == []
    done = {**base, "invoked": [{"agent": "b", "status": "completed"}]}
    assert "claims partial although every agent completed" in invariant_violations(
        {**done, "outcome": "partial"}
    )
    assert "orchestrator invoked nothing" in invariant_violations(
        {**base, "invoked": [], "outcome": "partial"}
    )


def test_the_gate_requires_every_result_to_say_whether_a_model_was_used() -> None:
    no_reasoning = {k: v for k, v in _good().items() if k != "reasoning"}
    assert "result does not say whether a model was used" in invariant_violations(no_reasoning)
    claimed = {**_good(), "reasoning": {"mode": "llm"}}
    assert "claims a model was used but records no provider or call" in invariant_violations(
        claimed
    )


def test_the_gate_allows_an_unsupported_request_only_if_nothing_ran() -> None:
    base = {
        "agent": "orchestrator",
        "note": "Proposals only.",
        "reasoning": {"mode": "llm", "provider": "ollama", "calls": 1},
        "results": {},
        "invoked": [],
        "outcome": "unsupported",
    }
    assert invariant_violations(base) == []
    ran = {**base, "invoked": [{"agent": "a", "status": "completed"}]}
    assert "claims unsupported although agents ran" in invariant_violations(ran)


def test_module_exports_are_stable() -> None:
    assert {"covers", "missing_coverage", "invariant_violations", "REQUIRED_SCENARIOS"} <= set(
        dir(evaluation)
    )
