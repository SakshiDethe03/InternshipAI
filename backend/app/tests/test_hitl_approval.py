import json
from unittest.mock import MagicMock, patch
from langgraph.types import Command

from graph.internship_graph import graph
from schemas.resume import Resume


def mock_llm_invoke(prompt, *args, **kwargs):
    resp = MagicMock()
    prompt_str = str(prompt)
    if "CANDIDATE RESUME" in prompt_str or "cover_letter" in prompt_str:
        resp.content = json.dumps({
            "resume": "Tailored resume",
            "cover_letter": "Tailored cover letter",
            "answers": {"q1": "a1"}
        })
    else:
        resp.content = json.dumps({
            "strengths": ["Python", "GenAI"],
            "summary": "Candidate matches requirements well."
        })
    return resp


@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_hitl_yes_path(mock_writer_llm, mock_jd_llm):
    """Test YES path: Application Writer -> interrupt -> resume with YES -> Submission -> END"""
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

    config = {"configurable": {"thread_id": "test-hitl-yes-session"}}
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

    # Initial invoke
    graph.invoke({"resume": resume}, config)

    # Check that graph is paused at approval interrupt
    snapshot = graph.get_state(config)
    assert snapshot.tasks and any(t.interrupts for t in snapshot.tasks), "Graph should be paused at interrupt"

    tasks = snapshot.tasks
    assert len(tasks) > 0
    assert len(tasks[0].interrupts) > 0

    interrupt_payload = tasks[0].interrupts[0].value
    assert "application_id" in interrupt_payload
    assert "cover_letter" in interrupt_payload

    # Resume loop with YES for all generated applications
    while snapshot.tasks and any(t.interrupts for t in snapshot.tasks):
        graph.invoke(Command(resume="YES"), config)
        snapshot = graph.get_state(config)

    final_result = snapshot.values

    # Verification
    assert "approval_status" in final_result
    for status in final_result["approval_status"].values():
        assert status == "APPROVED"

    assert "submitted_applications" in final_result
    assert len(final_result["submitted_applications"]) > 0
    for sub_app in final_result["submitted_applications"].values():
        assert sub_app.success is True
        assert sub_app.status == "SUBMITTED"


@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_hitl_no_path(mock_writer_llm, mock_jd_llm):
    """Test NO path: Application Writer -> interrupt -> resume with NO -> END"""
    mock_writer_llm.invoke.side_effect = mock_llm_invoke
    mock_jd_llm.invoke.side_effect = mock_llm_invoke

    config = {"configurable": {"thread_id": "test-hitl-no-session"}}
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

    # Initial invoke
    graph.invoke({"resume": resume}, config)

    # Check interrupt
    snapshot = graph.get_state(config)
    assert snapshot.tasks and any(t.interrupts for t in snapshot.tasks), "Graph should be paused at interrupt"

    # Resume loop with NO for all generated applications
    while snapshot.tasks and any(t.interrupts for t in snapshot.tasks):
        graph.invoke(Command(resume="NO"), config)
        snapshot = graph.get_state(config)

    final_result = snapshot.values

    # Verification
    assert "approval_status" in final_result
    for status in final_result["approval_status"].values():
        assert status == "REJECTED"

    # Submission does NOT happen
    submitted = final_result.get("submitted_applications", {})
    assert len(submitted) == 0


@patch("nodes.jd_matching.llm")
def test_no_suitable_internships_branch(mock_jd_llm):
    """Test Match Decision -> rejected_results -> END branch."""
    mock_jd_llm.invoke.side_effect = mock_llm_invoke
    config = {"configurable": {"thread_id": "test-hitl-rejected-session"}}
    weak_resume = Resume(
        name="John Doe",
        email="john@example.com",
        phone="0000000000",
        linkedin="linkedin.com/in/john",
        github="github.com/johndoe",
        role="Art Historian",
        experience="Fresher",
        skills=["Painting", "Sculpting"],
        projects=["Art History Blog"],
        summary="Art student interested in ancient history.",
    )

    graph.invoke({"resume": weak_resume}, config)

    snapshot = graph.get_state(config)
    # Graph should NOT pause at interrupt because no suitable internships were found
    has_interrupts = snapshot.tasks and any(t.interrupts for t in snapshot.tasks)
    assert not has_interrupts, "Graph should terminate cleanly at rejected_results"

    final_result = snapshot.values

    assert final_result.get("workflow_status") == "NO_SUITABLE_INTERNSHIPS"
    assert (
        final_result.get("workflow_message")
        == "Internships were found, but none met the minimum match threshold."
    )
    assert "rejected_results" in final_result
    assert "application_data" not in final_result
    assert "submitted_applications" not in final_result


if __name__ == "__main__":
    test_hitl_yes_path()
    test_hitl_no_path()
    test_no_suitable_internships_branch()
    print("\nALL HITL TESTS PASSED SUCCESSFULLY!")
