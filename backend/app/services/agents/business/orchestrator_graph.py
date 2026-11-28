"""The Orchestrator as a LangGraph state graph (Phase 2 of the final build; owner-approved, supersedes D-008).

What LangGraph does here, and what it deliberately does not:

* It SEQUENCES the same step functions the classic engine runs (`orchestrator.step_*`): routing, one node per specialist
  agent, the conflict check, the model's synthesis, the case oversight (conflicts, escalations, trace) and the assembly of the
  result. Every node calls the existing runtime, so enablement, kill switch, permissions, branch scope, the LLM gateway
  (Ollama), proposals, approvals and the deterministic executor are exactly what they were. Code still decides facts.
* The graph ENDS when the proposals are written and waiting for a person. Approval and execution stay in the existing database
  flow; there are no interrupts and no human-in-the-loop nodes.
* NO CHECKPOINTER: the graph is compiled without one, so LangGraph creates no tables and stores nothing. Persistent state lives
  only in the existing case, run and proposal tables.
* NO TRACING: LangSmith / LangChain tracing is forced off below, before LangGraph is imported, and
  `tests/test_orchestrator_graph.py` proves no outside connection is made while the graph runs.
* It is selectable: `ORCHESTRATOR_ENGINE=classic|graph` (default in `app/core/config.py`; see docs/master/orchestrator-graph.md).
"""

from __future__ import annotations

import operator
import os
from typing import Annotated, Any, TypedDict

# Forced off in code, before LangGraph / LangChain are imported: whatever the environment says, nothing is traced or sent.
for _name in (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING",
    "LANGCHAIN_TRACING_V2",
):
    os.environ[_name] = "false"
for _name in (
    "LANGSMITH_API_KEY",
    "LANGCHAIN_API_KEY",
    "LANGSMITH_ENDPOINT",
    "LANGCHAIN_ENDPOINT",
    "LANGSMITH_PROJECT",
    "LANGCHAIN_PROJECT",
):
    os.environ.pop(_name, None)

from langchain_core.runnables import RunnableConfig  # noqa: E402
from langgraph.graph import END, START, StateGraph  # noqa: E402

from app.services.agents.business import orchestrator as o  # noqa: E402
from app.services.agents.runtime import AgentRuntime  # noqa: E402

SPECIALISTS = tuple(o.ORDER)  # one node per registered specialist agent


class GraphState(TypedDict):
    st: o.OrchestrationState
    visited: Annotated[list[str], operator.add]


def _rt(config: RunnableConfig) -> AgentRuntime:
    rt = config["configurable"]["rt"]
    assert isinstance(rt, AgentRuntime)  # noqa: S101
    return rt


def _prepare(state: GraphState, config: RunnableConfig) -> dict[str, Any]:
    o.step_prepare(_rt(config), state["st"])
    return {"visited": ["prepare"]}


def _dispatch(state: GraphState) -> dict[str, Any]:
    """Routing node: nothing to do itself; the conditional edge after it picks the next specialist from the route."""
    return {"visited": ["route"]}


def _specialist(key: str):  # type: ignore[no-untyped-def]
    def node(state: GraphState, config: RunnableConfig) -> dict[str, Any]:
        st = state["st"]
        agent_key, why, question = st.route[len(st.invoked)]
        assert agent_key == key  # noqa: S101 - the router sent us here
        o.step_agent(_rt(config), st, agent_key, why, question)
        return {"visited": [key]}

    node.__name__ = f"agent_{key}"
    return node


def _check(state: GraphState) -> dict[str, Any]:
    o.step_check(state["st"])
    return {"visited": ["conflict_check"]}


def _synthesise(state: GraphState, config: RunnableConfig) -> dict[str, Any]:
    o.step_synthesise(_rt(config), state["st"])
    return {"visited": ["synthesise"]}


def _oversight(state: GraphState, config: RunnableConfig) -> dict[str, Any]:
    o.step_oversight(_rt(config), state["st"])
    return {"visited": ["escalation_and_trace"]}


def _assemble(state: GraphState, config: RunnableConfig) -> dict[str, Any]:
    st = state["st"]
    st.engine = "graph"
    st.graph_path = [*state["visited"], "assemble"]
    o.step_assemble(_rt(config), st)
    return {"visited": ["assemble"]}


def _after_prepare(state: GraphState) -> str:
    return "end" if state["st"].output is not None else "route"


def _next_specialist(state: GraphState) -> str:
    st = state["st"]
    done = len(st.invoked)
    return st.route[done][0] if done < len(st.route) else "conflict_check"


def build_graph() -> Any:
    graph: StateGraph[GraphState] = StateGraph(GraphState)
    graph.add_node("prepare", _prepare)
    graph.add_node("route", _dispatch)
    for key in SPECIALISTS:
        graph.add_node(key, _specialist(key))
    graph.add_node("conflict_check", _check)
    graph.add_node("synthesise", _synthesise)
    graph.add_node("escalation_and_trace", _oversight)
    graph.add_node("assemble", _assemble)
    graph.add_edge(START, "prepare")
    graph.add_conditional_edges("prepare", _after_prepare, {"end": END, "route": "route"})
    graph.add_conditional_edges(
        "route",
        _next_specialist,
        {**{k: k for k in SPECIALISTS}, "conflict_check": "conflict_check"},
    )
    for key in SPECIALISTS:
        graph.add_edge(key, "route")
    graph.add_edge("conflict_check", "synthesise")
    graph.add_edge("synthesise", "escalation_and_trace")
    graph.add_edge("escalation_and_trace", "assemble")
    graph.add_edge("assemble", END)
    return graph.compile(
        checkpointer=None
    )  # no checkpointer: LangGraph writes no tables and keeps no state


_COMPILED: Any = None


def compiled() -> Any:
    global _COMPILED
    if _COMPILED is None:
        _COMPILED = build_graph()
    return _COMPILED


def run_graph(rt: AgentRuntime) -> dict[str, Any]:
    st = o.new_state(rt)
    final = compiled().invoke({"st": st, "visited": []}, config={"configurable": {"rt": rt}})
    out = final["st"].output
    assert out is not None  # noqa: S101
    return out  # type: ignore[no-any-return]


def mermaid() -> str:
    """The graph as a Mermaid diagram (used to produce docs/master/orchestrator-graph.md)."""
    return str(compiled().get_graph().draw_mermaid())
