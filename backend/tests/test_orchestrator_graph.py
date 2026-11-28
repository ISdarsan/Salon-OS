"""The LangGraph engine: same answers as the classic loop, no checkpointer or tables, tracing forced off, no outside connection."""

from __future__ import annotations

import socket
import subprocess
import sys
from typing import Any

import pytest
from sqlalchemy import text

from app.services.agents.business import orchestrator as orch
from tests.agent_business_helpers import checked, run_agent
from tests.agent_helpers import AG

A = "orchestrator"
ALL = ["inventory", "scheduling", "quality", "customer_experience"]


def _run(
    ag: AG, engine: str, monkeypatch: pytest.MonkeyPatch, request: dict[str, Any]
) -> dict[str, Any]:
    monkeypatch.setattr(orch, "current_engine", lambda: engine)
    return checked(run_agent(ag, ag.world.manager_a1, A, request))


def _shape(result: dict[str, Any]) -> dict[str, Any]:
    """Everything the engines must agree on (the engine name and the graph path are the only intended differences)."""
    return {
        "outcome": result["outcome"],
        "routing": result["routing"],
        "agents": [(i["agent"], i["status"], i["proposals"]) for i in result["invoked"]],
        "conflicts": sorted(c["code"] for c in result["conflicts"]),
        "proposal_count": result["proposal_count"],
        "results": sorted(result["results"]),
    }


def test_the_graph_engine_reports_its_path_and_the_classic_engine_reports_none(
    ag: AG, monkeypatch: pytest.MonkeyPatch
) -> None:
    graph = _run(ag, "graph", monkeypatch, {"goal": "branch_briefing"})
    assert graph["engine"] == "graph"
    path = graph["graph_path"]
    assert path[0] == "prepare" and path[-1] == "assemble"
    assert [p for p in path if p in ALL] == ALL  # every specialist, once, in the registered order
    assert (
        path.index("conflict_check") < path.index("synthesise") < path.index("escalation_and_trace")
    )
    classic = _run(ag, "classic", monkeypatch, {"goal": "branch_briefing"})
    assert classic["engine"] == "classic" and classic["graph_path"] == []


@pytest.mark.parametrize("goal", ["branch_briefing", "stock_and_schedule_readiness"])
def test_both_engines_give_the_same_result_for_the_same_goal(
    ag: AG, monkeypatch: pytest.MonkeyPatch, goal: str
) -> None:
    classic = _run(ag, "classic", monkeypatch, {"goal": goal})
    graph = _run(ag, "graph", monkeypatch, {"goal": goal})
    assert _shape(graph) == _shape(classic)


def test_an_unsupported_request_ends_the_graph_at_the_first_step(
    ag: AG, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.agents.business import orchestrator_graph as g

    st = orch.OrchestrationState(
        params=orch.OrchestratorInput(request="please transfer money"),
        asked="please transfer money",
    )
    st.output = {
        "outcome": "unsupported"
    }  # what step_prepare sets for a request no agent can answer
    assert (
        g._after_prepare({"st": st, "visited": []}) == "end"
    )  # the graph stops there: nothing else runs


def test_the_graph_has_no_checkpointer_and_creates_no_tables(
    ag: AG, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.agents.business import orchestrator_graph as g

    assert g.compiled().checkpointer is None
    tables = "SELECT table_schema || '.' || table_name FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog','information_schema')"
    before = {r[0] for r in ag.admin.execute(text(tables))}
    _run(ag, "graph", monkeypatch, {"goal": "branch_briefing"})
    after = {r[0] for r in ag.admin.execute(text(tables))}
    assert after == before
    assert not [t for t in after if "checkpoint" in t.lower()]


def test_the_graph_never_pauses_for_an_approval(ag: AG, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services.agents.business import orchestrator_graph as g

    assert not g.compiled().interrupt_before_nodes and not g.compiled().interrupt_after_nodes
    decided = "SELECT count(*) FROM salonos.agent_proposals WHERE lower(status) NOT IN ('pending')"
    before = ag.admin.execute(text(decided)).scalar_one()
    ag.admin.rollback()
    result = _run(ag, "graph", monkeypatch, {"goal": "branch_briefing"})
    after = ag.admin.execute(text(decided)).scalar_one()
    ag.admin.rollback()
    # it ends with the proposals written and waiting; the graph decided and executed nothing
    assert result["outcome"] in {"complete", "partial"}
    assert after == before


def test_tracing_is_forced_off_whatever_the_environment_says() -> None:
    code = (
        "import os;"
        "os.environ.update(LANGSMITH_TRACING='true', LANGCHAIN_TRACING_V2='true', LANGSMITH_API_KEY='x', LANGCHAIN_API_KEY='x',"
        " LANGSMITH_ENDPOINT='https://example.invalid');"
        "import app.services.agents.business.orchestrator_graph as g;"
        "import sys;"
        "bad=[k for k in ('LANGSMITH_TRACING','LANGCHAIN_TRACING_V2','LANGSMITH_TRACING_V2','LANGCHAIN_TRACING') if os.environ.get(k)!='false'];"
        "keys=[k for k in ('LANGSMITH_API_KEY','LANGCHAIN_API_KEY','LANGSMITH_ENDPOINT') if k in os.environ];"
        "from langsmith.utils import tracing_is_enabled;"
        "print('BAD',bad,'KEYS',keys,'ENABLED',tracing_is_enabled())"
    )
    out = subprocess.run(  # noqa: S603 - fixed arguments, our own interpreter
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=120
    ).stdout
    assert "BAD []" in out and "KEYS []" in out and "ENABLED False" in out


def test_running_the_graph_makes_no_connection_outside_this_computer(
    ag: AG, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts: list[object] = []
    real_connect = socket.socket.connect

    def watch(self: socket.socket, address: object) -> None:
        host = address[0] if isinstance(address, tuple) else address
        if (
            isinstance(host, str)
            and host not in {"127.0.0.1", "::1", "localhost"}
            and not host.startswith("/")
        ):
            attempts.append(address)
            raise OSError("outside connection blocked by the test")
        real_connect(self, address)  # type: ignore[arg-type]

    monkeypatch.setattr(socket.socket, "connect", watch)
    monkeypatch.setattr(socket, "getaddrinfo", _only_local(socket.getaddrinfo, attempts))
    _run(ag, "graph", monkeypatch, {"goal": "branch_briefing"})
    assert attempts == []


def _only_local(real: Any, attempts: list[object]) -> Any:
    def guarded(host: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(host, str) and host not in {"127.0.0.1", "::1", "localhost", ""}:
            attempts.append(host)
            raise OSError("name lookup blocked by the test")
        return real(host, *args, **kwargs)

    return guarded
