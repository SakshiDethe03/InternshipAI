import json
import sqlite3
from unittest.mock import MagicMock, patch
import pytest
from langgraph.types import Command

from schemas.resume import Resume
from schemas.internship import Internship
from schemas.match_decision import MatchDecisionResult
from schemas.JD_matching import JDMatchingResult
from schemas.application_schema import ApplicationData
from schemas.submitted_application import SubmittedApplication
from db.repository import ApplicationRepository, get_application_repository, reset_global_repository
from nodes.application_writer import generate_application_id
from nodes.application_writer_node import application_writer_node
from nodes.approval_node import approval_node
from nodes.submission_node import submission_node
from graph.internship_graph import graph


@pytest.fixture
def temp_repo(tmp_path, monkeypatch):
    """Provides a fresh isolated ApplicationRepository for each test using a temporary SQLite DB."""
    reset_global_repository()
    db_file = str(tmp_path / "test_applications.db")
    monkeypatch.setenv("INTERNSHIP_AI_DB_PATH", db_file)
    repo = get_application_repository(db_path=db_file)
    yield repo
    reset_global_repository()


def mock_llm_invoke(prompt, *args, **kwargs):
    resp = MagicMock()
    prompt_str = str(prompt)
    if "CANDIDATE RESUME" in prompt_str or "cover_letter" in prompt_str:
        resp.content = json.dumps({
            "resume": "Mock tailored resume",
            "cover_letter": "Mock professional cover letter",
            "answers": {"why_hire_me": "Strong Python and AI skills."}
        })
    else:
        resp.content = json.dumps({
            "strengths": ["Python", "GenAI"],
            "summary": "Candidate matches requirements."
        })
    return resp


def test_new_application_is_persisted(temp_repo):
    """1. Verify that a newly created application is stored in the SQLite database."""
    app_id = generate_application_id("candidate@example.com", "INT001")
    app = ApplicationData(
        application_id=app_id,
        internship_id="INT001",
        status="AWAITING APPROVAL",
        name="Candidate One",
        email="candidate@example.com",
        resume="Resume content",
        cover_letter="Cover letter content",
        answers={"q1": "a1"},
    )

    created = temp_repo.create_application(app, internship_title="AI Intern at TechCorp")
    assert created.application_id == app_id

    # Retrieve from DB and verify fields
    stored = temp_repo.get_application_by_id(app_id)
    assert stored is not None
    assert stored.application_id == app_id
    assert stored.email == "candidate@example.com"
    assert stored.internship_id == "INT001"
    assert stored.name == "Candidate One"
    assert stored.status == "AWAITING APPROVAL"
    assert stored.cover_letter == "Cover letter content"
    assert stored.answers == {"q1": "a1"}

    raw = temp_repo.get_application_record_by_id(app_id)
    assert raw["internship_title"] == "AI Intern at TechCorp"
    assert raw["created_at"] is not None
    assert raw["submitted_at"] is None


@patch("nodes.application_writer.llm")
def test_existing_application_is_reused_from_db(mock_writer_llm, temp_repo):
    """2. Verify that an existing application in SQLite is reused without invoking the LLM."""
    mock_writer_llm.invoke.side_effect = mock_llm_invoke

    email = "sakshi@example.com"
    internship_id = "INT001"
    app_id = generate_application_id(email, internship_id)

    # Pre-populate database with an application
    pre_existing_app = ApplicationData(
        application_id=app_id,
        internship_id=internship_id,
        status="AWAITING APPROVAL",
        name="Sakshi Dethe",
        email=email,
        resume="Persisted Resume",
        cover_letter="Persisted Custom Cover Letter",
        answers={"q": "persisted answer"},
    )
    temp_repo.create_application(pre_existing_app, internship_title="AI Intern")

    resume = Resume(name="Sakshi Dethe", email=email, role="AI Engineer", skills=["Python"])
    internship = Internship(
        internship_id=internship_id,
        company="TechNova AI",
        role="AI/ML Intern",
        stipend="₹15,000/month",
        experience="Fresher",
        location="Remote",
        duration="3 months",
        description="Generative AI role",
        requirements=["Python"],
        posted_at="2026-09-20T10:00:00",
    )

    state = {
        "resume": resume,
        "internships": [internship],
        "match_decisions": {
            internship_id: MatchDecisionResult(should_continue=True, category="Strong Match", reason="Match")
        },
        "jd_matching_results": {},
        "application_data": {},  # In-memory state is empty
    }

    result = application_writer_node(state)

    # Must reuse the persisted application without calling LLM invoke
    assert internship_id in result["application_data"]
    reused = result["application_data"][internship_id]
    assert reused.application_id == app_id
    assert reused.cover_letter == "Persisted Custom Cover Letter"
    assert mock_writer_llm.invoke.call_count == 0


def test_same_candidate_and_internship_no_duplicate_records(temp_repo):
    """3. Verify that the UNIQUE(candidate_email, internship_id) constraint prevents duplicate rows."""
    email = "applicant@example.com"
    internship_id = "INT100"
    app_id = generate_application_id(email, internship_id)

    app = ApplicationData(
        application_id=app_id,
        internship_id=internship_id,
        status="AWAITING APPROVAL",
        name="Applicant",
        email=email,
        resume="Resume",
        cover_letter="Letter 1",
        answers={},
    )

    # First insert
    temp_repo.create_application(app)
    # Second insert attempt for same candidate + internship
    temp_repo.create_application(app)

    # Count records in table
    assert temp_repo.count_applications() == 1

    # Verify directly via raw SQL
    with temp_repo._get_conn() as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM applications WHERE candidate_email = ? AND internship_id = ?",
            (email, internship_id),
        ).fetchone()[0]
        assert count == 1


def test_different_candidates_same_internship(temp_repo):
    """4. Verify that different candidates can independently apply to the same internship."""
    internship_id = "INT001"

    app_a = ApplicationData(
        application_id=generate_application_id("alice@example.com", internship_id),
        internship_id=internship_id,
        status="AWAITING APPROVAL",
        name="Alice",
        email="alice@example.com",
        resume="Alice Resume",
        cover_letter="Alice Letter",
        answers={},
    )
    app_b = ApplicationData(
        application_id=generate_application_id("bob@example.com", internship_id),
        internship_id=internship_id,
        status="AWAITING APPROVAL",
        name="Bob",
        email="bob@example.com",
        resume="Bob Resume",
        cover_letter="Bob Letter",
        answers={},
    )

    temp_repo.create_application(app_a, internship_title="AI Intern")
    temp_repo.create_application(app_b, internship_title="AI Intern")

    assert temp_repo.count_applications() == 2
    assert temp_repo.get_application_by_id(app_a.application_id) is not None
    assert temp_repo.get_application_by_id(app_b.application_id) is not None
    assert app_a.application_id != app_b.application_id


def test_same_candidate_different_internships(temp_repo):
    """5. Verify that the same candidate can apply to multiple different internships."""
    email = "sakshi@example.com"
    app_1 = ApplicationData(
        application_id=generate_application_id(email, "INT001"),
        internship_id="INT001",
        status="AWAITING APPROVAL",
        name="Sakshi",
        email=email,
        resume="Resume",
        cover_letter="Letter 1",
        answers={},
    )
    app_2 = ApplicationData(
        application_id=generate_application_id(email, "INT002"),
        internship_id="INT002",
        status="AWAITING APPROVAL",
        name="Sakshi",
        email=email,
        resume="Resume",
        cover_letter="Letter 2",
        answers={},
    )

    temp_repo.create_application(app_1)
    temp_repo.create_application(app_2)

    candidate_apps = temp_repo.get_applications_by_candidate_email(email)
    assert len(candidate_apps) == 2
    app_ids = {a.application_id for a in candidate_apps}
    assert app_1.application_id in app_ids
    assert app_2.application_id in app_ids


def test_application_records_survive_reconnection(tmp_path):
    """6. Verify that records survive database disconnection and re-initialization."""
    db_file = str(tmp_path / "persistent_test.db")
    app_id = generate_application_id("persisted@example.com", "INT001")

    # Initial session: create and persist
    repo1 = ApplicationRepository(db_path=db_file)
    app = ApplicationData(
        application_id=app_id,
        internship_id="INT001",
        status="AWAITING APPROVAL",
        name="Persisted User",
        email="persisted@example.com",
        resume="Resume Text",
        cover_letter="Durable Cover Letter",
        answers={"q": "a"},
    )
    repo1.create_application(app)
    del repo1

    # New session on the same database file
    repo2 = ApplicationRepository(db_path=db_file)
    reloaded = repo2.get_application_by_id(app_id)

    assert reloaded is not None
    assert reloaded.application_id == app_id
    assert reloaded.cover_letter == "Durable Cover Letter"
    assert reloaded.email == "persisted@example.com"


def test_approval_and_rejection_statuses_are_persisted(temp_repo):
    """7. Verify that approval decisions (APPROVED / REJECTED) are saved to SQLite."""
    app_approved_id = generate_application_id("approved@example.com", "INT001")
    app_rejected_id = generate_application_id("rejected@example.com", "INT002")

    app_a = ApplicationData(
        application_id=app_approved_id,
        internship_id="INT001",
        status="AWAITING APPROVAL",
        name="Candidate A",
        email="approved@example.com",
        resume="R",
        cover_letter="L",
        answers={},
    )
    app_b = ApplicationData(
        application_id=app_rejected_id,
        internship_id="INT002",
        status="AWAITING APPROVAL",
        name="Candidate B",
        email="rejected@example.com",
        resume="R",
        cover_letter="L",
        answers={},
    )

    temp_repo.create_application(app_a)
    temp_repo.create_application(app_b)

    # Simulate approval node status updates
    temp_repo.update_application_status(app_approved_id, "APPROVED")
    temp_repo.update_application_status(app_rejected_id, "REJECTED")

    assert temp_repo.get_application_by_id(app_approved_id).status == "APPROVED"
    assert temp_repo.get_application_by_id(app_rejected_id).status == "REJECTED"


def test_submission_status_updated_only_after_successful_submission(temp_repo):
    """8. Verify that submitted_at and SUBMITTED status are saved only when submission succeeds."""
    app_id_success = generate_application_id("success@example.com", "INT001")
    app_id_failure = generate_application_id("failure@example.com", "INT002")

    app_success = ApplicationData(
        application_id=app_id_success,
        internship_id="INT001",
        status="APPROVED",
        name="Success Candidate",
        email="success@example.com",
        resume="R",
        cover_letter="L",
        answers={},
    )
    app_failure = ApplicationData(
        application_id=app_id_failure,
        internship_id="INT002",
        status="APPROVED",
        name="Failure Candidate",
        email="failure@example.com",
        resume="R",
        cover_letter="L",
        answers={},
    )

    temp_repo.create_application(app_success)
    temp_repo.create_application(app_failure)

    # Successful submission simulation
    state_success = {
        "application_data": {"INT001": app_success},
        "approval_status": {"INT001": "APPROVED"},
    }
    with patch("nodes.submission_node.submission_tool") as mock_tool:
        mock_tool.return_value = SubmittedApplication(
            internship_id="INT001",
            applicant_id=app_success.email,
            application_id=app_id_success,
            success=True,
            status="SUBMITTED",
            message="Submitted successfully",
        )
        submission_node(state_success)

    rec_success = temp_repo.get_application_record_by_id(app_id_success)
    assert rec_success["application_status"] == "SUBMITTED"
    assert rec_success["submitted_at"] is not None

    # Failed submission simulation
    state_failure = {
        "application_data": {"INT002": app_failure},
        "approval_status": {"INT002": "APPROVED"},
    }
    with patch("nodes.submission_node.submission_tool") as mock_tool:
        mock_tool.return_value = SubmittedApplication(
            internship_id="INT002",
            applicant_id=app_failure.email,
            application_id=app_id_failure,
            success=False,
            status="FAILED",
            message="Submission failed due to network error",
        )
        submission_node(state_failure)

    rec_failure = temp_repo.get_application_record_by_id(app_id_failure)
    assert rec_failure["application_status"] == "FAILED"
    # submitted_at MUST remain None when submission fails
    assert rec_failure["submitted_at"] is None


@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_hitl_interruption_and_resumption_preserve_identity(mock_writer_llm, mock_jd_llm, temp_repo):
    """9. Verify that HITL interruption and resumption preserve application identity with SQLite persistence."""
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

    resume = Resume(
        name="Sakshi Dethe",
        email="sakshi@example.com",
        phone="1234567890",
        role="AI Engineer",
        experience="Fresher",
        skills=["Python", "Generative AI", "LangGraph", "Git"],
        projects=["AI Support Agent"],
        summary="Final-year student.",
    )

    config = {"configurable": {"thread_id": "test-hitl-sqlite-session"}}
    graph.invoke({"resume": resume}, config)

    snapshot = graph.get_state(config)
    assert snapshot.tasks and any(t.interrupts for t in snapshot.tasks)

    payload = snapshot.tasks[0].interrupts[0].value
    app_id = payload["application_id"]
    internship_id = payload["internship_id"]

    # Verify record already exists in SQLite during pause
    stored_pre_resume = temp_repo.get_application_by_id(app_id)
    assert stored_pre_resume is not None
    assert stored_pre_resume.application_id == app_id

    # Resume graph execution with approval
    while snapshot.tasks and any(t.interrupts for t in snapshot.tasks):
        graph.invoke(Command(resume="YES"), config)
        snapshot = graph.get_state(config)

    # Verify record in SQLite was updated to SUBMITTED and retains the same ID
    stored_post_resume = temp_repo.get_application_by_id(app_id)
    assert stored_post_resume.application_id == app_id
    assert stored_post_resume.status == "SUBMITTED"


@patch("nodes.application_writer.llm")
def test_repeated_workflow_execution_does_not_create_duplicates(mock_writer_llm, temp_repo):
    """10. Verify that re-executing the workflow multiple times creates no duplicate database records."""
    mock_writer_llm.invoke.side_effect = mock_llm_invoke

    email = "sakshi@example.com"
    resume = Resume(name="Sakshi", email=email, role="AI Engineer", skills=["Python"])
    internship = Internship(
        internship_id="INT001",
        company="TechNova AI",
        role="AI/ML Intern",
        stipend="₹15,000/month",
        experience="Fresher",
        location="Remote",
        duration="3 months",
        description="Generative AI role",
        requirements=["Python"],
        posted_at="2026-09-20T10:00:00",
    )

    jd_match = JDMatchingResult(
        match_score=85,
        matched_skills=["Python"],
        missing_skills=[],
        strengths=["Python"],
        summary="Good match",
    )

    state = {
        "resume": resume,
        "internships": [internship],
        "match_decisions": {
            "INT001": MatchDecisionResult(should_continue=True, category="Strong Match", reason="Match")
        },
        "jd_matching_results": {"INT001": jd_match},
        "application_data": {},
    }

    # Run application_writer_node first time
    result_1 = application_writer_node(state)
    assert temp_repo.count_applications() == 1

    # Run application_writer_node second time with empty in-memory state (simulating fresh run)
    state_fresh = {
        "resume": resume,
        "internships": [internship],
        "match_decisions": {
            "INT001": MatchDecisionResult(should_continue=True, category="Strong Match", reason="Match")
        },
        "jd_matching_results": {"INT001": jd_match},
        "application_data": {},
    }
    result_2 = application_writer_node(state_fresh)

    # SQLite must still have exactly 1 record
    assert temp_repo.count_applications() == 1
    assert result_1["application_data"]["INT001"].application_id == result_2["application_data"]["INT001"].application_id
