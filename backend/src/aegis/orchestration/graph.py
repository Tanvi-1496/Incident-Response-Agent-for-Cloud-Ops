"""The investigation graph.

    load_context → triage ─┬─ infrastructure ─┐
                           ├─ logs ───────────┼─ correlate → rca → conclude
                           └─ deployments ────┘        (rca → tribunal → conclude)

Specialists run in parallel (LangGraph ``Send``) and fan back in through state reducers. Each node has a
timeout and a retry policy; the whole run is check-pointed to Postgres so it can be inspected and replayed.
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy, Send

from aegis.agents.specialists import FOCUS_TO_SPECIALIST, SPECIALISTS
from aegis.llm import BudgetExceeded
from aegis.orchestration import nodes
from aegis.orchestration.state import InvestigationState, SpecialistInput
from aegis.telemetry.catalogue import TemplateError

# Retry transient failures only. Validation, template and budget errors are deterministic: retrying wastes money.
_NO_RETRY = (TemplateError, BudgetExceeded, ValueError, KeyError, TypeError, AssertionError)
RETRY = RetryPolicy(max_attempts=2, initial_interval=1.0, retry_on=lambda e: not isinstance(e, _NO_RETRY))


def dispatch(state: InvestigationState) -> list[Send]:
    """Fan out to every specialist, ordered by the triage's investigation focus."""
    focus = state["triage"].get("investigation_focus", [])
    order: list[str] = []
    for f in focus:
        name = FOCUS_TO_SPECIALIST.get(f)
        if name and name not in order:
            order.append(name)
    order += [n for n in SPECIALISTS if n not in order]
    return [
        Send(
            "specialist",
            SpecialistInput(
                name=n,
                incident_id=state["incident_id"],
                context=state["context"],
                triage=state["triage"],
                window=state["window"],
            ),
        )
        for n in order
    ]


def build_graph() -> StateGraph[InvestigationState, Any, Any, Any]:
    g: StateGraph[InvestigationState, Any, Any, Any] = StateGraph(InvestigationState)
    g.add_node("load_context", nodes.load_context, retry_policy=RETRY, timeout=30)
    g.add_node("triage", nodes.triage_node, retry_policy=RETRY, timeout=180)
    g.add_node("specialist", nodes.specialist_node, retry_policy=RETRY, timeout=240)  # type: ignore[arg-type]
    g.add_node("correlate", nodes.correlate_node, timeout=30)
    g.add_node("rca", nodes.rca_node, retry_policy=RETRY, timeout=240)
    g.add_node("tribunal", nodes.tribunal_node, retry_policy=RETRY, timeout=240)
    g.add_node("knowledge", nodes.knowledge_node, retry_policy=RETRY, timeout=120)
    g.add_node("conclude", nodes.conclude_node, retry_policy=RETRY, timeout=30)
    g.add_edge(START, "load_context")
    g.add_edge("load_context", "triage")
    g.add_conditional_edges("triage", dispatch, ["specialist"])
    g.add_edge("specialist", "correlate")
    g.add_edge("correlate", "rca")
    g.add_edge("rca", "tribunal")
    g.add_edge("tribunal", "knowledge")
    g.add_edge("knowledge", "conclude")
    g.add_edge("conclude", END)
    return g
