"""Agent registry and tool allowlist rules that need no database."""

import pytest

from app.core.permissions import Perm
from app.services.agents.registry import (
    AgentDefinition,
    AgentRegistry,
    ToolDefinition,
)
from app.services.agents.tools import build_default_registry


def _tool(
    key: str = "t.read", *, read_only: bool = True, perm: str = Perm.BRANCH_READ
) -> ToolDefinition:
    return ToolDefinition(key, "d", perm, lambda c: {}, read_only=read_only)


def _agent(key: str = "a.one", **kw: object) -> AgentDefinition:
    base: dict[str, object] = {
        "key": key,
        "name": "A",
        "description": "d",
        "version": "1.0.0",
        "handler": lambda rt: {},
    }
    base.update(kw)
    return AgentDefinition(**base)  # type: ignore[arg-type]


def test_default_registry_holds_the_probe_the_four_business_agents_and_the_orchestrator() -> None:
    reg = build_default_registry()
    assert [a.key for a in reg.agents()] == [
        "customer_experience",
        "inventory",
        "orchestrator",
        "quality",
        "runtime_probe",
        "scheduling",
    ]
    probe = reg.agent("runtime_probe")
    assert probe is not None
    assert (probe.version, probe.enabled) == ("1.0.0", True)
    assert probe.allowed_tools == {"branch.describe"}
    assert probe.proposable_actions == {}


def test_unregistered_agent_is_unknown() -> None:
    assert build_default_registry().agent("made_up_agent") is None


def test_agent_cannot_allow_an_unregistered_tool() -> None:
    reg = AgentRegistry()
    with pytest.raises(ValueError, match="unregistered tools"):
        reg.register_agent(_agent(allowed_tools=frozenset({"ghost.tool"})))


def test_duplicate_keys_are_refused() -> None:
    reg = AgentRegistry()
    reg.register_tool(_tool())
    with pytest.raises(ValueError, match="already registered"):
        reg.register_tool(_tool())
    reg.register_agent(_agent())
    with pytest.raises(ValueError, match="already registered"):
        reg.register_agent(_agent())


def test_only_read_only_tools_can_be_registered_in_this_milestone() -> None:
    with pytest.raises(ValueError, match="read-only"):
        AgentRegistry().register_tool(_tool(read_only=False))


@pytest.mark.parametrize("bad", ["", "Upper", "has space", "1start", "a..b", "a-b"])
def test_invalid_keys_are_refused(bad: str) -> None:
    with pytest.raises(ValueError, match="invalid"):
        AgentRegistry().register_agent(_agent(key=bad))


def test_version_and_metadata_are_validated() -> None:
    with pytest.raises(ValueError, match="version"):
        AgentRegistry().register_agent(_agent(version="1.0"))
    with pytest.raises(ValueError, match="name and a description"):
        AgentRegistry().register_agent(_agent(description="  "))


def test_a_tool_must_name_its_permission() -> None:
    with pytest.raises(ValueError, match="permission"):
        AgentRegistry().register_tool(_tool(perm=""))


# ------------------------------------------------------------------------------------------------ the shared contract
def test_every_registered_agent_meets_the_shared_contract() -> None:
    reg = build_default_registry()
    for agent in reg.agents():
        assert agent.key and agent.name and agent.description and agent.version, agent.key
        assert all(reg.tool(t) is not None for t in agent.allowed_tools), agent.key
        for tool_key in agent.allowed_tools:
            tool = reg.tool(tool_key)
            assert tool is not None and tool.read_only and tool.required_permission, tool_key
        for key, spec in agent.proposable_actions.items():
            assert spec.risk in {"advisory", "consequential"}, key
            if spec.risk == "consequential":
                assert spec.required_permission, (
                    f"{key}: a consequential action must name its approver permission"
                )
        if agent.key != "runtime_probe":
            assert agent.input_model is not None and agent.output_model is not None, agent.key


def test_business_agents_have_disjoint_tools_and_only_the_orchestrator_orchestrates() -> None:
    reg = build_default_registry()
    seen: dict[str, str] = {}
    for agent in reg.agents():
        for tool in agent.allowed_tools:
            if (
                agent.key != "runtime_probe" and tool != "scenario.case"
            ):  # the one shared read-only case tool
                assert tool not in seen, f"{tool} is shared by {seen[tool]} and {agent.key}"
                seen[tool] = agent.key
        if agent.key != "orchestrator":
            assert not agent.orchestrates
    orchestrator = reg.agent("orchestrator")
    assert orchestrator is not None and orchestrator.allowed_tools == frozenset({"scenario.case"})
    assert orchestrator.proposable_actions == {}
    assert orchestrator.orchestrates == {
        "inventory",
        "scheduling",
        "quality",
        "customer_experience",
    }


def test_no_business_tool_can_write() -> None:
    reg = build_default_registry()
    assert all(
        reg.tool(t) is not None and reg.tool(t).read_only  # type: ignore[union-attr]
        for a in reg.agents()
        for t in a.allowed_tools
    )
