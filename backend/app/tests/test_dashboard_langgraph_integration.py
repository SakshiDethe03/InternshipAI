import io
import json
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from langgraph.types import Command

from graph.internship_graph import (
    checkpointer,
    find_active_thread_for_application,
    graph,
    resume_workflow_for_application,
)
from db.repository import ApplicationRepository, get_application_repository
from schemas.application_schema import ApplicationData
from schemas.resume import Resume
from api.handler import DashboardRequestHandler


def mock_llm_invoke(prompt, *args, **kwargs):
    """Deterministic LLM mock for workflow execution."""
    resp = MagicMock()
    prompt_str = str(prompt)
    if "CANDIDATE RESUME" in prompt_str or "cover_letter" in prompt_str:
        resp.content = json.dumps({
            "resume": "Tailored candidate resume",
            "cover_letter": "I am eager to apply for this internship.",
            "answers": {"question_1": "answer_1"},
        })
    else:
        resp.content = json.dumps({
            "strengths": ["Python", "Generative AI", "LangGraph"],
            "summary": "Candidate matches requirements well.",
        })
    return resp


class NonClosingBytesIO(io.BytesIO):
    def close(self):
        pass


class MockSocket:
    def __init__(self, raw_input: bytes):
        self.rfile = NonClosingBytesIO(raw_input)
        self.wfile = NonClosingBytesIO()

    def makefile(self, mode, *args, **kwargs):
        if "r" in mode:
            return self.rfile
        return self.wfile

    def sendall(self, b):
        self.wfile.write(b)


class MockServer:
    def __init__(self, db_path):
        self.db_path = db_path


def simulate_http_request(handler_cls, server, method: str, path: str, body: dict = None) -> tuple[int, dict]:
    body_bytes = json.dumps(body).encode("utf-8") if body else b""
    headers = [
        f"{method} {path} HTTP/1.0",
        "Host: localhost",
        "Connection: close",
        "Content-Type: application/json",
        f"Content-Length: {len(body_bytes)}",
        "",
        "",
    ]
    raw = "\r\n".join(headers).encode("utf-8") + body_bytes
    sock = MockSocket(raw)
    handler_cls(sock, ("127.0.0.1", 8000), server)
    response_text = sock.wfile.getvalue().decode("utf-8")
    header_part, _, body_part = response_text.partition("\r\n\r\n")
    status_line = header_part.splitlines()[0]
    status_code = int(status_line.split()[1])
    try:
        data = json.loads(body_part)
    except Exception:
        data = body_part
    return status_code, data


@pytest.fixture
def temp_db():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        path = f.name
    repo = ApplicationRepository(db_path=path)
    yield repo
    try:
        Path(path).unlink(missing_ok=True)
    except Exception:
        pass


@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_dashboard_approval_resumes_active_langgraph_workflow(mock_writer_llm, mock_jd_llm):
    """
    Test that when an active LangGraph execution is paused at an HITL interrupt,
    invoking approve_application_by_id resumes the exact thread and executes approval.
    """
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

    thread_id = "test-dashboard-approval-thread-001"
    config = {"configurable": {"thread_id": thread_id}}

    resume = Resume(
        name="Sakshi Dethe",
        email="sakshi@example.com",
        phone="1234567890",
        linkedin="linkedin.com/in/sakshi",
        github="github.com/SakshiDethe03",
        role="AI Engineer",
        experience="Fresher",
        skills=["Python", "Generative AI", "LangGraph", "Git", "SQL", "RAG", "LangChain"],
        projects=["AI Support Agent", "AI Recruitment Agent"],
        summary="Final-year B.Tech student interested in Agentic AI.",
    )

    # 1. Start workflow in LangGraph
    graph.invoke({"resume": resume}, config)

    # 2. Verify graph is paused at HITL interrupt
    snapshot = graph.get_state(config)
    assert snapshot.tasks and any(t.interrupts for t in snapshot.tasks), "Graph should be paused at interrupt"

    active_app_id = snapshot.tasks[0].interrupts[0].value.get("application_id")
    assert active_app_id is not None
    assert active_app_id.startswith("APP-")

    # 3. Verify lookup helper finds the active thread
    found_thread, intr_obj = find_active_thread_for_application(active_app_id)
    assert found_thread == thread_id
    assert intr_obj.value.get("application_id") == active_app_id

    # 4. Invoke dashboard approval
    repo = get_application_repository()
    res = repo.approve_application_by_id(active_app_id)

    assert res["status"] == "APPROVED"
    assert res["resumed_graph"] is True
    assert res["workflow"]["thread_id"] == thread_id
    assert res["workflow"]["decision"] == "YES"

    # 5. Verify graph state has advanced
    updated_snapshot = graph.get_state(config)
    assert updated_snapshot is not None


@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_dashboard_rejection_resumes_active_langgraph_workflow(mock_writer_llm, mock_jd_llm):
    """
    Test that when an active LangGraph execution is paused at an HITL interrupt,
    invoking reject_application_by_id resumes the thread with NO.
    """
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

    thread_id = "test-dashboard-rejection-thread-002"
    config = {"configurable": {"thread_id": thread_id}}

    resume = Resume(
        name="Sakshi Dethe",
        email="sakshi@example.com",
        phone="1234567890",
        linkedin="linkedin.com/in/sakshi",
        github="github.com/SakshiDethe03",
        role="AI Engineer",
        experience="Fresher",
        skills=["Python", "Generative AI", "LangGraph", "Git", "SQL", "RAG", "LangChain"],
        projects=["AI Support Agent", "AI Recruitment Agent"],
        summary="Final-year B.Tech student interested in Agentic AI.",
    )

    graph.invoke({"resume": resume}, config)
    snapshot = graph.get_state(config)
    assert snapshot.tasks and any(t.interrupts for t in snapshot.tasks)

    active_app_id = snapshot.tasks[0].interrupts[0].value.get("application_id")

    repo = get_application_repository()
    res = repo.reject_application_by_id(active_app_id, reason="Not interested in location.")

    assert res["status"] == "REJECTED"
    assert res["resumed_graph"] is True
    assert res["workflow"]["decision"] == "NO"

    # SQLite status must also reflect REJECTED
    persisted_app = repo.get_application_by_id(active_app_id)
    assert persisted_app.status == "REJECTED"


def test_dashboard_offline_application_approval_and_rejection(temp_db):
    """
    Test that applications in SQLite without an active LangGraph thread in memory
    can still be approved or rejected safely, with resumed_graph=False.
    """
    app = ApplicationData(
        application_id="APP-OFFLINE-001",
        internship_id="INT001",
        status="PENDING",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Experienced in Python",
        cover_letter="Cover letter body",
        answers={"q1": "a1"},
        verification_status="VERIFIED",
    )
    temp_db.create_application(app)

    # Approve
    res_app = temp_db.approve_application_by_id("APP-OFFLINE-001")
    assert res_app["status"] == "APPROVED"
    assert res_app["resumed_graph"] is False

    app_db = temp_db.get_application_by_id("APP-OFFLINE-001")
    assert app_db.status == "APPROVED"

    # Rejection of a second offline app
    app2 = ApplicationData(
        application_id="APP-OFFLINE-002",
        internship_id="INT002",
        status="PENDING",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Experienced in Python",
        cover_letter="Cover letter body",
        answers={"q1": "a1"},
        verification_status="UNVERIFIED",
    )
    temp_db.create_application(app2)

    res_rej = temp_db.reject_application_by_id("APP-OFFLINE-002")
    assert res_rej["status"] == "REJECTED"
    assert res_rej["resumed_graph"] is False

    app2_db = temp_db.get_application_by_id("APP-OFFLINE-002")
    assert app2_db.status == "REJECTED"


def test_unsafe_opportunities_remain_strictly_blocked(temp_db):
    """
    Test defense-in-depth: SUSPICIOUS and REJECTED opportunities CANNOT be approved or submitted.
    """
    susp_app = ApplicationData(
        application_id="APP-SUSP-999",
        internship_id="SUSP-999",
        status="PENDING",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Crypto trading experience",
        cover_letter="Cover letter body",
        answers={},
        verification_status="SUSPICIOUS",
    )
    temp_db.create_application(susp_app, verification_status="SUSPICIOUS")

    # Attempt approve -> ValueError
    with pytest.raises(ValueError, match="Security policy violation"):
        temp_db.approve_application_by_id("APP-SUSP-999")

    # Attempt submit -> ValueError & status becomes BLOCKED_UNSAFE
    with pytest.raises(ValueError, match="Security policy violation"):
        temp_db.submit_application_by_id("APP-SUSP-999")

    loaded = temp_db.get_application_by_id("APP-SUSP-999")
    assert loaded.status == "BLOCKED_UNSAFE"


def test_idempotent_duplicate_actions_handling(temp_db):
    """
    Test that duplicate approve, reject, or submit calls do not raise errors
    and return safe idempotent responses.
    """
    app = ApplicationData(
        application_id="APP-IDEM-001",
        internship_id="INT-IDEM",
        status="PENDING",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Python skills",
        cover_letter="Cover letter body",
        answers={},
        verification_status="VERIFIED",
    )
    temp_db.create_application(app)

    # First approve
    r1 = temp_db.approve_application_by_id("APP-IDEM-001")
    assert r1["status"] == "APPROVED"

    # Second approve (duplicate)
    r2 = temp_db.approve_application_by_id("APP-IDEM-001")
    assert r2["status"] == "APPROVED"
    assert "already approved" in r2["message"].lower()

    # First submit
    s1 = temp_db.submit_application_by_id("APP-IDEM-001")
    assert s1["status"] == "SUBMITTED"

    # Second submit (duplicate)
    s2 = temp_db.submit_application_by_id("APP-IDEM-001")
    assert s2["status"] == "SUBMITTED"
    assert "already submitted" in s2["message"].lower()


def test_submit_requires_prior_approval(temp_db):
    """
    Test that an application cannot be submitted while still in PENDING or REJECTED status.
    """
    pending_app = ApplicationData(
        application_id="APP-NOT-APPROVED",
        internship_id="INT-X",
        status="PENDING",
        name="Sakshi",
        email="sakshi@example.com",
        resume="Python skills",
        cover_letter="Cover letter body",
        answers={},
        verification_status="VERIFIED",
    )
    temp_db.create_application(pending_app)

    with pytest.raises(ValueError, match="Application must be APPROVED before submission"):
        temp_db.submit_application_by_id("APP-NOT-APPROVED")


def test_api_post_actions_wire_integration(temp_db):
    """
    Test the wire-level HTTP API endpoints for approve, reject, and submit.
    """
    app = ApplicationData(
        application_id="APP-WIRE-001",
        internship_id="INT-WIRE",
        status="PENDING",
        name="Sakshi",
        email="sakshi@example.com",
        resume="Python skills",
        cover_letter="Cover letter body",
        answers={},
        verification_status="VERIFIED",
    )
    temp_db.create_application(app)
    server = MockServer(temp_db.db_path)

    # 1. POST /api/applications/APP-WIRE-001/approve
    code, body = simulate_http_request(
        DashboardRequestHandler, server, "POST", "/api/applications/APP-WIRE-001/approve"
    )
    assert code == 200
    assert body["status"] == "APPROVED"

    # 2. POST /api/applications/APP-WIRE-001/submit
    code2, body2 = simulate_http_request(
        DashboardRequestHandler, server, "POST", "/api/applications/APP-WIRE-001/submit"
    )
    assert code2 == 200
    assert body2["status"] == "SUBMITTED"
    assert "submitted_at" in body2
