"""A SIMULATED model for the agent test-suite.

It stands in for Ollama/Gemini so ordinary tests never need a real model, a network or a key. It is NOT evidence that
the real model behaves well: that is what the opt-in live benchmark (tests/live) is for. What it does prove is the
plumbing: every agent really goes through the gateway, the answer is schema-validated, and the code decides what is
accepted. By default it behaves like a cooperative model (judges every candidate, proposes what is allowed); tests
replace `sim.responder` to play a careless or hostile one.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest

from app.services.llm.gateway import LLMGateway, set_gateway
from app.services.llm.types import LLMRequest
from tests.llm_fakes import FakeProvider, make_gateway

_INPUT = re.compile(r"INPUT_JSON:\n(.*)", re.S)


def payload_of(request: LLMRequest) -> dict[str, Any]:
    match = _INPUT.search(request.user)
    assert match, "the agent prompt must carry INPUT_JSON"
    data = json.loads(match.group(1))
    assert isinstance(data, dict)
    return data


def cooperative(request: LLMRequest) -> dict[str, Any]:
    props = request.schema.get("properties", {})
    if "route" in props:  # the orchestrator's plan
        return orchestrator_plan(request)
    if (
        "next_steps" in props
    ):  # the orchestrator's synthesis: a short summary of what the children reported
        data = payload_of(request)
        done = [a["agent"] for a in data["agents"] if a["status"] == "completed"]
        return {
            "summary": "Reviewed: " + ", ".join(done) + ".",
            "next_steps": ["A person reviews the proposals."],
        }
    if request.purpose == "plan":
        tools = re.findall(r"^- ([\w.]+):", request.user, re.M)
        return {"tools": tools, "reason": "needed"}
    payload = payload_of(request)
    wants_draft = "draft" in request.schema["properties"]["judgements"]["items"]["properties"]
    judgements = []
    for c in payload["candidates"]:
        j: dict[str, Any] = {
            "ref": c["ref"],
            "priority": "medium",
            "propose": bool(c["can_propose"]),
            "note": f"Reviewed {c['kind'].replace('_', ' ')}.",
            "uncertainty": "",
            "confidence": c["code_confidence"]
            if c["code_confidence"] in ("high", "medium", "low")
            else "low",
        }
        if wants_draft:
            j["draft"] = (
                "Thank you for telling us. We are sorry your visit fell short and a colleague will look into it."
            )
        judgements.append(j)
    return {
        "summary": "",
        "judgements": judgements,
        "limitations": [],
    }  # empty summary = keep the code's


def orchestrator_plan(request: LLMRequest) -> dict[str, Any]:
    """Pick every agent named in the goal text (a cooperative planner)."""
    text = request.user.lower()
    chosen = [
        k
        for k in ("inventory", "scheduling", "quality", "customer_experience")
        if k.split("_")[0] in text or k in text
    ]
    return {
        "supported": bool(chosen),
        "route": [{"agent": k, "why": "relevant", "question": ""} for k in chosen],
        "reason": "ok",
    }


class SimProvider(FakeProvider):
    def __init__(self) -> None:
        super().__init__("ollama", responder=cooperative)
        self.default = cooperative

    def reset(self) -> None:
        self.responder = self.default
        self.calls.clear()
        self.models_used.clear()


@pytest.fixture(autouse=True)
def sim() -> Iterator[SimProvider]:
    provider = SimProvider()
    gateway: LLMGateway = make_gateway({"ollama": provider}, kill_switch=None)
    set_gateway(gateway)
    try:
        yield provider
    finally:
        set_gateway(None)
