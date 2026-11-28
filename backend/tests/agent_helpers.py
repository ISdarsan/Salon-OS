"""Phase 12 fixtures: a test registry with deliberately varied agents, plus helpers to act as one person.

The default registry only holds the harmless `runtime_probe`; every special behaviour the tests need (failing,
crashing, denied tools, proposals, secrets in arguments) lives in `build_test_registry` and never ships.
"""

import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.api.v1.endpoints.agents import get_registry
from app.core.context import AuthContext
from app.core.permissions import Perm
from app.db.session import Database
from app.repositories.memberships import MembershipRepository
from app.services.agents.registry import (
    ActionSpec,
    AgentDefinition,
    AgentRegistry,
    ToolDefinition,
    ToolInvocation,
)
from app.services.agents.runtime import AgentRuntime
from app.services.agents.tools import build_default_registry
from tests.api_helpers import Api, auth
from tests.helpers import KeyPair, Person, World, _grant, _person


def context_of(database: Database, person: Person) -> AuthContext:
    with database.transaction(person.auth_user_id) as session:
        grants = MembershipRepository(session).list_grants(person.profile_id)
    return AuthContext(
        profile_id=person.profile_id,
        auth_user_id=person.auth_user_id,
        email=person.email,
        full_name=None,
        grants=tuple(grants),
    )


@contextmanager
def as_person(database: Database, person: Person) -> Iterator[tuple[Session, AuthContext]]:
    """One RLS-enforced transaction as `person`, with the server-resolved context (exactly what a request gets)."""
    ctx = context_of(database, person)
    with database.transaction(person.auth_user_id) as session:
        yield session, ctx


def key() -> str:
    return uuid.uuid4().hex


@dataclass
class Calls:
    """Counters a test agent can bump so a test can prove how many times something really ran."""

    executed: int = 0
    attempts: dict[str, int] = field(default_factory=dict)


def build_test_registry(calls: Calls) -> AgentRegistry:
    registry = build_default_registry()

    def echo_args(call: ToolInvocation) -> dict[str, Any]:
        return {"echo": dict(call.arguments)}

    registry.register_tool(
        ToolDefinition("test.echo", "Echo the arguments", Perm.BRANCH_READ, echo_args)
    )
    registry.register_tool(
        ToolDefinition(
            "test.stock",
            "Needs an inventory permission",
            Perm.INVENTORY_READ,
            lambda c: {"ok": True},
        )
    )

    def broken_tool(call: ToolInvocation) -> dict[str, Any]:
        raise RuntimeError("database password=hunter2 exploded")

    registry.register_tool(
        ToolDefinition("test.broken", "Always fails", Perm.BRANCH_READ, broken_tool)
    )

    def reg(key_: str, handler: Any, **kw: Any) -> None:
        registry.register_agent(
            AgentDefinition(
                key=key_,
                name=key_.replace("_", " ").title(),
                description=f"Test agent {key_}",
                version=kw.pop("version", "1.0.0"),
                handler=handler,
                **kw,
            )
        )

    def echo(rt: AgentRuntime) -> dict[str, Any]:
        calls.executed += 1
        return {"echo": rt.call_tool("test.echo", {"n": 1})}

    reg("echo", echo, allowed_tools=frozenset({"test.echo"}))

    def secret_args(rt: AgentRuntime) -> dict[str, Any]:
        rt.call_tool(
            "test.echo",
            {
                "password": "hunter2",
                "api_key": "sk-secret",
                "note": "ok",
                "auth": "Bearer abc.def.ghi",
            },
        )
        return {"token": "should-not-persist", "fine": 1}

    reg("secret_args", secret_args, allowed_tools=frozenset({"test.echo"}))
    reg("not_allowlisted", lambda rt: rt.call_tool("test.echo", {}), allowed_tools=frozenset())
    reg("unknown_tool", lambda rt: rt.call_tool("no.such.tool", {}), allowed_tools=frozenset())
    reg(
        "needs_inventory",
        lambda rt: rt.call_tool("test.stock", {}),
        allowed_tools=frozenset({"test.stock"}),
    )
    reg(
        "broken_tool",
        lambda rt: rt.call_tool("test.broken", {}),
        allowed_tools=frozenset({"test.broken"}),
    )

    def crash(rt: AgentRuntime) -> dict[str, Any]:
        raise RuntimeError("internal detail: password=hunter2 at /srv/app.py")

    reg("crash", crash)

    def flaky(rt: AgentRuntime) -> dict[str, Any]:
        """Fails on the first attempt AFTER proposing, succeeds on the retry: proves a retry adds no second proposal."""
        calls.executed += 1
        rt.propose("example.change", "Change something (test)", {"x": 1}, dedupe_key="only-once")
        if rt.attempt == 1:
            raise RuntimeError("transient")
        return {"attempt": rt.attempt}

    reg("flaky", flaky, proposable_actions={"example.change": None})

    def always_fails(rt: AgentRuntime) -> dict[str, Any]:
        raise RuntimeError("nope")

    reg("always_fails", always_fails)

    def proposer(rt: AgentRuntime) -> dict[str, Any]:
        rt.propose("example.change", "Do the thing (test)", {"amount": 5})
        rt.propose("example.refund", "Refund (test)", {"amount": 9})
        return {"proposed": 2}

    reg(
        "proposer",
        proposer,
        proposable_actions={"example.change": None, "example.refund": Perm.REFUND_APPROVE},
    )
    reg(
        "undeclared_proposal",
        lambda rt: rt.propose("not.declared", "x", {}) and {},
        proposable_actions={"example.change": None},
    )

    def slow(rt: AgentRuntime) -> dict[str, Any]:
        calls.executed += 1
        time.sleep(0.6)  # keeps the first request's transaction open so a second one can overlap it
        return {"slow": True}

    reg("slow", slow)
    reg(
        "secret_summary",
        lambda rt: {
            "id": str(rt.propose("example.change", "token Bearer abc.def.ghi-secret", {}).id)
        },
        proposable_actions={"example.change": None},
    )
    reg(
        "advisor",
        lambda rt: {"id": str(rt.propose("example.note", "Consider this (test)", {"k": 1}).id)},
        proposable_actions={"example.note": ActionSpec(None, "advisory")},
    )
    reg(
        "mixed_risk",
        lambda rt: {
            "a": str(rt.propose("example.note", "Advisory (test)", {"k": 2}).id),
            "c": str(rt.propose("example.change", "Consequential (test)", {"k": 3}).id),
        },
        proposable_actions={
            "example.note": ActionSpec(None, "advisory"),
            "example.change": ActionSpec(None, "consequential"),
        },
    )
    reg("disabled", echo, allowed_tools=frozenset({"test.echo"}), enabled=False)
    return registry


@dataclass(frozen=True)
class AG:
    api: Api
    world: World
    database: Database
    registry: AgentRegistry
    calls: Calls
    keys: KeyPair
    manager_a2: Person  # branch manager at A2 only
    admin: Connection

    def enable(self, *agent_keys: str, org: uuid.UUID | None = None, enabled: bool = True) -> None:
        """Arrange the owner's opt-in directly (owner-level connection, bypasses RLS on purpose)."""
        for key_ in agent_keys:
            self.admin.execute(
                text(
                    "INSERT INTO salonos.agent_organization_settings (organization_id, agent_key, enabled) "
                    "VALUES (:o, :a, :e) ON CONFLICT (organization_id, agent_key) DO UPDATE SET enabled = :e"
                ),
                {"o": org or self.world.org_a, "a": key_, "e": enabled},
            )
        self.admin.commit()

    def run_url(self, branch: uuid.UUID | None = None, run: Any = None, tail: str = "") -> str:
        if run is None:
            return self.api.url(f"/branches/{branch}/agent-runs")
        return self.api.url(f"/agent-runs/{run}{tail}")

    def create(
        self,
        who: Person,
        agent: str,
        *,
        branch: uuid.UUID | None = None,
        idem: str | None = None,
        input_data: dict[str, Any] | None = None,
        org: uuid.UUID | None = None,
    ) -> Any:
        url = self.run_url(branch or self.world.branch_a1)
        if org is not None:
            url = url.replace(str(self.world.org_a), str(org))
        return self.api.client.post(
            url,
            headers={**auth(self.keys, who), "Idempotency-Key": idem or key()},
            json={"agent_key": agent, "input": input_data or {}},
        )

    def execute(self, who: Person, run_id: Any) -> Any:
        return self.api.post(who, f"/agent-runs/{run_id}/execute")

    def start(self, who: Person, agent: str, **kw: Any) -> dict[str, Any]:
        """Create and execute a run through the API; return the executed run."""
        created = self.create(who, agent, **kw)
        assert created.status_code in (200, 201), created.text
        done = self.execute(who, created.json()["id"])
        assert done.status_code == 200, done.text
        return dict(done.json())


@pytest.fixture
def ag(
    client: TestClient, keys: KeyPair, database: Database, world: World, admin: Connection
) -> Iterator[AG]:
    calls = Calls()
    registry = build_test_registry(calls)
    client.app.dependency_overrides[get_registry] = lambda: registry  # type: ignore[attr-defined]
    manager_a2 = _person(admin, "manager_a2")
    _grant(admin, manager_a2, world.org_a, "branch_manager", world.branch_a2)
    admin.commit()
    fixture = AG(
        Api(client, keys, world.org_a), world, database, registry, calls, keys, manager_a2, admin
    )
    fixture.enable(*(a.key for a in registry.agents()))  # every test agent is opted in for org A
    yield fixture
    client.app.dependency_overrides.pop(get_registry, None)  # type: ignore[attr-defined]
