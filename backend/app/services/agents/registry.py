"""Agent and tool registry (code-defined, so an unregistered agent can never execute) and the shared agent contract.

An AgentDefinition is the CONTRACT every agent follows:
  * stable `key`, `name`, `description`, `version`, `enabled` (a registry-level flag; an organization must ALSO opt in)
  * `allowed_tools`: the explicit tool allowlist (validated against the registered tools at registration)
  * `data_permissions`: permissions the requester must hold AT THE RUN'S BRANCH, on top of `agent.run`, to start it
  * `input_model` / `output_model`: typed pydantic models. Input is validated (422) before a run exists, output is
    validated before a run is marked completed (a bad output fails the run as `invalid_agent_output`)
  * `proposable_actions`: the ONLY actions the agent may propose, each an ActionSpec (risk tier + approver permission)
  * `orchestrates`: sub-agents an orchestrator may start (empty for every other agent: no agent-to-agent calls)

Risk tiers fail closed: an unknown, missing or invalid tier is `consequential`. The tier is decided HERE, in code, and copied
onto the proposal by the service; an agent cannot choose or lower it at run time.

Only READ-ONLY tools can be registered: consequential effects can only be PROPOSED and then decided by a human. Nothing
executes an approved proposal in Phase 12.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.context import AuthContext

if TYPE_CHECKING:
    from app.services.agents.runtime import AgentRuntime

_KEY = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
_VERSION = re.compile(r"^\d+\.\d+\.\d+$")

ADVISORY: Final = "advisory"
CONSEQUENTIAL: Final = "consequential"
RISK_TIERS: Final = (ADVISORY, CONSEQUENTIAL)


def normalize_risk(value: object) -> str:
    """Fail closed: anything that is not exactly 'advisory' is 'consequential'."""
    return ADVISORY if value == ADVISORY else CONSEQUENTIAL


@dataclass(frozen=True)
class ActionSpec:
    """What an agent may propose: the permission the approver must also hold, and the risk tier."""

    required_permission: str | None = None
    risk: str = CONSEQUENTIAL

    def __post_init__(self) -> None:
        object.__setattr__(self, "risk", normalize_risk(self.risk))

    @staticmethod
    def coerce(value: object) -> ActionSpec:
        """A bare permission string / None (the old form) means CONSEQUENTIAL: nobody downgrades by omission."""
        if isinstance(value, ActionSpec):
            return value
        return ActionSpec(value if isinstance(value, str) else None, CONSEQUENTIAL)


@dataclass(frozen=True)
class ToolInvocation:
    """What a tool receives. The session is the caller's RLS-bound transaction; `ctx` is the server-resolved identity."""

    session: Session
    ctx: AuthContext
    organization_id: uuid.UUID
    branch_id: uuid.UUID
    arguments: Mapping[str, Any]


@dataclass(frozen=True)
class ToolDefinition:
    key: str
    description: str
    required_permission: str  # the caller must hold it at the run's branch
    handler: Callable[[ToolInvocation], dict[str, Any]]
    read_only: bool = True


AgentHandler = Callable[["AgentRuntime"], dict[str, Any]]


@dataclass(frozen=True)
class AgentDefinition:
    key: str
    name: str
    description: str
    version: str
    handler: AgentHandler
    allowed_tools: frozenset[str] = frozenset()
    proposable_actions: Mapping[str, Any] = field(default_factory=dict)
    enabled: bool = True
    data_permissions: tuple[str, ...] = ()
    input_model: type[BaseModel] | None = None
    output_model: type[BaseModel] | None = None
    orchestrates: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "proposable_actions",
            {k: ActionSpec.coerce(v) for k, v in dict(self.proposable_actions).items()},
        )

    def action(self, key: str) -> ActionSpec | None:
        spec = self.proposable_actions.get(key)
        return spec if isinstance(spec, ActionSpec) else None


class AgentRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}
        self._agents: dict[str, AgentDefinition] = {}

    # ---------------------------------------------------------------- tools
    def register_tool(self, tool: ToolDefinition) -> None:
        if not _KEY.match(tool.key):
            raise ValueError(f"invalid tool key {tool.key!r}")
        if tool.key in self._tools:
            raise ValueError(f"tool {tool.key!r} is already registered")
        if not tool.read_only:
            raise ValueError(
                f"tool {tool.key!r}: only read-only tools can be registered in this milestone; "
                "consequential effects must be proposed and approved by a human"
            )
        if not tool.required_permission:
            raise ValueError(f"tool {tool.key!r} must name the permission it requires")
        self._tools[tool.key] = tool

    def tool(self, key: str) -> ToolDefinition | None:
        return self._tools.get(key)

    # ---------------------------------------------------------------- agents
    def register_agent(self, agent: AgentDefinition) -> None:
        if not _KEY.match(agent.key):
            raise ValueError(f"invalid agent key {agent.key!r}")
        if agent.key in self._agents:
            raise ValueError(f"agent {agent.key!r} is already registered")
        if not _VERSION.match(agent.version):
            raise ValueError(f"agent {agent.key!r}: version must look like 1.0.0")
        if not agent.name.strip() or not agent.description.strip():
            raise ValueError(f"agent {agent.key!r} needs a name and a description")
        unknown = sorted(t for t in agent.allowed_tools if t not in self._tools)
        if unknown:
            raise ValueError(f"agent {agent.key!r} allows unregistered tools: {unknown}")
        for action in agent.proposable_actions:
            if not _KEY.match(action):
                raise ValueError(f"agent {agent.key!r}: invalid action key {action!r}")
        if agent.orchestrates and agent.key in agent.orchestrates:
            raise ValueError(f"agent {agent.key!r} cannot orchestrate itself")
        self._agents[agent.key] = agent

    def agent(self, key: str) -> AgentDefinition | None:
        return self._agents.get(key)

    def agents(self) -> list[AgentDefinition]:
        return sorted(self._agents.values(), key=lambda a: a.key)

    def validate_orchestration(self) -> None:
        """Call once all agents are registered: an orchestrator may only start registered, non-orchestrating agents."""
        for agent in self._agents.values():
            for child_key in agent.orchestrates:
                child = self._agents.get(child_key)
                if child is None:
                    raise ValueError(
                        f"agent {agent.key!r} orchestrates unregistered agent {child_key!r}"
                    )
                if child.orchestrates:
                    raise ValueError(
                        "orchestration is one level deep: sub-agents cannot orchestrate"
                    )
