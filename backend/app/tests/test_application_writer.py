import json
from unittest.mock import MagicMock, patch
from langgraph.types import Command
from schemas.resume import Resume
from schemas.internship import Internship
from schemas.match_decision import MatchDecisionResult
from schemas.application_schema import ApplicationData
from nodes.application_writer import generate_application_id
from nodes.application_writer_node import application_writer_node
from graph.internship_graph import graph


def mock_llm_invoke(prompt, *args, **kwargs):
    resp = MagicMock()
    prompt_str = str(prompt)
    if "CANDIDATE RESUME" in prompt_str or "cover_letter" in prompt_str:
        resp.content = json.dumps({
            "resume": "Tailored resume content",
            "cover_letter": "Tailored cover letter content",
            "answers": {"question_1": "answer_1"}
        })
    else:
        resp.content = json.dumps({
            "strengths": ["Strong Python background", "Generative AI"],
            "summary": "Candidate matches internship requirements well."
        })
    return resp


def test_same_candidate_same_internship_deterministic_id():
    """Verify that the same candidate and internship always produce the exact same application ID."""
    email = "sakshi@example.com"
    internship_id = "INT001"

    id_1 = generate_application_id(email, internship_id)
    id_2 = generate_application_id(email, internship_id)
    id_upper = generate_application_id("SAKSHI@EXAMPLE.COM ", "INT001")

    assert id_1 == id_2
    assert id_1 == id_upper
    assert id_1.startswith("APP-")


def test_same_candidate_same_internship_existing_application_reused():
    """Verify that when an application already exists in state, it is reused rather than recreated."""
    email = "sakshi@example.com"
    internship_id = "INT001"
    app_id = generate_application_id(email, internship_id)

    resume = Resume(
        name="Sakshi Dethe",
        email=email,
        role="AI Engineer",
        skills=["Python"],
    )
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

    existing_app = ApplicationData(
        application_id=app_id,
        internship_id=internship_id,
        status="AWAITING APPROVAL",
        name=resume.name,
        email=resume.email,
        resume="Existing formatted resume",
        cover_letter="Existing crafted cover letter",
        answers={"q1": "a1"},
    )

    state = {
        "resume": resume,
        "internships": [internship],
        "match_decisions": {
            internship_id: MatchDecisionResult(
                should_continue=True,
                category="Strong Match",
                reason="Candidate is eligible",
            )
        },
        "jd_matching_results": {},
        "application_data": {internship_id: existing_app},
    }

    result = application_writer_node(state)

    # Existing application must be preserved and reused directly
    assert internship_id in result["application_data"]
    reused_app = result["application_data"][internship_id]
    assert reused_app.application_id == app_id
    assert reused_app.cover_letter == "Existing crafted cover letter"
    assert len(result["application_data"]) == 1


def test_same_candidate_different_internship_separate_ids():
    """Verify that the same candidate applying to different internships gets separate application IDs."""
    email = "sakshi@example.com"
    id_1 = generate_application_id(email, "INT001")
    id_2 = generate_application_id(email, "INT002")

    assert id_1 != id_2


def test_different_candidates_same_internship_separate_ids():
    """Verify that different candidates applying to the same internship get separate application IDs."""
    internship_id = "INT001"
    id_candidate_a = generate_application_id("sakshi@example.com", internship_id)
    id_candidate_b = generate_application_id("john@example.com", internship_id)

    assert id_candidate_a != id_candidate_b

    # Verify candidate name does not determine ID (same name, different email -> distinct IDs)
    id_same_name_diff_email = generate_application_id("sakshi.dethe.work@example.com", internship_id)
    assert id_candidate_a != id_same_name_diff_email


@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_hitl_interruption_and_resume_preserves_application_id(mock_writer_llm, mock_jd_llm):
    """Verify that HITL interrupt and resume preserve the exact same application ID."""
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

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

    config = {"configurable": {"thread_id": "test-stable-id-hitl-thread"}}
    graph.invoke({"resume": resume}, config)

    snapshot = graph.get_state(config)
    assert snapshot.tasks and any(t.interrupts for t in snapshot.tasks)

    # Read pre-resume application ID from interrupt payload
    payload = snapshot.tasks[0].interrupts[0].value
    pre_resume_id = payload["application_id"]
    internship_id = payload["internship_id"]

    # Verify it matches our deterministic generator
    expected_id = generate_application_id(resume.email, internship_id)
    assert pre_resume_id == expected_id

    # Resume the workflow
    while snapshot.tasks and any(t.interrupts for t in snapshot.tasks):
        graph.invoke(Command(resume="YES"), config)
        snapshot = graph.get_state(config)

    final_state = snapshot.values

    # Application ID must remain unchanged post-resume
    post_resume_app = final_state["application_data"][internship_id]
    assert post_resume_app.application_id == pre_resume_id

    # If submitted, the submitted record must also carry the exact same ID
    if "submitted_applications" in final_state and internship_id in final_state["submitted_applications"]:
        submitted = final_state["submitted_applications"][internship_id]
        assert submitted.application_id == pre_resume_id


def test_repeated_workflow_execution_no_duplicate_records():
    """Verify that repeated executions on the same state do not duplicate application records."""
    email = "sakshi@example.com"
    resume = Resume(name="Sakshi", email=email, role="AI Engineer", skills=["Python"])
    internship_1 = Internship(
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
    internship_2 = Internship(
        internship_id="INT002",
        company="CloudMind",
        role="GenAI Intern",
        stipend="₹20,000/month",
        experience="Fresher",
        location="Bangalore",
        duration="6 months",
        description="LLM RAG role",
        requirements=["Python"],
        posted_at="2026-09-20T12:00:00",
    )

    state = {
        "resume": resume,
        "internships": [internship_1, internship_2],
        "match_decisions": {
            "INT001": MatchDecisionResult(should_continue=True, category="Strong Match", reason="Match"),
            "INT002": MatchDecisionResult(should_continue=True, category="Good Match", reason="Match"),
        },
        "jd_matching_results": {},
        "application_data": {
            "INT001": ApplicationData(
                application_id=generate_application_id(email, "INT001"),
                internship_id="INT001",
                status="AWAITING APPROVAL",
                name="Sakshi",
                email=email,
                resume="Resume 1",
                cover_letter="Cover Letter 1",
                answers={},
            ),
            "INT002": ApplicationData(
                application_id=generate_application_id(email, "INT002"),
                internship_id="INT002",
                status="AWAITING APPROVAL",
                name="Sakshi",
                email=email,
                resume="Resume 2",
                cover_letter="Cover Letter 2",
                answers={},
            ),
        },
    }

    # Run application_writer_node multiple times
    result_1 = application_writer_node(state)
    state["application_data"] = result_1["application_data"]
    result_2 = application_writer_node(state)

    # Exactly 2 applications must exist (no duplicate keys or records)
    assert len(result_2["application_data"]) == 2
    assert set(result_2["application_data"].keys()) == {"INT001", "INT002"}
    assert result_2["application_data"]["INT001"].application_id == generate_application_id(email, "INT001")
    assert result_2["application_data"]["INT002"].application_id == generate_application_id(email, "INT002")
