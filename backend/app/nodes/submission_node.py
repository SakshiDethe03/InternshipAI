from datetime import datetime, timezone
from state.agent_state import AIApplicationAgentState
from tools.submission_tool import submission_tool
from db.repository import get_application_repository


def submission_node(state: AIApplicationAgentState):
    """This node submits applications to the internship platform and records submission status in persistent storage."""

    applications = state["application_data"]
    approval_status = state["approval_status"]

    repo = get_application_repository()
    submitted_applications = {}

    for internship_id, status in approval_status.items():

        if status == "APPROVED":
            application = applications[internship_id]

            # Autonomous safety gate: Block any REJECTED or SUSPICIOUS listing from submission
            ver_status = (getattr(application, "verification_status", "UNVERIFIED") or "UNVERIFIED").upper()
            if ver_status in ["REJECTED", "SUSPICIOUS"]:
                repo.update_application_status(application.application_id, "BLOCKED_UNSAFE")
                application.status = "BLOCKED_UNSAFE"
                continue

            result = submission_tool(application)

            if result.success:
                now_iso = datetime.now(timezone.utc).isoformat()
                repo.update_application_status(
                    application.application_id, "SUBMITTED", submitted_at=now_iso
                )
                application.status = "SUBMITTED"
            else:
                repo.update_application_status(application.application_id, "FAILED")
                application.status = "FAILED"

            submitted_applications[internship_id] = result

    return {
        "submitted_applications": submitted_applications,
        "application_data": applications,
    }
