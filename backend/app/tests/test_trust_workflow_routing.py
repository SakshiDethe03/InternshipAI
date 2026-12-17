import json
import pytest
from unittest.mock import MagicMock, patch
from langgraph.types import Command

from graph.internship_graph import graph
from schemas.resume import Resume
from schemas.internship import Internship
from schemas.trust_verification import TrustStatus
from schemas.application_schema import ApplicationData
from nodes.trust_node import trust_evaluation_node, trust_router
from nodes.submission_node import submission_node
from db.repository import ApplicationRepository, reset_global_repository


# =====================================================================
# Fixtures & Helpers
# =====================================================================

@pytest.fixture
def temp_repo(tmp_path, monkeypatch):
    """Provides an isolated SQLite database for workflow tests."""
    db_file = str(tmp_path / "test_routing.db")
    monkeypatch.setenv("INTERNSHIP_AI_DB_PATH", db_file)
    reset_global_repository()
    repo = ApplicationRepository(db_path=db_file)
    yield repo
    reset_global_repository()


def mock_llm_invoke(prompt, *args, **kwargs):
    """Mock LLM response for offline deterministic workflow execution."""
    resp = MagicMock()
    prompt_str = str(prompt)
    if "CANDIDATE RESUME" in prompt_str or "cover_letter" in prompt_str:
        resp.content = json.dumps({
            "resume": "Tailored resume text",
            "cover_letter": "Tailored cover letter text",
            "answers": {"question_1": "Answer text"},
        })
    else:
        resp.content = json.dumps({
            "strengths": ["Python", "Machine Learning"],
            "summary": "Candidate matches internship requirements well.",
        })
    return resp


def create_test_resume():
    """Standardized candidate resume for testing."""
    return Resume(
        name="Sakshi Dethe",
        email="sakshi@example.com",
        phone="1234567890",
        linkedin="linkedin.com/in/sakshi",
        github="github.com/SakshiDethe03",
        role="AI Engineer",
        experience="Fresher",
        skills=["Python", "Generative AI", "LangGraph", "Git", "SQL", "RAG", "Machine Learning"],
        projects=["AI Support Agent", "AI Recruitment Agent"],
        summary="Final-year B.Tech student interested in Agentic AI.",
    )


# =====================================================================
# 1. VERIFIED opportunity reaches eligibility and matching
# =====================================================================

@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_verified_opportunity_reaches_eligibility_and_matching(mock_writer_llm, mock_jd_llm, temp_repo):
    """Verify that an independently VERIFIED opportunity passes trust routing to eligibility and matching."""
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

    verified_internship = Internship(
        internship_id="greenhouse_cloudflare_881001",
        source_name="greenhouse",
        source_listing_id="881001",
        internship_title="Machine Learning Engineer Intern",
        company_name="Cloudflare",
        description="Build machine learning pipelines using Python and PyTorch.",
        required_skills=["Python", "Machine Learning"],
        posted_at="2026-11-07T00:00:00Z",
        application_url="https://boards.greenhouse.io/cloudflare/jobs/881001",
        original_listing_url="https://boards.greenhouse.io/cloudflare/jobs/881001",
    )

    config = {"configurable": {"thread_id": "test-verified-eligibility"}}
    with patch("graph.internship_graph.search_internships", return_value=[verified_internship]):
        graph.invoke({"resume": create_test_resume()}, config)

    snapshot = graph.get_state(config)
    result = snapshot.values

    # Must reach eligibility & JD matching
    assert "eligibility_results" in result
    assert "greenhouse_cloudflare_881001" in result["eligibility_results"]
    assert "jd_matching_results" in result
    assert "greenhouse_cloudflare_881001" in result["jd_matching_results"]


# =====================================================================
# 2. VERIFIED and eligible opportunity reaches application drafting
# =====================================================================

@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_verified_and_eligible_opportunity_reaches_application_drafting(mock_writer_llm, mock_jd_llm, temp_repo):
    """Verify that a VERIFIED opportunity with good match score reaches application drafting."""
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

    verified_internship = Internship(
        internship_id="greenhouse_cloudflare_881001",
        source_name="greenhouse",
        source_listing_id="881001",
        internship_title="Machine Learning Engineer Intern",
        company_name="Cloudflare",
        description="Build machine learning pipelines using Python and PyTorch.",
        required_skills=["Python", "Machine Learning"],
        posted_at="2026-11-07T00:00:00Z",
        application_url="https://boards.greenhouse.io/cloudflare/jobs/881001",
        original_listing_url="https://boards.greenhouse.io/cloudflare/jobs/881001",
    )

    config = {"configurable": {"thread_id": "test-verified-drafting"}}
    with patch("graph.internship_graph.search_internships", return_value=[verified_internship]):
        graph.invoke({"resume": create_test_resume()}, config)

    snapshot = graph.get_state(config)
    result = snapshot.values

    # Must generate application draft
    assert "application_data" in result
    app = result["application_data"]["greenhouse_cloudflare_881001"]
    assert app.verification_status == "VERIFIED"
    assert app.source_name == "greenhouse"
    assert "cloudflare" in app.original_listing_url


# =====================================================================
# 3. UNVERIFIED opportunity triggers HITL approval
# =====================================================================

@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_unverified_opportunity_triggers_hitl_approval(mock_writer_llm, mock_jd_llm, temp_repo):
    """Verify that an UNVERIFIED opportunity triggers HITL approval with full audit payload."""
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

    unverified_internship = Internship(
        internship_id="mock_unverified_001",
        source_name="mock_portal",
        source_listing_id="001",
        internship_title="AI Research Intern",
        company_name="Unregistered Startup Labs",
        description="Research novel algorithms in Python. Normal interview.",
        required_skills=["Python", "Generative AI"],
        posted_at="2026-11-07T00:00:00Z",
        application_url="https://unregisteredstartup.example.com/apply/1",
        original_listing_url="https://unregisteredstartup.example.com/jobs/1",
    )

    config = {"configurable": {"thread_id": "test-unverified-hitl"}}
    with patch("graph.internship_graph.search_internships", return_value=[unverified_internship]):
        graph.invoke({"resume": create_test_resume()}, config)

    snapshot = graph.get_state(config)
    # Graph MUST pause at interrupt
    assert snapshot.tasks and any(t.interrupts for t in snapshot.tasks)

    interrupt_payload = snapshot.tasks[0].interrupts[0].value
    assert interrupt_payload["verification_status"] == "UNVERIFIED"
    assert "verification_reason" in interrupt_payload
    assert "not registered in the verified company registry" in interrupt_payload["verification_reason"].lower()


# =====================================================================
# 4. UNVERIFIED opportunity cannot bypass approval (even in autonomous mode)
# =====================================================================

@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_unverified_opportunity_cannot_bypass_approval(mock_writer_llm, mock_jd_llm, temp_repo):
    """Verify that autonomous_mode cannot auto-approve an UNVERIFIED opportunity."""
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

    unverified_internship = Internship(
        internship_id="mock_unverified_002",
        source_name="mock_portal",
        source_listing_id="002",
        internship_title="AI Research Intern",
        company_name="New Venture AI",
        description="Build Python models.",
        required_skills=["Python"],
        posted_at="2026-11-07T00:00:00Z",
        application_url="https://newventure.example.com/apply/2",
        original_listing_url="https://newventure.example.com/jobs/2",
    )

    # Candidate specifies autonomous_mode = True
    initial_state = {"resume": create_test_resume(), "autonomous_mode": True}
    config = {"configurable": {"thread_id": "test-autonomous-unverified"}}

    with patch("graph.internship_graph.search_internships", return_value=[unverified_internship]):
        graph.invoke(initial_state, config)

    snapshot = graph.get_state(config)
    # MUST STILL PAUSE: UNVERIFIED is forbidden from bypassing human review!
    assert snapshot.tasks and any(t.interrupts for t in snapshot.tasks)


# =====================================================================
# 5. SUSPICIOUS opportunity never reaches application drafting
# =====================================================================

def test_suspicious_opportunity_never_reaches_application_drafting(temp_repo):
    """Verify that a SUSPICIOUS opportunity is halted at trust routing and never drafted."""
    suspicious_internship = Internship(
        internship_id="greenhouse_scamportal_999",
        source_name="greenhouse",
        source_listing_id="999",
        internship_title="Software Engineering Intern",
        company_name="Cloudflare",  # In registry, but unauthorized board token 'scamportal'
        description="Standard coding job.",
        posted_at="2026-11-07T00:00:00Z",
        application_url="https://boards.greenhouse.io/scamportal/jobs/999",
        original_listing_url="https://boards.greenhouse.io/scamportal/jobs/999",
    )

    config = {"configurable": {"thread_id": "test-suspicious-blocked"}}
    with patch("graph.internship_graph.search_internships", return_value=[suspicious_internship]):
        graph.invoke({"resume": create_test_resume()}, config)

    snapshot = graph.get_state(config)
    result = snapshot.values

    # Workflow blocked
    assert result.get("workflow_status") == "TRUST_VERIFICATION_BLOCKED"
    assert "blocked_internships" in result
    assert "greenhouse_scamportal_999" in result["blocked_internships"]
    assert result["blocked_internships"]["greenhouse_scamportal_999"]["verification_status"] == "SUSPICIOUS"

    # Application draft MUST NOT exist
    assert "application_data" not in result or not result["application_data"]


# =====================================================================
# 6. REJECTED opportunity never reaches application drafting
# =====================================================================

def test_rejected_opportunity_never_reaches_application_drafting(temp_repo):
    """Verify that a REJECTED listing (e.g. application fee scam) halts immediately."""
    rejected_internship = Internship(
        internship_id="mock_scam_fee_001",
        source_name="mock_portal",
        source_listing_id="FEE-01",
        internship_title="Web Developer Intern",
        company_name="FastHire Scam Co",
        description="Must pay Rs 2000 registration fee before interview.",
        required_skills=["Python"],
        posted_at="2026-11-07T00:00:00Z",
        application_url="https://fasthire.example.com/apply",
        original_listing_url="https://fasthire.example.com/apply",
    )

    config = {"configurable": {"thread_id": "test-rejected-blocked"}}
    with patch("graph.internship_graph.search_internships", return_value=[rejected_internship]):
        graph.invoke({"resume": create_test_resume()}, config)

    snapshot = graph.get_state(config)
    result = snapshot.values

    # Workflow blocked
    assert result.get("workflow_status") == "TRUST_VERIFICATION_BLOCKED"
    assert "mock_scam_fee_001" in result["blocked_internships"]
    assert result["blocked_internships"]["mock_scam_fee_001"]["verification_status"] == "REJECTED"

    # Application draft MUST NOT exist
    assert "application_data" not in result or not result["application_data"]


# =====================================================================
# 7. Missing trust status fails safely
# =====================================================================

def test_missing_trust_status_fails_safely():
    """Verify missing or None trust status is safely defaulted to UNVERIFIED, never VERIFIED."""
    raw_item = Internship(
        internship_id="INT-MISSING-STATUS",
        internship_title="Backend Intern",
        company_name="Mystery Tech",
        description="Normal job description without trust attributes.",
        posted_at="2026-11-07T00:00:00Z",
        application_url="https://mystery.example.com/apply",
        original_listing_url="https://mystery.example.com/apply",
    )
    raw_item.verification_status = None  # Explicitly wipe status

    state = {"internships": [raw_item]}
    output = trust_evaluation_node(state)

    evaluated = output["internships"][0]
    assert evaluated.verification_status == TrustStatus.UNVERIFIED.value
    assert evaluated.verification_status != TrustStatus.VERIFIED.value


# =====================================================================
# 8. Rejected opportunities cannot reach submission through alternate paths
# =====================================================================

def test_rejected_opportunities_blocked_at_submission_node(temp_repo):
    """Verify submission_node blocks any application marked REJECTED even if forged as APPROVED."""
    fake_app = ApplicationData(
        application_id="APP-FORGED-01",
        internship_id="INT-SCAM",
        status="APPROVED",
        name="Candidate",
        email="candidate@example.com",
        resume="Resume",
        cover_letter="Cover Letter",
        answers={},
        verification_status="REJECTED",
        verification_reason="Known application fee scam",
    )

    state = {
        "application_data": {"INT-SCAM": fake_app},
        "approval_status": {"INT-SCAM": "APPROVED"},
    }

    result = submission_node(state)

    # Submission MUST NOT execute
    assert len(result["submitted_applications"]) == 0
    assert fake_app.status == "BLOCKED_UNSAFE"

    # Repository status must be BLOCKED_UNSAFE
    stored = temp_repo.get_application_by_id("APP-FORGED-01")
    if stored:
        assert stored.status == "BLOCKED_UNSAFE"


# =====================================================================
# 9. Existing HITL approval and rejection behavior still works
# =====================================================================

@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_existing_hitl_approval_yes_and_no_paths(mock_writer_llm, mock_jd_llm, temp_repo):
    """Verify resuming with YES submits, and resuming with NO terminates without submitting."""
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

    internship = Internship(
        internship_id="greenhouse_cloudflare_881001",
        source_name="greenhouse",
        source_listing_id="881001",
        internship_title="Machine Learning Engineer Intern",
        company_name="Cloudflare",
        description="Build ML models with Python.",
        required_skills=["Python", "Machine Learning"],
        posted_at="2026-11-07T00:00:00Z",
        application_url="https://boards.greenhouse.io/cloudflare/jobs/881001",
        original_listing_url="https://boards.greenhouse.io/cloudflare/jobs/881001",
    )

    # Path A: User approves with YES
    config_yes = {"configurable": {"thread_id": "test-hitl-path-yes"}}
    with patch("graph.internship_graph.search_internships", return_value=[internship]):
        graph.invoke({"resume": create_test_resume()}, config_yes)
        graph.invoke(Command(resume="YES"), config_yes)

    snap_yes = graph.get_state(config_yes)
    assert snap_yes.values["approval_status"]["greenhouse_cloudflare_881001"] == "APPROVED"
    assert "submitted_applications" in snap_yes.values
    assert snap_yes.values["submitted_applications"]["greenhouse_cloudflare_881001"].success is True

    # Path B: User rejects with NO
    config_no = {"configurable": {"thread_id": "test-hitl-path-no"}}
    with patch("graph.internship_graph.search_internships", return_value=[internship]):
        graph.invoke({"resume": create_test_resume()}, config_no)
        graph.invoke(Command(resume="NO"), config_no)

    snap_no = graph.get_state(config_no)
    assert snap_no.values["approval_status"]["greenhouse_cloudflare_881001"] == "REJECTED"
    submitted = snap_no.values.get("submitted_applications", {})
    assert len(submitted) == 0


# =====================================================================
# 10. Trust evidence and reasons are preserved in SQLite
# =====================================================================

@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_trust_evidence_and_reasons_preserved_in_sqlite(mock_writer_llm, mock_jd_llm, temp_repo):
    """Verify that verification status, explanation, and evidence persist into SQLite through the workflow."""
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

    verified_internship = Internship(
        internship_id="greenhouse_cloudflare_881001",
        source_name="greenhouse",
        source_listing_id="881001",
        internship_title="Machine Learning Engineer Intern",
        company_name="Cloudflare",
        description="Build machine learning pipelines using Python and PyTorch.",
        required_skills=["Python", "Machine Learning"],
        posted_at="2026-11-07T00:00:00Z",
        application_url="https://boards.greenhouse.io/cloudflare/jobs/881001",
        original_listing_url="https://boards.greenhouse.io/cloudflare/jobs/881001",
    )

    config = {"configurable": {"thread_id": "test-sqlite-trust-preservation"}}
    with patch("graph.internship_graph.search_internships", return_value=[verified_internship]):
        graph.invoke({"resume": create_test_resume()}, config)

    # Check persistence in SQLite
    persisted_app = temp_repo.get_application_by_candidate_and_internship(
        "sakshi@example.com", "greenhouse_cloudflare_881001"
    )

    assert persisted_app is not None
    assert persisted_app.verification_status == "VERIFIED"
    assert "Cloudflare" in persisted_app.verification_reason
    assert "boards.greenhouse.io" in persisted_app.original_listing_url

    # Check raw DB row
    raw_record = temp_repo.get_application_record_by_id(persisted_app.application_id)
    assert raw_record["verification_status"] == "VERIFIED"
    assert raw_record["verification_reason"] is not None
    assert "company_evaluation" in raw_record["trust_evidence_json"]

