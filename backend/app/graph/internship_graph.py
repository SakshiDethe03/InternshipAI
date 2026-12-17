import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from langgraph.graph import StateGraph, START, END

try:
    from db.checkpointer import SQLiteCheckpointSaver
except ModuleNotFoundError:
    from app.db.checkpointer import SQLiteCheckpointSaver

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
    existing = state.get("internships")
    if existing:
        return {"internships": existing}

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

checkpointer = SQLiteCheckpointSaver()
graph = builder.compile(checkpointer=checkpointer)


def _list_checkpointer_threads() -> List[str]:
    """Lists all persisted or in-memory thread IDs in the active checkpointer."""
    if hasattr(checkpointer, "list_thread_ids"):
        return checkpointer.list_thread_ids()
    storage = getattr(checkpointer, "storage", {})
    return list(storage.keys())


def find_active_thread_for_application(application_id: str):
    """
    Scans the checkpointer storage for an active thread paused at an HITL interrupt
    for the specified application_id.
    """
    clean_id = application_id.strip()
    for thread_id in _list_checkpointer_threads():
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


# =========================
# Live Dashboard Workflow Runner & Tracking
# =========================

_workflow_runs_lock = threading.Lock()
_workflow_runs: Dict[str, Dict[str, Any]] = {}


def _internship_dict_to_model(record: Dict[str, Any]):
    """Converts a persisted SQLite internship dict into a canonical Internship model."""
    try:
        from schemas.internship import Internship
    except ModuleNotFoundError:
        from app.schemas.internship import Internship

    now_iso = datetime.now(timezone.utc).isoformat()
    return Internship(
        internship_id=record["internship_id"],
        source_name=record.get("source_name") or "internal",
        source_listing_id=record.get("source_listing_id"),
        internship_title=record["internship_title"],
        company_name=record["company_name"],
        description=record.get("description") or "",
        required_skills=record.get("required_skills") or [],
        eligibility_criteria=record.get("eligibility_criteria"),
        location=record.get("location") or "Remote",
        work_mode=record.get("work_mode"),
        stipend=record.get("stipend"),
        duration=record.get("duration"),
        posted_at=record.get("posted_at") or now_iso,
        application_deadline=record.get("application_deadline"),
        application_url=record.get("application_url"),
        original_listing_url=record.get("original_listing_url"),
        verification_status=record.get("verification_status") or "UNVERIFIED",
        company_verification_status=record.get("company_verification_status") or "UNVERIFIED",
        listing_verification_status=record.get("listing_verification_status") or "UNVERIFIED",
        verification_reason=record.get("verification_reason"),
        trust_evidence=record.get("trust_evidence") or {},
        risk_indicators=record.get("risk_indicators") or [],
        trust_confidence=float(record.get("confidence") or 0.0),
    )


def _summarize_snapshot(thread_id: str, snapshot: Any) -> Dict[str, Any]:
    """Builds a JSON-serializable summary of a LangGraph thread snapshot."""
    values = getattr(snapshot, "values", {}) or {}
    tasks = getattr(snapshot, "tasks", ()) or ()
    pending_interrupts = []

    for task in tasks:
        for intr in getattr(task, "interrupts", []):
            val = getattr(intr, "value", None)
            if isinstance(val, dict):
                pending_interrupts.append({
                    "application_id": val.get("application_id"),
                    "internship_id": val.get("internship_id"),
                    "verification_status": val.get("verification_status"),
                    "verification_reason": val.get("verification_reason"),
                })

    apps_dict = values.get("application_data") or {}
    submitted_dict = values.get("submitted_applications") or {}
    blocked_dict = values.get("blocked_internships") or {}
    wf_status = values.get("workflow_status")

    if pending_interrupts:
        status = "AWAITING_APPROVAL"
    elif wf_status == "TRUST_VERIFICATION_BLOCKED":
        status = "BLOCKED_TRUST"
    elif wf_status == "NO_SUITABLE_INTERNSHIPS":
        status = "NO_MATCHES"
    else:
        status = "COMPLETED"

    return {
        "thread_id": thread_id,
        "status": status,
        "workflow_status": wf_status,
        "workflow_message": values.get("workflow_message"),
        "pending_interrupts": pending_interrupts,
        "applications_created": [
            getattr(a, "application_id", str(a)) for a in apps_dict.values()
        ],
        "submitted_applications": [
            {
                "internship_id": k,
                "application_id": getattr(v, "application_id", None),
                "status": getattr(v, "status", None),
                "submission_mode": getattr(v, "submission_mode", "mock"),
                "message": getattr(v, "message", None),
            }
            for k, v in submitted_dict.items()
        ],
        "blocked_internships": list(blocked_dict.keys()),
        "next": list(snapshot.next) if getattr(snapshot, "next", None) else [],
    }


def _execute_graph_run(
    thread_id: str,
    initial_state: Dict[str, Any],
) -> Dict[str, Any]:
    """Executes graph.invoke and stores structured run status."""
    config = {"configurable": {"thread_id": thread_id}}
    try:
        graph.invoke(initial_state, config)
        snapshot = graph.get_state(config)
        summary = _summarize_snapshot(thread_id, snapshot)
        summary["finished_at"] = datetime.now(timezone.utc).isoformat()
        with _workflow_runs_lock:
            existing = _workflow_runs.get(thread_id, {})
            summary["started_at"] = existing.get("started_at")
            summary["target_internship_ids"] = existing.get("target_internship_ids", [])
            summary["autonomous_mode"] = existing.get("autonomous_mode", False)
            _workflow_runs[thread_id] = summary
        return summary
    except Exception as exc:
        err_summary = {
            "thread_id": thread_id,
            "status": "FAILED",
            "error": str(exc),
            "workflow_message": f"Workflow execution failed: {exc}",
            "pending_interrupts": [],
            "applications_created": [],
            "submitted_applications": [],
            "blocked_internships": [],
            "finished_at": datetime.now(timezone.utc).isoformat(),
        }
        with _workflow_runs_lock:
            existing = _workflow_runs.get(thread_id, {})
            err_summary["started_at"] = existing.get("started_at")
            err_summary["target_internship_ids"] = existing.get("target_internship_ids", [])
            err_summary["autonomous_mode"] = existing.get("autonomous_mode", False)
            _workflow_runs[thread_id] = err_summary
        return err_summary


def start_workflow_run(
    resume: Any,
    internship_ids: Optional[List[str]] = None,
    internships: Optional[List[Any]] = None,
    autonomous_mode: bool = False,
    thread_id: Optional[str] = None,
    db_path: Optional[str] = None,
    background: bool = True,
) -> Dict[str, Any]:
    """
    Triggers a live LangGraph execution run from the dashboard or API.
    If internship_ids are specified, loads those exact opportunities from SQLite.
    When background=True, executes asynchronously and returns RUNNING state with thread_id.
    """
    try:
        from db.repository import get_application_repository
    except ModuleNotFoundError:
        from app.db.repository import get_application_repository

    resolved_tid = (thread_id or f"dash-run-{uuid.uuid4().hex[:8]}").strip()
    resolved_internships = list(internships) if internships else []
    target_ids: List[str] = list(internship_ids) if internship_ids else []

    if target_ids and not resolved_internships:
        repo = get_application_repository(db_path=db_path)
        for iid in target_ids:
            rec = repo.get_internship_by_id(iid)
            if not rec:
                raise ValueError(f"Internship '{iid}' not found in repository.")
            resolved_internships.append(_internship_dict_to_model(rec))

    initial_state: Dict[str, Any] = {
        "resume": resume,
        "autonomous_mode": bool(autonomous_mode),
    }
    if resolved_internships:
        initial_state["internships"] = resolved_internships
        target_ids = [i.internship_id for i in resolved_internships]

    run_record = {
        "thread_id": resolved_tid,
        "status": "RUNNING",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "target_internship_ids": target_ids,
        "autonomous_mode": bool(autonomous_mode),
        "pending_interrupts": [],
        "applications_created": [],
        "submitted_applications": [],
        "blocked_internships": [],
    }
    with _workflow_runs_lock:
        _workflow_runs[resolved_tid] = run_record

    if background:
        worker = threading.Thread(
            target=_execute_graph_run,
            args=(resolved_tid, initial_state),
            daemon=True,
        )
        worker.start()
        return dict(run_record)

    return _execute_graph_run(resolved_tid, initial_state)


def get_workflow_run_status(thread_id: str) -> Optional[Dict[str, Any]]:
    """
    Returns the latest status of a tracked workflow run, refreshing live snapshot
    from LangGraph checkpointer if it has moved forward via HITL resume.
    """
    clean_tid = thread_id.strip()
    with _workflow_runs_lock:
        record = _workflow_runs.get(clean_tid)
        record_copy = dict(record) if record else None

    if record_copy is None:
        # Check if thread exists directly in persistent checkpointer storage
        if clean_tid in _list_checkpointer_threads():
            snapshot = graph.get_state({"configurable": {"thread_id": clean_tid}})
            return _summarize_snapshot(clean_tid, snapshot)
        return None

    if record_copy.get("status") in ("RUNNING", "FAILED"):
        return record_copy

    # Refresh state from LangGraph checkpointer in case HITL approve/reject resumed it
    try:
        snapshot = graph.get_state({"configurable": {"thread_id": clean_tid}})
        refreshed = _summarize_snapshot(clean_tid, snapshot)
        refreshed["started_at"] = record_copy.get("started_at")
        refreshed["finished_at"] = record_copy.get("finished_at")
        refreshed["target_internship_ids"] = record_copy.get("target_internship_ids", [])
        refreshed["autonomous_mode"] = record_copy.get("autonomous_mode", False)
        with _workflow_runs_lock:
            _workflow_runs[clean_tid] = refreshed
        return refreshed
    except Exception:
        return record_copy


def list_workflow_runs() -> List[Dict[str, Any]]:
    """Lists all tracked workflow runs and persisted paused threads, newest first."""
    with _workflow_runs_lock:
        thread_ids = list(_workflow_runs.keys())
    persisted_ids = _list_checkpointer_threads()
    combined_ids = list(dict.fromkeys(list(reversed(thread_ids)) + list(reversed(persisted_ids))))
    runs = []
    for tid in combined_ids:
        info = get_workflow_run_status(tid)
        if info:
            runs.append(info)
    return runs


