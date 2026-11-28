"""The two owner-only LLM endpoints: provider status and an explicit warm-up. Neither ever exposes a key or URL."""

from __future__ import annotations

import json
from typing import Any

from tests.agent_helpers import AG
from tests.llm_sim import SimProvider


def test_only_an_owner_can_see_the_provider_status(ag: AG) -> None:
    assert ag.api.get(ag.world.manager_a1, "/agent-llm").status_code == 403
    assert ag.api.get(ag.manager_a2, "/agent-llm").status_code == 403
    response = ag.api.get(ag.world.owner_a, "/agent-llm")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    assert body["external_enabled"] is False and body["customer_data_external_allowed"] is False
    assert body["providers"] and body["providers"][0]["provider"] == "ollama"
    text = json.dumps(body).lower()
    for secret in ("api_key", "x-goog-api-key", "http://", "https://", "bearer"):
        assert secret not in text


def test_warm_up_is_owner_only_explicit_and_reports_the_cold_start(
    ag: AG, sim: SimProvider
) -> None:
    sim.responder = lambda _r: {"ok": True}
    assert ag.api.post(ag.world.manager_a1, "/agent-llm/warmup").status_code == 403
    assert sim.calls == []  # a refused request never reaches a model
    response = ag.api.post(ag.world.owner_a, "/agent-llm/warmup")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["provider"] == "ollama" and body["total_ms"] >= 0
    assert [c.purpose for c in sim.calls] == ["warmup"]


def test_nothing_warms_up_by_itself(ag: AG, sim: SimProvider) -> None:
    ag.api.get(ag.world.owner_a, "/agent-llm")
    assert sim.calls == []  # looking at the status never loads a model
