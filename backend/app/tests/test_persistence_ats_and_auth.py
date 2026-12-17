import io
import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest
from langgraph.types import Command

from api.auth import DashboardAuthManager, SESSION_COOKIE_NAME
from api.handler import DashboardRequestHandler
from db.checkpointer import SQLiteCheckpointSaver
from graph.internship_graph import builder
from schemas.internship import Internship
from schemas.resume import Resume
from sources.aggregator import InternshipSourceAggregator
from sources.ashby_source import AshbySource
from sources.lever_source import LeverSource
from trust.company_verifier import CompanyVerifier
from trust.domain_verifier import DomainVerifier
from trust.listing_verifier import ListingVerifier
from trust.registry import CompanyRegistry, CompanyRegistryEntry
from schemas.trust_verification import TrustStatus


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


class MockAuthServer:
    def __init__(self, db_path: str, host: str = "127.0.0.1", auth_manager=None):
        self.db_path = db_path
        self.host = host
        self.auth_manager = auth_manager


def invoke_handler(
    method: str,
    path: str,
    body: dict = None,
    server: MockAuthServer = None,
    extra_headers: dict = None,
):
    body_bytes = json.dumps(body).encode("utf-8") if body is not None else b""
    headers = [
        f"{method} {path} HTTP/1.0",
        "Host: localhost",
        "Connection: close",
        "Content-Type: application/json",
        f"Content-Length: {len(body_bytes)}",
    ]
    if extra_headers:
        for k, v in extra_headers.items():
            headers.append(f"{k}: {v}")
    headers.extend(["", ""])
    raw = "\r\n".join(headers).encode("utf-8") + body_bytes
    sock = MockSocket(raw)
    DashboardRequestHandler(sock, ("127.0.0.1", 8000), server)
    response_text = sock.wfile.getvalue().decode("utf-8")
    header_part, _, body_part = response_text.partition("\r\n\r\n")
    status_line = header_part.splitlines()[0]
    status_code = int(status_line.split()[1])
    try:
        data = json.loads(body_part)
    except Exception:
        data = body_part
    return status_code, data, header_part


def mock_llm_invoke(prompt, *args, **kwargs):
    resp = MagicMock()
    p = str(prompt)
    if "CANDIDATE RESUME" in p or "cover_letter" in p:
        resp.content = json.dumps({
            "resume": "Tailored resume",
            "cover_letter": "Persisted across restart cover letter",
            "answers": {"q": "a"},
        })
    else:
        resp.content = json.dumps({
            "strengths": ["Python", "LangGraph"],
            "summary": "Strong match.",
        })
    return resp


@pytest.fixture
def temp_db_path(monkeypatch):
    monkeypatch.setenv("TESTING", "true")
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        path = f.name
    monkeypatch.setenv("INTERNSHIP_AI_DB_PATH", path)
    yield path
    try:
        Path(path).unlink(missing_ok=True)
    except Exception:
        pass


# =====================================================================
# 1. Persistent SQLite LangGraph Checkpointer Across Restart Tests
# =====================================================================


@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_sqlite_checkpointer_survives_server_restart(mock_writer_llm, mock_jd_llm, temp_db_path):
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

    thread_id = "restart-persistence-thread-1"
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
        projects=["AI Support Agent"],
        summary="Agentic AI candidate.",
    )

    # Boot 1: Compile first graph instance with SQLiteCheckpointSaver and pause at interrupt()
    saver_boot1 = SQLiteCheckpointSaver(db_path=temp_db_path)
    graph_boot1 = builder.compile(checkpointer=saver_boot1)
    graph_boot1.invoke({"resume": resume}, config)

    snap1 = graph_boot1.get_state(config)
    assert snap1.tasks and any(t.interrupts for t in snap1.tasks)
    app_id_before = snap1.tasks[0].interrupts[0].value["application_id"]

    # Simulate Server Restart: completely new SQLiteCheckpointSaver & compiled graph instance
    saver_boot2 = SQLiteCheckpointSaver(db_path=temp_db_path)
    graph_boot2 = builder.compile(checkpointer=saver_boot2)

    assert thread_id in saver_boot2.list_thread_ids()
    snap2 = graph_boot2.get_state(config)
    assert snap2.tasks and any(t.interrupts for t in snap2.tasks)
    assert snap2.tasks[0].interrupts[0].value["application_id"] == app_id_before

    # Resume paused workflow on the fresh Boot 2 instance
    while snap2.tasks and any(t.interrupts for t in snap2.tasks):
        graph_boot2.invoke(Command(resume="YES"), config)
        snap2 = graph_boot2.get_state(config)

    assert len(snap2.values.get("submitted_applications", {})) > 0
    for sub in snap2.values["submitted_applications"].values():
        assert sub.success is True
        assert sub.status == "SUBMITTED"

    # Cleanup thread works cleanly
    saver_boot2.delete_thread(thread_id)
    assert thread_id not in saver_boot2.list_thread_ids()


# =====================================================================
# 2. Lever & Ashby ATS Discovery Adapters Tests
# =====================================================================


def test_lever_source_mapping_and_filtering():
    sample_postings = [
        {
            "id": "lev-101",
            "text": "Generative AI Engineering Intern",
            "descriptionPlain": "Build Python and LangGraph LLM agents.",
            "categories": {"location": "San Francisco, CA", "commitment": "Intern"},
            "workplaceType": "remote",
            "createdAt": 1765929600000,
            "hostedUrl": "https://jobs.lever.co/acmeai/lev-101",
            "applyUrl": "https://jobs.lever.co/acmeai/lev-101/apply",
        },
        {
            "id": "lev-102",
            "text": "Senior Staff Accountant",
            "descriptionPlain": "Manage corporate ledger and taxes.",
            "categories": {"location": "New York, NY"},
            "hostedUrl": "https://jobs.lever.co/acmeai/lev-102",
        },
    ]

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = sample_postings

    mock_client = MagicMock(spec=httpx.Client)
    mock_client.get.return_value = mock_resp

    src = LeverSource(company_slugs=["acmeai"], client=mock_client)
    results = src.get_internships()

    assert len(results) == 1
    item = results[0]
    assert item.internship_id == "lever_acmeai_lev-101"
    assert item.source_name == "lever"
    assert item.source_listing_id == "lev-101"
    assert item.company_name == "Acmeai"
    assert item.work_mode == "Remote"
    assert "Python" in item.required_skills
    assert "LangGraph" in item.required_skills
    assert item.original_listing_url == "https://jobs.lever.co/acmeai/lev-101"
    assert item.application_url == "https://jobs.lever.co/acmeai/lev-101/apply"
    assert item.verification_status == TrustStatus.UNVERIFIED.value


def test_ashby_source_mapping_and_filtering():
    sample_payload = {
        "jobs": [
            {
                "id": "ash-555",
                "title": "ML Systems Intern",
                "descriptionHtml": "<p>Work with Python, PyTorch, and FastAPI on distributed ML systems.</p>",
                "location": "New York, NY",
                "isRemote": True,
                "publishedAt": "2026-12-10T10:00:00Z",
                "jobUrl": "https://jobs.ashbyhq.com/openlabs/ash-555",
                "applyUrl": "https://jobs.ashbyhq.com/openlabs/ash-555/application",
            },
            {
                "id": "ash-556",
                "title": "VP of Sales",
                "descriptionPlain": "Lead enterprise revenue.",
                "location": "Remote",
                "jobUrl": "https://jobs.ashbyhq.com/openlabs/ash-556",
            },
        ]
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = sample_payload

    mock_client = MagicMock(spec=httpx.Client)
    mock_client.get.return_value = mock_resp

    src = AshbySource(board_names=["openlabs"], client=mock_client)
    results = src.get_internships()

    assert len(results) == 1
    item = results[0]
    assert item.internship_id == "ashby_openlabs_ash-555"
    assert item.source_name == "ashby"
    assert item.work_mode == "Remote"
    assert "PyTorch" in item.required_skills
    assert "FastAPI" in item.required_skills
    assert item.verification_status == TrustStatus.UNVERIFIED.value


def test_aggregator_combines_lever_and_ashby_with_fault_isolation():
    failing_lever = MagicMock(spec=httpx.Client)
    failing_lever.get.side_effect = httpx.ConnectError("Connection failed")

    ashby_resp = MagicMock()
    ashby_resp.status_code = 200
    ashby_resp.json.return_value = {
        "jobs": [
            {
                "id": "ash-999",
                "title": "Agentic AI Intern",
                "descriptionPlain": "Build Python LLM agents.",
                "location": "Hybrid",
                "jobUrl": "https://jobs.ashbyhq.com/goodco/ash-999",
            }
        ]
    }
    good_ashby = MagicMock(spec=httpx.Client)
    good_ashby.get.return_value = ashby_resp

    agg = InternshipSourceAggregator([
        LeverSource(company_slugs=["badco"], client=failing_lever, fail_silently=False, max_retries=0),
        AshbySource(board_names=["goodco"], client=good_ashby),
    ])
    listings = agg.fetch_all_internships()
    assert len(listings) == 1
    assert listings[0].source_name == "ashby"


# =====================================================================
# 3. Trust Engine Support for Lever & Ashby
# =====================================================================


def test_trust_engine_verifies_and_blocks_lever_ashby_boards():
    assert DomainVerifier.extract_lever_company_slug("https://jobs.lever.co/stripe/1234") == "stripe"
    assert DomainVerifier.extract_ashby_board_name("https://jobs.ashbyhq.com/ramp/abc-def") == "ramp"

    registry = CompanyRegistry([
        CompanyRegistryEntry(
            company_name="Ramp",
            canonical_slug="ramp",
            official_domains=["ramp.com"],
            authorized_ats={"ashby": ["ramp"], "lever": ["ramp-hq"]},
        )
    ])
    verifier = CompanyVerifier(registry=registry)

    ok = verifier.verify(
        company_name="Ramp",
        source_name="ashby",
        application_url="https://jobs.ashbyhq.com/ramp/job-123",
    )
    assert ok.status == TrustStatus.VERIFIED
    assert ok.evidence["ats_platform"] == "ashby"

    spoofed = verifier.verify(
        company_name="Ramp",
        source_name="lever",
        application_url="https://jobs.lever.co/fake-ramp-jobs/job-999",
    )
    assert spoofed.status == TrustStatus.SUSPICIOUS
    assert spoofed.evidence["impersonation_risk"] is True

    bad_id = ListingVerifier.verify(
        Internship(
            internship_id="lever_test_99",
            source_name="lever",
            source_listing_id="real-id-999",
            internship_title="AI Intern",
            company_name="Ramp",
            description="Test",
            posted_at="2026-12-17T00:00:00Z",
            original_listing_url="https://jobs.lever.co/ramp-hq/other-id-111",
        )
    )
    assert bad_id.status == TrustStatus.SUSPICIOUS


# =====================================================================
# 4. Dashboard Session Authentication Tests
# =====================================================================


def test_auth_manager_auto_enables_outside_localhost():
    local_mgr = DashboardAuthManager(host="127.0.0.1")
    assert local_mgr.auth_required is False

    public_mgr = DashboardAuthManager(host="0.0.0.0")
    assert public_mgr.auth_required is True
    assert public_mgr.get_startup_password_notice() is not None


def test_api_authentication_login_bearer_cookie_and_logout(temp_db_path):
    auth_mgr = DashboardAuthManager(
        host="0.0.0.0", auth_enabled=True, username="candidate", password="strong-test-password"
    )
    server = MockAuthServer(db_path=temp_db_path, host="0.0.0.0", auth_manager=auth_mgr)

    # 1. Auth status is public & reports auth_required=True, authenticated=False
    code, status_body, _ = invoke_handler("GET", "/api/auth/status", server=server)
    assert code == 200
    assert status_body["auth_required"] is True
    assert status_body["authenticated"] is False

    # 2. Protected GET and POST endpoints reject unauthenticated requests with 401
    code_unauth, _, _ = invoke_handler("GET", "/api/dashboard/stats", server=server)
    assert code_unauth == 401

    code_post_unauth, _, _ = invoke_handler("POST", "/api/workflow/run", body={}, server=server)
    assert code_post_unauth == 401

    # 3. Root HTML remains accessible so login modal renders
    code_html, html_body, _ = invoke_handler("GET", "/", server=server)
    assert code_html == 200
    assert "loginModal" in html_body

    # 4. Bad password -> 401
    code_bad, _, _ = invoke_handler(
        "POST",
        "/api/auth/login",
        body={"username": "candidate", "password": "wrong-password"},
        server=server,
    )
    assert code_bad == 401

    # 5. Valid password -> 200 + Set-Cookie + Bearer token
    code_ok, login_body, login_headers = invoke_handler(
        "POST",
        "/api/auth/login",
        body={"username": "candidate", "password": "strong-test-password"},
        server=server,
    )
    assert code_ok == 200
    assert login_body["authenticated"] is True
    token = login_body["token"]
    assert f"{SESSION_COOKIE_NAME}={token}" in login_headers
    assert "HttpOnly" in login_headers

    # 6. Access protected endpoint using Bearer token
    code_bearer, stats_body, _ = invoke_handler(
        "GET",
        "/api/dashboard/stats",
        server=server,
        extra_headers={"Authorization": f"Bearer {token}"},
    )
    assert code_bearer == 200
    assert "total_internships" in stats_body

    # 7. Access protected endpoint using Cookie header
    code_cookie, _, _ = invoke_handler(
        "GET",
        "/api/internships",
        server=server,
        extra_headers={"Cookie": f"{SESSION_COOKIE_NAME}={token}"},
    )
    assert code_cookie == 200

    # 8. Logout revokes session token
    code_out, out_body, out_headers = invoke_handler(
        "POST",
        "/api/auth/logout",
        body={},
        server=server,
        extra_headers={"Authorization": f"Bearer {token}"},
    )
    assert code_out == 200
    assert out_body["authenticated"] is False
    assert "Max-Age=0" in out_headers

    # Token no longer works
    code_revoked, _, _ = invoke_handler(
        "GET",
        "/api/dashboard/stats",
        server=server,
        extra_headers={"Authorization": f"Bearer {token}"},
    )
    assert code_revoked == 401
