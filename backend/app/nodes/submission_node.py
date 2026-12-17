from datetime import datetime, timezone
from state.agent_state import AIApplicationAgentState
from tools.submission_tool import submission_tool
from db.repository import get_application_repository


def submission_node(state: AIApplicationAgentState):
    """This node submits applications to the internship platform and records submission status in persistent storage."""

    applications = state["application_data"]
    approval_status = state["approval_status"]
    state_internships = {
        i.internship_id: i for i in (state.get("internships") or []) if hasattr(i, "internship_id")
    }

    repo = get_application_repository()
    submitted_applications = {}

    for internship_id, status in approval_status.items():

        if status == "APPROVED":
            application = applications[internship_id]

            # Autonomous safety gate: Block any REJECTED or SUSPICIOUS listing from submission
            ver_status = (getattr(application, "verification_status", "UNVERIFIED") or "UNVERIFIED").upper()
            if ver_status in ["REJECTED", "SUSPICIOUS"]:
                repo.update_application_status(
                    application.application_id,
                    "BLOCKED_UNSAFE",
                    submission_mode="blocked",
                    submission_message=f"Blocked unsafe submission for {ver_status} listing.",
                )
                application.status = "BLOCKED_UNSAFE"
                continue

            internship_obj = state_internships.get(internship_id)
            app_url = getattr(internship_obj, "application_url", None) if internship_obj else None
            src_name = getattr(internship_obj, "source_name", None) if internship_obj else None
            src_listing_id = getattr(internship_obj, "source_listing_id", None) if internship_obj else None

            if not app_url:
                db_internship = repo.get_internship_by_id(internship_id)
                if db_internship:
                    app_url = db_internship.get("application_url")
                    src_name = src_name or db_internship.get("source_name")
                    src_listing_id = src_listing_id or db_internship.get("source_listing_id")

            result = submission_tool(
                application,
                application_url=app_url,
                source_name=src_name,
                source_listing_id=src_listing_id,
            )

            if result.success:
                now_iso = datetime.now(timezone.utc).isoformat()
                repo.update_application_status(
                    application.application_id,
                    "SUBMITTED",
                    submitted_at=now_iso,
                    submission_mode=result.submission_mode,
                    external_reference=result.external_reference,
                    submission_message=result.message,
                )
                application.status = "SUBMITTED"
            else:
                target_status = result.status if result.status in ("MANUAL_ACTION_REQUIRED", "BLOCKED_UNSAFE") else "FAILED"
                repo.update_application_status(
                    application.application_id,
                    target_status,
                    submission_mode=result.submission_mode,
                    external_reference=result.external_reference,
                    submission_message=result.message,
                )
                application.status = target_status

            submitted_applications[internship_id] = result

    return {
        "submitted_applications": submitted_applications,
        "application_data": applications,
    }
