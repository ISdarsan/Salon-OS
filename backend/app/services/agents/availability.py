"""Whether an agent may run for an organization right now, and the owner's enable/disable switch.

Effective availability = global kill switch OFF  AND  the agent's registry flag enabled  AND  the organization opted in.
No settings row means DISABLED. The kill switch overrides everything, including a pending run's execution.
Enablement is checked when a run is created AND again when it executes, so disabling an agent stops pending runs.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.context import AuthContext
from app.core.errors import ForbiddenError
from app.core.permissions import Perm
from app.models import AgentOrganizationSetting
from app.services.agents.errors import AgentDisabledError, AgentNotFoundError, GlobalKillSwitchError
from app.services.agents.registry import AgentDefinition, AgentRegistry
from app.services.audit_service import record_audit_event


class SettingAction:
    ENABLED = "agent.enabled"
    DISABLED = "agent.disabled"


def kill_switch_on() -> bool:
    return bool(get_settings().agents_kill_switch)


@dataclass(frozen=True)
class Availability:
    available: bool
    enabled_for_organization: bool
    reason: (
        str | None
    )  # one of: global_kill_switch, registry_disabled, not_enabled_for_organization


def enabled_keys(session: Session, organization_id: uuid.UUID) -> set[str]:
    rows = session.scalars(
        select(AgentOrganizationSetting.agent_key).where(
            AgentOrganizationSetting.organization_id == organization_id,
            AgentOrganizationSetting.enabled.is_(True),
        )
    )
    return set(rows)


def availability(
    agent: AgentDefinition, *, enabled_for_org: bool, kill_switch: bool | None = None
) -> Availability:
    killed = kill_switch_on() if kill_switch is None else kill_switch
    if killed:
        return Availability(False, enabled_for_org, "global_kill_switch")
    if not agent.enabled:
        return Availability(False, enabled_for_org, "registry_disabled")
    if not enabled_for_org:
        return Availability(False, enabled_for_org, "not_enabled_for_organization")
    return Availability(True, enabled_for_org, None)


def require_available(
    session: Session, registry: AgentRegistry, organization_id: uuid.UUID, agent_key: str
) -> AgentDefinition:
    """The one gate used by run creation and execution. Raises instead of returning a flag."""
    agent = registry.agent(agent_key)
    if agent is None:
        raise AgentNotFoundError()
    state = availability(agent, enabled_for_org=agent_key in enabled_keys(session, organization_id))
    if state.reason == "global_kill_switch":
        raise GlobalKillSwitchError()
    if state.reason == "registry_disabled":
        raise AgentDisabledError("That agent is disabled.")
    if state.reason == "not_enabled_for_organization":
        raise AgentDisabledError("That agent is not enabled for this organization.")
    return agent


def set_enabled(
    session: Session,
    ctx: AuthContext,
    registry: AgentRegistry,
    organization_id: uuid.UUID,
    agent_key: str,
    enabled: bool,
) -> AgentOrganizationSetting:
    """Owner-only (organization-wide `agent.configure`). Writes an audit event on every change."""
    if not ctx.has_permission(Perm.AGENT_CONFIGURE, organization_id, None):
        raise ForbiddenError()
    agent = registry.agent(agent_key)
    if agent is None:
        raise AgentNotFoundError()
    row = session.get(AgentOrganizationSetting, (organization_id, agent_key))
    if row is None:
        row = AgentOrganizationSetting(
            organization_id=organization_id,
            agent_key=agent_key,
            enabled=enabled,
            updated_by=ctx.profile_id,
        )
        session.add(row)
        changed = True
    else:
        changed = row.enabled != enabled
        row.enabled = enabled
        row.updated_by = ctx.profile_id
    session.flush()
    if changed:
        record_audit_event(
            session,
            actor_user_id=ctx.profile_id,
            action=SettingAction.ENABLED if enabled else SettingAction.DISABLED,
            resource_type="agent_setting",
            resource_id=agent_key,
            organization_id=organization_id,
            metadata={"agent": agent_key, "agent_version": agent.version, "enabled": enabled},
        )
    return row
