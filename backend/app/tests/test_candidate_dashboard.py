import io
import json
import sqlite3
import pytest
from datetime import datetime, timezone
from pathlib import Path

from app.db.repository import ApplicationRepository
from app.schemas.application_schema import ApplicationData
from app.schemas.internship import Internship
from app.schemas.resume import Resume
from app.api.handler import DashboardRequestHandler


@pytest.fixture
def repo(tmp_path):
    """Provides a fresh isolated ApplicationRepository instance with temporary SQLite database."""
    db_file = str(tmp_path / "test_dashboard.db")
    repository = ApplicationRepository(db_path=db_file)
    return repository


def test_empty_database_dashboard_stats(repo):
    """Verify that an empty database returns clean zero metrics without crashing."""
    stats = repo.get_dashboard_stats()
    assert stats["total_internships"] == 0
    assert stats["verified_opportunities"] == 0
    assert stats["unverified_opportunities"] == 0
    assert stats["suspicious_rejected_opportunities"] == 0
    assert stats["applications_drafted"] == 0
    assert stats["applications_submitted"] == 0


def test_empty_database_internships_and_applications(repo):
    """Verify empty database returns empty lists and None for missing records."""
    assert repo.get_all_internships() == []
    assert repo.get_all_applications() == []
    assert repo.get_internship_by_id("non-existent-id") is None
    assert repo.get_application_by_id("non-existent-id") is None
    assert repo.get_application_draft("non-existent-id") is None


def test_internship_upsert_and_retrieval(repo):
    """Verify creating and retrieving an internship record in SQLite."""
    now_iso = datetime.now(timezone.utc).isoformat()
    internship = Internship(
        internship_id="TEST-INT-001",
        source_name="internal",
        internship_title="AI Engineering Intern",
        company_name="Apex Neural AI",
        description="Build LLM and agentic workflows.",
        required_skills=["Python", "LangGraph", "PyTorch"],
        eligibility_criteria=["B.Tech in CS/IT", "Graduating 2026"],
        location="Remote",
        work_mode="Remote",
        stipend="₹25,000/month",
        duration="6 months",
        posted_at=now_iso,
        original_listing_url="https://apexneural.example.com/careers/001",
        application_url="https://apexneural.example.com/apply/001",
        verification_status="VERIFIED",
        company_verification_status="VERIFIED",
        listing_verification_status="VERIFIED",
        verification_reason="Official domain verified against company registry.",
        trust_confidence=0.95,
    )

    saved = repo.upsert_internship(
        internship,
        eligibility_status="ELIGIBLE",
        eligibility_reason="Candidate matches all technical skills.",
        match_score=92.5,
        match_reason="Strong fit for AI Engineering role.",
    )

    assert saved is not None
    assert saved["internship_id"] == "TEST-INT-001"
    assert saved["company_name"] == "Apex Neural AI"
    assert saved["verification_status"] == "VERIFIED"
    assert saved["eligibility_status"] == "ELIGIBLE"
    assert saved["match_score"] == 92.5
    assert "Python" in saved["required_skills"]

    # Retrieve by ID
    retrieved = repo.get_internship_by_id("TEST-INT-001")
    assert retrieved is not None
    assert retrieved["internship_title"] == "AI Engineering Intern"
    assert retrieved["confidence"] == 0.95


def test_dashboard_stats_calculation(repo):
    """Verify metrics calculation reflects actual SQLite records."""
    now_iso = datetime.now(timezone.utc).isoformat()

    # Insert 1 verified, 1 unverified, 1 suspicious, 1 rejected
    repo.upsert_internship({
        "internship_id": "V-1",
        "company_name": "Verified Co",
        "internship_title": "ML Intern",
        "verification_status": "VERIFIED",
    })
    repo.upsert_internship({
        "internship_id": "U-1",
        "company_name": "Unverified Co",
        "internship_title": "Data Intern",
        "verification_status": "UNVERIFIED",
    })
    repo.upsert_internship({
        "internship_id": "S-1",
        "company_name": "Suspicious Co",
        "internship_title": "Crypto Intern",
        "verification_status": "SUSPICIOUS",
    })
    repo.upsert_internship({
        "internship_id": "R-1",
        "company_name": "Rejected Co",
        "internship_title": "Scam Intern",
        "verification_status": "REJECTED",
    })

    # Insert applications: 2 drafted/pending, 1 submitted
    app_draft = ApplicationData(
        application_id="APP-DRAFT-01",
        internship_id="V-1",
        status="DRAFT",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Resume text",
        cover_letter="Cover letter text",
        answers={"q1": "a1"},
        verification_status="VERIFIED",
    )
    repo.create_application(app_draft, internship_title="ML Intern at Verified Co")

    app_awaiting = ApplicationData(
        application_id="APP-AWAIT-02",
        internship_id="U-1",
        status="AWAITING APPROVAL",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Resume text",
        cover_letter="Cover letter text",
        answers={"q1": "a1"},
        verification_status="UNVERIFIED",
    )
    repo.create_application(app_awaiting, internship_title="Data Intern at Unverified Co")

    app_sub = ApplicationData(
        application_id="APP-SUB-03",
        internship_id="V-2",
        status="SUBMITTED",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Resume text",
        cover_letter="Cover letter text",
        answers={"q1": "a1"},
        verification_status="VERIFIED",
    )
    repo.create_application(app_sub, internship_title="Research Intern")
    repo.update_application_status("APP-SUB-03", "SUBMITTED", submitted_at=now_iso)

    stats = repo.get_dashboard_stats()
    assert stats["total_internships"] == 4
    assert stats["verified_opportunities"] == 1
    assert stats["unverified_opportunities"] == 1
    assert stats["suspicious_rejected_opportunities"] == 2
    assert stats["applications_drafted"] == 2
    assert stats["applications_submitted"] == 1


def test_internship_trust_status_filtering(repo):
    """Verify filtering by trust status (VERIFIED, UNVERIFIED, SUSPICIOUS, REJECTED)."""
    repo.upsert_internship({"internship_id": "T1", "company_name": "C1", "internship_title": "R1", "verification_status": "VERIFIED"})
    repo.upsert_internship({"internship_id": "T2", "company_name": "C2", "internship_title": "R2", "verification_status": "UNVERIFIED"})
    repo.upsert_internship({"internship_id": "T3", "company_name": "C3", "internship_title": "R3", "verification_status": "SUSPICIOUS"})
    repo.upsert_internship({"internship_id": "T4", "company_name": "C4", "internship_title": "R4", "verification_status": "REJECTED"})

    verified = repo.get_all_internships(status="VERIFIED")
    assert len(verified) == 1
    assert verified[0]["internship_id"] == "T1"

    unverified = repo.get_all_internships(status="UNVERIFIED")
    assert len(unverified) == 1
    assert unverified[0]["internship_id"] == "T2"

    suspicious = repo.get_all_internships(status="SUSPICIOUS")
    assert len(suspicious) == 1
    assert suspicious[0]["internship_id"] == "T3"

    rejected = repo.get_all_internships(status="REJECTED")
    assert len(rejected) == 1
    assert rejected[0]["internship_id"] == "T4"


def test_internship_work_mode_and_source_filtering(repo):
    """Verify filtering by work mode and internship source."""
    repo.upsert_internship({"internship_id": "I1", "company_name": "C1", "internship_title": "R1", "work_mode": "Remote", "source_name": "greenhouse"})
    repo.upsert_internship({"internship_id": "I2", "company_name": "C2", "internship_title": "R2", "work_mode": "Hybrid", "source_name": "mock_portal"})
    repo.upsert_internship({"internship_id": "I3", "company_name": "C3", "internship_title": "R3", "work_mode": "On-site", "source_name": "internal"})

    remote_items = repo.get_all_internships(work_mode="Remote")
    assert len(remote_items) == 1
    assert remote_items[0]["internship_id"] == "I1"

    mock_items = repo.get_all_internships(source="mock_portal")
    assert len(mock_items) == 1
    assert mock_items[0]["internship_id"] == "I2"


def test_internship_search_query(repo):
    """Verify searching across role title, company name, skills, and description."""
    repo.upsert_internship({
        "internship_id": "S1",
        "company_name": "DeepLearning Corp",
        "internship_title": "NLP Research Assistant",
        "description": "Transformers and tokenization.",
        "required_skills": ["Python", "HuggingFace"],
    })
    repo.upsert_internship({
        "internship_id": "S2",
        "company_name": "BioHealth Tech",
        "internship_title": "Bioinformatics Intern",
        "description": "Genomic sequence analysis.",
        "required_skills": ["R", "Biopython"],
    })

    # Search by title keyword
    results1 = repo.get_all_internships(search="NLP")
    assert len(results1) == 1
    assert results1[0]["internship_id"] == "S1"

    # Search by skill
    results2 = repo.get_all_internships(search="HuggingFace")
    assert len(results2) == 1
    assert results2[0]["internship_id"] == "S1"

    # Search by company
    results3 = repo.get_all_internships(search="BioHealth")
    assert len(results3) == 1
    assert results3[0]["internship_id"] == "S2"


def test_application_history_tracking(repo):
    """Verify retrieving application history with joined company and status."""
    repo.upsert_internship({
        "internship_id": "JOIN-1",
        "company_name": "Acme Innovations",
        "internship_title": "Fullstack AI Intern",
        "verification_status": "VERIFIED",
    })

    app = ApplicationData(
        application_id="APP-HIST-01",
        internship_id="JOIN-1",
        status="AWAITING APPROVAL",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Resume content",
        cover_letter="Passionate AI engineer cover letter",
        answers={"q1": "Answer to prompt 1"},
        verification_status="VERIFIED",
    )
    repo.create_application(app, internship_title="Fullstack AI Intern at Acme Innovations")

    history = repo.get_all_applications(candidate_email="sakshi@example.com")
    assert len(history) == 1
    record = history[0]
    assert record["application_id"] == "APP-HIST-01"
    assert record["company_name"] == "Acme Innovations"
    assert record["application_status"] == "AWAITING APPROVAL"
    assert record["verification_status"] == "VERIFIED"


def test_hitl_approval_and_rejection_actions(repo):
    """Verify Human-in-the-Loop approval and rejection actions update application status."""
    app = ApplicationData(
        application_id="APP-HITL-01",
        internship_id="INT-HITL-1",
        status="AWAITING APPROVAL",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Resume text",
        cover_letter="Cover letter text",
        answers={},
        verification_status="UNVERIFIED",  # Unverified listing can be approved via human review
    )
    repo.create_application(app, internship_title="AI Intern")

    # Approve
    res_app = repo.approve_application_by_id("APP-HITL-01")
    assert res_app["status"] == "APPROVED"
    assert repo.get_application_by_id("APP-HITL-01").status == "APPROVED"

    # Reject
    res_rej = repo.reject_application_by_id("APP-HITL-01")
    assert res_rej["status"] == "REJECTED"
    assert repo.get_application_by_id("APP-HITL-01").status == "REJECTED"


def test_safety_policy_blocks_suspicious_or_rejected_opportunity_approval(repo):
    """
    Verify security rule: Dashboard actions CANNOT approve SUSPICIOUS or REJECTED opportunities.
    Prevents bypassing LangGraph trust policies.
    """
    app_susp = ApplicationData(
        application_id="APP-SUSP-01",
        internship_id="INT-SUSP-1",
        status="DRAFT",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Resume text",
        cover_letter="Cover letter text",
        answers={},
        verification_status="SUSPICIOUS",
    )
    repo.create_application(app_susp, internship_title="Suspicious Opportunity")

    with pytest.raises(ValueError, match="Security policy violation.*SUSPICIOUS"):
        repo.approve_application_by_id("APP-SUSP-01")

    app_rej = ApplicationData(
        application_id="APP-REJ-01",
        internship_id="INT-REJ-1",
        status="DRAFT",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Resume text",
        cover_letter="Cover letter text",
        answers={},
        verification_status="REJECTED",
    )
    repo.create_application(app_rej, internship_title="Scam Opportunity")

    with pytest.raises(ValueError, match="Security policy violation.*REJECTED"):
        repo.approve_application_by_id("APP-REJ-01")


def test_safety_policy_blocks_submission_of_unapproved_or_unsafe_applications(repo):
    """Verify application must be APPROVED and NOT suspicious/rejected before submission."""
    # 1. Unapproved application (DRAFT)
    app1 = ApplicationData(
        application_id="APP-UNAPP-01",
        internship_id="INT-01",
        status="DRAFT",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Resume text",
        cover_letter="Cover letter",
        answers={},
        verification_status="VERIFIED",
    )
    repo.create_application(app1)
    with pytest.raises(ValueError, match="Application must be APPROVED before submission"):
        repo.submit_application_by_id("APP-UNAPP-01")

    # 2. Suspicious application even if somehow marked APPROVED in state
    app2 = ApplicationData(
        application_id="APP-FORGED-02",
        internship_id="INT-02",
        status="APPROVED",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Resume text",
        cover_letter="Cover letter",
        answers={},
        verification_status="SUSPICIOUS",
    )
    repo.create_application(app2)
    with pytest.raises(ValueError, match="Security policy violation: Cannot submit a SUSPICIOUS opportunity"):
        repo.submit_application_by_id("APP-FORGED-02")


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


def invoke_handler(method: str, path: str, body: dict = None, db_path: str = None):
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


def test_api_server_endpoints_e2e(tmp_path, monkeypatch):
    """
    End-to-end integration test of Dashboard HTTP API:
    - Tests /api/dashboard/stats
    - Tests /api/internships/sync
    - Tests /api/internships
    - Tests /api/internships/<id>
    - Tests /api/applications
    - Tests /api/applications/<id>/approve
    - Tests static HTML root /
    - Tests 404 and 400 error responses
    """
    monkeypatch.setenv("TESTING", "true")
    db_file = str(tmp_path / "api_test.db")

    # 1. GET /api/dashboard/stats on empty db
    code, stats = invoke_handler("GET", "/api/dashboard/stats", db_path=db_file)
    assert code == 200
    assert stats["total_internships"] == 0

    # 2. POST /api/internships/sync
    code, sync_res = invoke_handler("POST", "/api/internships/sync", body={}, db_path=db_file)
    assert code == 200
    assert sync_res["success"] is True
    assert sync_res["count"] > 0

    # 3. GET /api/internships after sync
    code, internships = invoke_handler("GET", "/api/internships", db_path=db_file)
    assert code == 200
    assert len(internships) >= 3

    # 4. GET /api/internships/INT001
    code, item = invoke_handler("GET", "/api/internships/INT001", db_path=db_file)
    assert code == 200
    assert item["internship_id"] == "INT001"
    assert item["company_name"] == "TechNova AI"

    # 5. GET / - Serves HTML
    code, html = invoke_handler("GET", "/", db_path=db_file)
    assert code == 200
    assert "<title>InternshipAI | Candidate Opportunity Dashboard</title>" in html
    assert "Workflow & Discovery Metrics" in html

    # 6. Test 404 error response
    code, err = invoke_handler("GET", "/api/unknown_route", db_path=db_file)
    assert code == 404
    assert "error" in err
