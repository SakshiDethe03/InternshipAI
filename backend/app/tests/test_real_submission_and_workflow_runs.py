import io
import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest

from api.handler import DashboardRequestHandler
from db.repository import ApplicationRepository
from schemas.application_schema import ApplicationData
from schemas.internship import Internship
from tools.submission_tool import submission_tool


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
    def __init__(self, db_path: str):
        self.db_path = db_path


def invoke_handler(method: str, path: str, body: dict = None, db_path: str = None):
    body_bytes = json.dumps(body).encode("utf-8") if body is not None else b""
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
    server = MockServer(db_path=db_path)
    DashboardRequestHandler(sock, ("127.0.0.1", 8000), server)
    response_text = sock.wfile.getvalue().decode("utf-8")
    header_part, _, body_part = response_text.partition("\r\n\r\n")
    status_line = header_part.splitlines()[0]
    status_code = int(status_line.split()[1])
    try:
        data = json.loads(body_part)
    except Exception:
        data = body_part
    return status_code, data


def mock_llm_invoke(prompt, *args, **kwargs):
    resp = MagicMock()
    prompt_str = str(prompt)
    if "CANDIDATE RESUME" in prompt_str or "cover_letter" in prompt_str:
        resp.content = json.dumps({
            "resume": "Tailored resume for role",
            "cover_letter": "Excited to apply for this engineering internship.",
            "answers": {"why_us": "Strong agentic AI alignment"},
        })
    else:
        resp.content = json.dumps({
            "strengths": ["Python", "LangGraph", "RAG"],
            "summary": "Strong candidate match.",
        })
    return resp


@pytest.fixture
def temp_repo(monkeypatch):
    monkeypatch.setenv("TESTING", "true")
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    monkeypatch.setenv("INTERNSHIP_AI_DB_PATH", db_path)
    repo = ApplicationRepository(db_path=db_path)
    yield repo
    try:
        Path(db_path).unlink(missing_ok=True)
    except Exception:
        pass


def _make_sample_app(verification_status="VERIFIED", status="APPROVED"):
    return ApplicationData(
        application_id="APP-REAL-001",
        internship_id="VERIF-101",
        status=status,
        name="Sakshi Dethe",
        email="sakshi@example.com",
        phone="1234567890",
        linkedin="https://linkedin.com/in/sakshi",
        github="https://github.com/SakshiDethe03",
        resume="Tailored resume text",
        cover_letter="Tailored cover letter text",
        answers={"motivation": "AI infrastructure"},
        source_name="greenhouse",
        original_listing_url="https://boards.greenhouse.io/cloudflare/jobs/881",
        verification_status=verification_status,
        trust_evidence={"board_token": "cloudflare"},
    )


# =====================================================================
# 1. Real Application Submission Tests
# =====================================================================


def test_submission_tool_mock_mode_explicitly_labeled():
    app = _make_sample_app()
    result = submission_tool(app, mode="mock")
    assert result.success is True
    assert result.status == "SUBMITTED"
    assert result.submission_mode == "mock"
    assert "mock mode" in result.message.lower()


def test_submission_tool_blocks_suspicious_and_rejected():
    for unsafe_status in ("SUSPICIOUS", "REJECTED"):
        app = _make_sample_app(verification_status=unsafe_status)
        result = submission_tool(
            app,
            mode="webhook",
            webhook_url="https://hooks.example.com/apply",
        )
        assert result.success is False
        assert result.status == "BLOCKED_UNSAFE"
        assert result.submission_mode == "blocked"


@patch("tools.submission_tool.httpx.post")
def test_submission_tool_webhook_success(mock_post):
    mock_resp = MagicMock()
    mock_resp.status_code = 201
    mock_resp.text = '{"id": "ext-ref-991"}'
    mock_resp.json.return_value = {"id": "ext-ref-991"}
    mock_post.return_value = mock_resp

    app = _make_sample_app()
    result = submission_tool(
        app,
        mode="webhook",
        webhook_url="https://hooks.example.com/submit",
        application_url="https://boards.greenhouse.io/cloudflare/jobs/881",
    )

    assert result.success is True
    assert result.status == "SUBMITTED"
    assert result.submission_mode == "webhook"
    assert result.external_reference == "ext-ref-991"
    assert result.http_status == 201

    mock_post.assert_called_once()
    call_kwargs = mock_post.call_args.kwargs
    assert call_kwargs["headers"]["Idempotency-Key"] == "APP-REAL-001"
    assert call_kwargs["json"]["candidate"]["email"] == "sakshi@example.com"


@patch("tools.submission_tool.httpx.post")
def test_submission_tool_webhook_captcha_never_bypassed(mock_post):
    mock_resp = MagicMock()
    mock_resp.status_code = 403
    mock_resp.text = "<html>Please complete reCAPTCHA to verify you are human</html>"
    mock_post.return_value = mock_resp

    app = _make_sample_app()
    result = submission_tool(
        app,
        mode="webhook",
        webhook_url="https://hooks.example.com/submit",
        application_url="https://boards.greenhouse.io/cloudflare/jobs/881",
    )

    assert result.success is False
    assert result.status == "MANUAL_ACTION_REQUIRED"
    assert result.application_url == "https://boards.greenhouse.io/cloudflare/jobs/881"
    assert "captcha" in result.message.lower()


@patch("tools.submission_tool.httpx.post")
def test_submission_tool_webhook_timeout_returns_failed(mock_post):
    mock_post.side_effect = httpx.TimeoutException("Timed out")

    app = _make_sample_app()
    result = submission_tool(
        app,
        mode="webhook",
        webhook_url="https://hooks.example.com/submit",
    )

    assert result.success is False
    assert result.status == "FAILED"
    assert "timed out" in result.message.lower()


@patch("tools.submission_tool.httpx.post")
def test_submission_tool_greenhouse_api_submission(mock_post):
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.text = '{"id": 445566}'
    mock_resp.json.return_value = {"id": 445566}
    mock_post.return_value = mock_resp

    app = _make_sample_app()
    result = submission_tool(
        app,
        mode="greenhouse_api",
        application_url="https://boards.greenhouse.io/cloudflare/jobs/881",
        greenhouse_api_key="gh-secret-board-key",
    )

    assert result.success is True
    assert result.status == "SUBMITTED"
    assert result.submission_mode == "greenhouse_api"
    assert result.external_reference == "445566"

    called_url = mock_post.call_args.args[0]
    assert called_url == "https://boards-api.greenhouse.io/v1/boards/cloudflare/jobs/881"
    assert mock_post.call_args.kwargs["auth"] == ("gh-secret-board-key", "")


def test_submission_tool_live_mode_safe_manual_fallback(monkeypatch):
    monkeypatch.delenv("SUBMISSION_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("GREENHOUSE_SUBMISSION_API_KEY", raising=False)

    app = _make_sample_app()
    result = submission_tool(
        app,
        mode="live",
        application_url="https://boards.greenhouse.io/cloudflare/jobs/881",
    )

    assert result.success is False
    assert result.status == "MANUAL_ACTION_REQUIRED"
    assert result.submission_mode == "manual_required"
    assert result.application_url == "https://boards.greenhouse.io/cloudflare/jobs/881"


def test_api_submit_live_fallback_then_webhook_retry(temp_repo):
    internship = Internship(
        internship_id="VERIF-101",
        source_name="greenhouse",
        source_listing_id="881",
        internship_title="Systems Engineering & AI Intern",
        company_name="Cloudflare",
        description="Build distributed AI infrastructure.",
        required_skills=["Python", "LangGraph"],
        posted_at="2026-12-17T00:00:00Z",
        application_url="https://boards.greenhouse.io/cloudflare/jobs/881",
        original_listing_url="https://careers.cloudflare.com/jobs/881",
        verification_status="VERIFIED",
    )
    temp_repo.upsert_internship(internship)
    temp_repo.create_application(_make_sample_app(status="APPROVED"))

    # 1. Live mode without webhook credentials -> MANUAL_ACTION_REQUIRED
    code, body = invoke_handler(
        "POST",
        "/api/applications/APP-REAL-001/submit",
        body={"mode": "live"},
        db_path=temp_repo.db_path,
    )
    assert code == 200
    assert body["status"] == "MANUAL_ACTION_REQUIRED"
    assert body["application_url"] == "https://boards.greenhouse.io/cloudflare/jobs/881"

    # 2. Retry with authorized webhook
    mock_resp = MagicMock()
    mock_resp.status_code = 201
    mock_resp.text = '{"confirmation_id": "CONF-777"}'
    mock_resp.json.return_value = {"confirmation_id": "CONF-777"}

    with patch("tools.submission_tool.httpx.post", return_value=mock_resp):
        code2, body2 = invoke_handler(
            "POST",
            "/api/applications/APP-REAL-001/submit",
            body={"mode": "webhook", "webhook_url": "https://hooks.example.com/apply"},
            db_path=temp_repo.db_path,
        )

    assert code2 == 200
    assert body2["status"] == "SUBMITTED"
    assert body2["submission_mode"] == "webhook"
    assert body2["external_reference"] == "CONF-777"

    draft = temp_repo.get_application_draft("APP-REAL-001")
    assert draft["submission_mode"] == "webhook"
    assert draft["external_reference"] == "CONF-777"


# =====================================================================
# 2. Triggering New Live LangGraph Runs from Dashboard API Tests
# =====================================================================


def test_api_candidate_profile_endpoint(temp_repo):
    code, profile = invoke_handler("GET", "/api/candidate/profile", db_path=temp_repo.db_path)
    assert code == 200
    assert profile["email"] == "sakshi@example.com"
    assert "Python" in profile["skills"]


@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_api_trigger_live_workflow_run_and_resume_approval(mock_writer_llm, mock_jd_llm, temp_repo):
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

    # Seed an UNVERIFIED opportunity that triggers HITL interrupt after LLM drafting
    target_int = Internship(
        internship_id="LIVE-INT-1",
        source_name="internal",
        internship_title="Agentic AI Intern",
        company_name="NeuralForge AI",
        description="Build multi-agent LangGraph pipelines.",
        required_skills=["Python", "LangGraph"],
        posted_at="2026-12-17T00:00:00Z",
        verification_status="UNVERIFIED",
    )
    temp_repo.upsert_internship(target_int)

    # Trigger synchronous live workflow run via REST API
    code, run_res = invoke_handler(
        "POST",
        "/api/workflow/run",
        body={
            "internship_ids": ["LIVE-INT-1"],
            "background": False,
            "thread_id": "test-live-run-001",
            "resume": {
                "name": "Sakshi Dethe",
                "email": "sakshi.live@example.com",
                "skills": "Python, LangGraph, RAG",
            },
        },
        db_path=temp_repo.db_path,
    )

    assert code == 200
    assert run_res["thread_id"] == "test-live-run-001"
    assert run_res["status"] == "AWAITING_APPROVAL"
    assert len(run_res["pending_interrupts"]) == 1

    created_app_id = run_res["pending_interrupts"][0]["application_id"]
    assert created_app_id.startswith("APP-")

    # Check GET /api/workflow/runs/<thread_id> and GET /api/workflow/runs
    code_get, run_status = invoke_handler(
        "GET", "/api/workflow/runs/test-live-run-001", db_path=temp_repo.db_path
    )
    assert code_get == 200
    assert run_status["status"] == "AWAITING_APPROVAL"

    code_list, runs_list = invoke_handler("GET", "/api/workflow/runs", db_path=temp_repo.db_path)
    assert code_list == 200
    assert any(r["thread_id"] == "test-live-run-001" for r in runs_list)

    # Approve generated application from Dashboard API -> resumes paused LangGraph thread!
    code_app, approve_res = invoke_handler(
        "POST",
        f"/api/applications/{created_app_id}/approve",
        body={},
        db_path=temp_repo.db_path,
    )
    assert code_app == 200
    assert approve_res["status"] == "APPROVED"
    assert approve_res["resumed_graph"] is True

    # Workflow run status should now show COMPLETED
    code_after, run_after = invoke_handler(
        "GET", "/api/workflow/runs/test-live-run-001", db_path=temp_repo.db_path
    )
    assert code_after == 200
    assert run_after["status"] == "COMPLETED"
    assert len(run_after["submitted_applications"]) == 1


@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_api_live_workflow_run_blocks_suspicious_opportunity(mock_writer_llm, mock_jd_llm, temp_repo):
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

    suspicious = Internship(
        internship_id="LIVE-SUSP-1",
        source_name="external_scraped",
        internship_title="Crypto AI Intern",
        company_name="QuickToken Scam",
        description="Mandatory Rs 2500 registration fee required. Contact Telegram @quicktoken.",
        required_skills=["Python"],
        posted_at="2026-12-17T00:00:00Z",
        original_listing_url="https://quicktoken-scam.biz/apply",
        application_url="https://quicktoken-scam.biz/apply",
        verification_status="SUSPICIOUS",
    )
    temp_repo.upsert_internship(suspicious)

    code, run_res = invoke_handler(
        "POST",
        "/api/workflow/run",
        body={
            "internship_ids": ["LIVE-SUSP-1"],
            "background": False,
            "thread_id": "test-live-susp-002",
        },
        db_path=temp_repo.db_path,
    )

    assert code == 200
    assert run_res["status"] == "BLOCKED_TRUST"
    assert "LIVE-SUSP-1" in run_res["blocked_internships"]
    assert run_res["applications_created"] == []
    assert temp_repo.count_applications() == 0


def test_api_workflow_run_invalid_internship_returns_400(temp_repo):
    code, err = invoke_handler(
        "POST",
        "/api/workflow/run",
        body={"internship_ids": ["DOES-NOT-EXIST"], "background": False},
        db_path=temp_repo.db_path,
    )
    assert code == 400
    assert "error" in err

    code404, err404 = invoke_handler(
        "GET", "/api/workflow/runs/missing-thread-xyz", db_path=temp_repo.db_path
    )
    assert code404 == 404
    assert "error" in err404


def test_api_candidate_profile_save_and_persistence(temp_repo):
    code_post, saved = invoke_handler(
        "POST",
        "/api/candidate/profile",
        body={
            "name": "Aarav Sharma",
            "email": "aarav@example.com",
            "role": "ML Systems Engineer",
            "skills": "Python, PyTorch, LangGraph, FastAPI",
            "summary": "Building real agentic workflows.",
        },
        db_path=temp_repo.db_path,
    )
    assert code_post == 200
    assert saved["name"] == "Aarav Sharma"
    assert "PyTorch" in saved["skills"]

    code_get, loaded = invoke_handler("GET", "/api/candidate/profile", db_path=temp_repo.db_path)
    assert code_get == 200
    assert loaded["name"] == "Aarav Sharma"
    assert loaded["email"] == "aarav@example.com"


def test_live_only_sync_excludes_mock_and_clears_previous_mock_rows(temp_repo):
    # Seed a mock benchmark item first
    mock_item = Internship(
        internship_id="INT001",
        source_name="internal",
        internship_title="Benchmark AI Intern",
        company_name="TechNova AI",
        description="Benchmark sample.",
        posted_at="2026-12-17T00:00:00Z",
    )
    temp_repo.upsert_internship(mock_item)
    assert temp_repo.count_internships() == 1

    real_listing = Internship(
        internship_id="greenhouse_cloudflare_9991",
        source_name="greenhouse",
        source_listing_id="9991",
        internship_title="Software Engineer Intern (2027)",
        company_name="Cloudflare",
        description="Python and Go distributed edge systems.",
        required_skills=["Python", "Go"],
        posted_at="2026-12-17T00:00:00Z",
        original_listing_url="https://boards.greenhouse.io/cloudflare/jobs/9991",
        application_url="https://boards.greenhouse.io/cloudflare/jobs/9991",
    )

    mock_agg = MagicMock()
    mock_agg.fetch_all_internships.return_value = [real_listing]

    with patch("sources.aggregator.create_default_aggregator", return_value=mock_agg):
        code, sync_res = invoke_handler(
            "POST",
            "/api/internships/sync",
            body={"mode": "live", "clear_mock": True},
            db_path=temp_repo.db_path,
        )

    assert code == 200
    assert sync_res["mode"] == "live"
    assert sync_res["count"] == 1

    all_items = temp_repo.get_all_internships()
    assert len(all_items) == 1
    assert all_items[0]["internship_id"] == "greenhouse_cloudflare_9991"
    assert all_items[0]["verification_status"] == "VERIFIED"


@patch("nodes.application_writer.llm")
def test_application_writer_cleans_markdown_fences(mock_writer_llm):
    from nodes.application_writer import write_application
    from schemas.resume import Resume
    from schemas.JD_matching import JDMatchingResult

    resp = MagicMock()
    resp.content = """```json
{
  "resume": "Formatted resume",
  "cover_letter": "Clean letter",
  "answers": {"q1": "a1"}
}
```"""
    mock_writer_llm.invoke.return_value = resp

    app = write_application(
        resume=Resume(
            name="Sakshi",
            email="sakshi@example.com",
            phone="123",
            linkedin="l",
            github="g",
            role="AI",
            experience="Fresher",
            skills=["Python"],
            projects=["P1"],
            summary="S",
        ),
        internship=Internship(
            internship_id="gh_1",
            internship_title="AI Intern",
            company_name="Cloudflare",
            description="Python",
            posted_at="2026-12-17T00:00:00Z",
        ),
        jd_match=JDMatchingResult(
            match_score=100.0,
            matched_skills=["Python"],
            missing_skills=[],
            strengths=["Python"],
            summary="Fit",
        ),
    )
    assert app.resume == "Formatted resume"
    assert app.cover_letter == "Clean letter"
    assert app.answers == {"q1": "a1"}
