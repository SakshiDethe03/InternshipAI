from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import MemorySaver

from state.agent_state import AIApplicationAgentState

from tools.search_internships import search_internships
from nodes.search_result_node import (
    search_result_node,
    search_result_router,
)
from nodes.trust_node import (
    trust_evaluation_node,
    trust_router,
    blocked_trust_node,
)
from nodes.eligibility_node import eligibility_node
from nodes.jd_matching_node import jd_matching_node
from nodes.match_decision_node import (
    match_decision_node,
    match_decision_router,
)
from nodes.rejected_results_node import rejected_results_node
from nodes.application_writer_node import application_writer_node
from nodes.approval_node import approval_node
from nodes.submission_node import submission_node


def search_node(state: AIApplicationAgentState):
    internships = search_internships()

    return {"internships": internships}


def approval_router(state: AIApplicationAgentState):
    """Route the graph based on user approval."""

    approval_status = state["approval_status"]

    for status in approval_status.values():
        if status == "APPROVED":
            return "submit"

    return "end"


builder = StateGraph(AIApplicationAgentState)


# =========================
# Nodes
# =========================

builder.add_node("search", search_node)
builder.add_node("search_result", search_result_node)
builder.add_node("trust_evaluation", trust_evaluation_node)
builder.add_node("blocked_trust", blocked_trust_node)
builder.add_node("eligibility", eligibility_node)
builder.add_node("jd_matching", jd_matching_node)
builder.add_node("match_decision", match_decision_node)
builder.add_node("rejected_results", rejected_results_node)
builder.add_node("application_writer", application_writer_node)
builder.add_node("approval", approval_node)
builder.add_node("submit", submission_node)


# =========================
# Main Flow
# =========================

builder.add_edge(START, "search")
builder.add_edge("search", "search_result")

# =========================
# Search Result Routing
# =========================

builder.add_conditional_edges(
    "search_result",
    search_result_router,
    {
        "found": "trust_evaluation",
        "not_found": END,
    },
)

# =========================
# Trust Verification Routing
# =========================

builder.add_conditional_edges(
    "trust_evaluation",
    trust_router,
    {
        "proceed": "eligibility",
        "blocked": "blocked_trust",
    },
)

builder.add_edge("blocked_trust", END)

builder.add_edge("eligibility", "jd_matching")
builder.add_edge("jd_matching", "match_decision")

# =========================
# Match Decision Routing
# =========================

builder.add_conditional_edges(
    "match_decision",
    match_decision_router,
    {
        "accepted": "application_writer",
        "rejected": "rejected_results",
    },
)

builder.add_edge("rejected_results", END)
builder.add_edge("application_writer", "approval")


# =========================
# Approval Routing
# =========================

builder.add_conditional_edges(
    "approval",
    approval_router,
    {
        "submit": "submit",
        "end": END,
    },
)


# =========================
# Submission → END
# =========================

builder.add_edge("submit", END)


# =========================
# Checkpointer & Compile
# =========================

checkpointer = MemorySaver()
graph = builder.compile(checkpointer=checkpointer)


def find_active_thread_for_application(application_id: str):
    """
    Scans the checkpointer storage for an active thread paused at an HITL interrupt
    for the specified application_id.
    """
    clean_id = application_id.strip()
    storage = getattr(checkpointer, "storage", {})
    for thread_id in list(storage.keys()):
        config = {"configurable": {"thread_id": thread_id}}
        try:
            snapshot = graph.get_state(config)
            if snapshot.tasks:
                for task in snapshot.tasks:
                    for interrupt_obj in getattr(task, "interrupts", []):
                        val = getattr(interrupt_obj, "value", None)
                        if isinstance(val, dict) and val.get("application_id") == clean_id:
                            return thread_id, interrupt_obj
        except Exception:
            continue
    return None, None


def resume_workflow_for_application(application_id: str, decision: str):
    """
    Resumes an active LangGraph execution thread paused at approval_node
    for the given application_id using Command(resume=decision).
    """
    from langgraph.types import Command

    clean_id = application_id.strip()
    clean_decision = decision.strip().upper()

    thread_id, interrupt_obj = find_active_thread_for_application(clean_id)
    if not thread_id:
        return None

    config = {"configurable": {"thread_id": thread_id}}
    command_val = "YES" if clean_decision in ["YES", "APPROVED"] else "NO"

    graph.invoke(Command(resume=command_val), config)
    updated_snapshot = graph.get_state(config)
    remaining_interrupts = (
        any(t.interrupts for t in updated_snapshot.tasks)
        if updated_snapshot.tasks
        else False
    )

    return {
        "thread_id": thread_id,
        "resumed": True,
        "decision": command_val,
        "remaining_interrupts": remaining_interrupts,
        "next": list(updated_snapshot.next) if updated_snapshot.next else [],
    }

