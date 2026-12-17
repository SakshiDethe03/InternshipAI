from state.agent_state import AIApplicationAgentState


def rejected_results_node(state: AIApplicationAgentState):
    """Processes and displays internships that were rejected based on match decisions."""

    decisions = state.get("match_decisions", {})
    jd_matching_results = state.get("jd_matching_results", {})

    rejected_results = {}

    for internship_id, decision in decisions.items():
        if not decision.should_continue:
            jd_match = jd_matching_results.get(internship_id)

            match_score = jd_match.match_score if jd_match else 0
            missing_skills = jd_match.missing_skills if jd_match else []
            matched_skills = jd_match.matched_skills if jd_match else []

            rejected_results[internship_id] = {
                "internship_id": internship_id,
                "match_score": match_score,
                "category": decision.category,
                "reason": decision.reason,
                "missing_skills": missing_skills,
                "matched_skills": matched_skills,
            }

    print("\n===================================")
    print("NO SUITABLE INTERNSHIPS FOUND")
    print("===================================")

    for internship_id, details in rejected_results.items():
        print(f"\nInternship: {internship_id}")
        score_val = details["match_score"]
        if isinstance(score_val, (int, float)):
            print(f"Match Score: {score_val:.0f}%")
        else:
            print(f"Match Score: {score_val}%")
        print(f"Category: {details['category']}")
        print(f"Reason: {details['reason']}")
        missing_str = (
            ", ".join(details["missing_skills"])
            if details["missing_skills"]
            else "None"
        )
        print(f"Missing Skills: {missing_str}")

    return {
        "rejected_results": rejected_results,
        "workflow_status": "NO_SUITABLE_INTERNSHIPS",
        "workflow_message": "Internships were found, but none met the minimum match threshold.",
    }
