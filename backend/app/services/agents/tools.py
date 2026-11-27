"""Built-in read-only tools and the default registry.

`branch.describe` returns the branch's own non-sensitive fields. It needs `branch.read` at the run's branch, so even
an allowlisted agent cannot read a branch its requester cannot read.
"""

from __future__ import annotations

from typing import Any

from app.core.errors import NotFoundError
from app.core.permissions import Perm
from app.repositories.branches import BranchRepository
from app.services.agents.business import (
    customer_experience,
    inventory,
    orchestrator,
    quality,
    scheduling,
)
from app.services.agents.business.case_support import CASE_TOOL
from app.services.agents.registry import (
    AgentDefinition,
    AgentRegistry,
    ToolDefinition,
    ToolInvocation,
)
from app.services.agents.runtime import AgentRuntime

BUSINESS_AGENTS = (inventory, scheduling, quality, customer_experience)


def describe_branch(call: ToolInvocation) -> dict[str, Any]:
    branch = BranchRepository(call.session).get_visible(call.branch_id)
    if branch is None or branch.organization_id != call.organization_id:
        raise NotFoundError()
    return {"branch_id": str(branch.id), "name": branch.name, "branch_code": branch.branch_code}


def runtime_probe(rt: AgentRuntime) -> dict[str, Any]:
    """Diagnostic agent with no business effect: proves the runtime, tool checks and audit trail end to end."""
    branch = rt.call_tool("branch.describe", {})
    return {"checked": "branch.describe", "branch": branch["name"]}


def build_default_registry() -> AgentRegistry:
    registry = AgentRegistry()
    registry.register_tool(
        ToolDefinition(
            key="branch.describe",
            description="Name and code of the run's branch (read-only).",
            required_permission=Perm.BRANCH_READ,
            handler=describe_branch,
        )
    )
    registry.register_agent(
        AgentDefinition(
            key="runtime_probe",
            name="Runtime probe",
            description="Diagnostic agent that only reads the run's branch name. No business effect.",
            version="1.0.0",
            handler=runtime_probe,
            allowed_tools=frozenset({"branch.describe"}),
        )
    )
    registry.register_tool(CASE_TOOL)
    for module in BUSINESS_AGENTS:
        for tool in module.TOOLS:
            registry.register_tool(tool)
    for module in BUSINESS_AGENTS:
        registry.register_agent(module.AGENT)
    registry.register_agent(orchestrator.AGENT)
    registry.validate_orchestration()
    return registry


_default: AgentRegistry | None = None


def get_default_registry() -> AgentRegistry:
    global _default  # noqa: PLW0603
    if _default is None:
        _default = build_default_registry()
    return _default
