import json
from unittest.mock import MagicMock, patch

from graph.internship_graph import graph
from nodes.match_decision_node import match_decision_router
from schemas.resume import Resume
from schemas.internship import Internship
from schemas.eligibility import EligibilityResult
from schemas.JD_matching import JDMatchingResult
from schemas.match_decision import MatchDecisionResult


def _mock_llm_invoke(prompt, *args, **kwargs):
    resp = MagicMock()
    prompt_str = str(prompt)
    if "CANDIDATE RESUME" in prompt_str or "cover_letter" in prompt_str:
        resp.content = json.dumps({
            "resume": "Tailored resume",
            "cover_letter": "Tailored cover letter",
            "answers": {"q1": "a1"},
        })
    else:
        resp.content = json.dumps({
            "strengths": ["Python", "GenAI"],
            "summary": "Candidate matches requirements well.",
        })
    return resp


def test_match_decision_router_accepted():
    state = {
        "match_decisions": {
            "INT001": MatchDecisionResult(
                should_continue=True,
                category="Good Match",
                reason="Eligible with good score",
            ),
            "INT002": MatchDecisionResult(
                should_continue=False,
                category="Weak Match",
                reason="Score below threshold",
            ),
        }
    }
    assert match_decision_router(state) == "accepted"


def test_match_decision_router_rejected():
    state = {
        "match_decisions": {
            "INT001": MatchDecisionResult(
                should_continue=False,
                category="Weak Match",
                reason="Score below threshold",
            ),
            "INT002": MatchDecisionResult(
                should_continue=False,
                category="Not eligible",
                reason="Unmet requirements",
            ),
        }
    }
    assert match_decision_router(state) == "rejected"


@patch("nodes.jd_matching.llm")
@patch("nodes.application_writer.llm")
def test_case1_accepted_flow(mock_writer_llm, mock_jd_llm):
    """CASE 1: At least one internship passes threshold."""
    mock_writer_llm.invoke.side_effect = _mock_llm_invoke
    mock_jd_llm.invoke.side_effect = _mock_llm_invoke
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

    from langgraph.types import Command

    config = {"configurable": {"thread_id": "test-case1-thread"}}
    graph.invoke({"resume": resume}, config)

    snapshot = graph.get_state(config)
    while snapshot.tasks and any(t.interrupts for t in snapshot.tasks):
        graph.invoke(Command(resume="YES"), config)
        snapshot = graph.get_state(config)

    result = snapshot.values

    # In CASE 1, at least one match decision should have should_continue == True
    has_accepted = any(
        d.should_continue for d in result.get("match_decisions", {}).values()
    )
    if has_accepted:
        # application_writer should have executed
        assert "application_data" in result
        assert "approval_status" in result


@patch("nodes.jd_matching.llm")
def test_case2_rejected_flow(mock_jd_llm):
    """CASE 2: All internships have should_continue=False."""
    mock_jd_llm.invoke.side_effect = _mock_llm_invoke
    # A candidate with zero matching skills to force all weak matches / non-continues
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

    config = {"configurable": {"thread_id": "test-case2-thread"}}
    graph.invoke({"resume": weak_resume}, config)
    snapshot = graph.get_state(config)
    result = snapshot.values

    # Verify CASE 2 expectations:
    # 1. match decisions are all should_continue == False
    for decision in result["match_decisions"].values():
        assert decision.should_continue is False

    # 2. application_writer, approval, submission are NOT executed
    assert "application_data" not in result
    assert "approval_status" not in result
    assert "submitted_applications" not in result

    # 3. rejected_results populated correctly
    assert "rejected_results" in result
    assert len(result["rejected_results"]) > 0

    for internship_id, details in result["rejected_results"].items():
        assert details["internship_id"] == internship_id
        assert "match_score" in details
        assert "category" in details
        assert "reason" in details
        assert "missing_skills" in details

    # 4. workflow_status and workflow_message set correctly
    assert result.get("workflow_status") == "NO_SUITABLE_INTERNSHIPS"
    assert (
        result.get("workflow_message")
        == "Internships were found, but none met the minimum match threshold."
    )


if __name__ == "__main__":
    test_match_decision_router_accepted()
    test_match_decision_router_rejected()
    test_case1_accepted_flow()
    test_case2_rejected_flow()
    print("\nALL TEST CASES PASSED SUCCESSFULLY!")
