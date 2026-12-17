from langgraph.types import interrupt
from state.agent_state import AIApplicationAgentState
from db.repository import get_application_repository


def approval_node(state: AIApplicationAgentState):
    """Approval node using LangGraph interrupt() for Human-in-the-Loop review and saving decisions."""

    applications = state.get("application_data", {})

    if not applications:
        raise ValueError("No applications found in state.")

    repo = get_application_repository()
    autonomous_mode = state.get("autonomous_mode", False)
    approval_status = {}

    for internship_id, application in applications.items():

        # Defense-in-depth: Immediately block any REJECTED or SUSPICIOUS listing from approval/submission
        ver_status = (getattr(application, "verification_status", "UNVERIFIED") or "UNVERIFIED").upper()
        if ver_status in ["REJECTED", "SUSPICIOUS"]:
            approval_status[internship_id] = "REJECTED"
            application.status = "BLOCKED_UNSAFE"
            repo.update_application_status(application.application_id, "BLOCKED_UNSAFE")
            continue

        # Autonomous mode safety: Only VERIFIED listings can be autonomously submitted
        # UNVERIFIED listings MUST NEVER bypass Human-in-the-Loop review!
        if autonomous_mode and ver_status == "VERIFIED":
            approval_status[internship_id] = "APPROVED"
            application.status = "APPROVED"
            repo.update_application_status(application.application_id, "APPROVED")
            continue

        payload = {
            "application_id": application.application_id,
            "internship_id": internship_id,
            "status": application.status,
            "verification_status": ver_status,
            "verification_reason": getattr(application, "verification_reason", None) or "Pending trust verification.",
            "trust_evidence": getattr(application, "trust_evidence", {}) or {},
            "name": application.name,
            "email": application.email,
            "phone": application.phone,
            "linkedin": application.linkedin,
            "github": application.github,
            "cover_letter": application.cover_letter,
            "answers": application.answers,
        }

        # Pause execution and send payload to human reviewer via LangGraph interrupt
        user_response = interrupt(payload)

        if isinstance(user_response, dict):
            decision = str(user_response.get("decision", "")).strip().upper()
        else:
            decision = str(user_response).strip().upper()

        if decision in ["YES", "APPROVED"]:
            approval_status[internship_id] = "APPROVED"
            application.status = "APPROVED"
            repo.update_application_status(application.application_id, "APPROVED")
        else:
            approval_status[internship_id] = "REJECTED"
            application.status = "REJECTED"
            repo.update_application_status(application.application_id, "REJECTED")

    return {
        "approval_status": approval_status,
        "application_data": applications,
    }
