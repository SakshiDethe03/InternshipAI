from state.agent_state import AIApplicationAgentState
from nodes.application_writer import write_application, generate_application_id
from db.repository import get_application_repository


def application_writer_node(state: AIApplicationAgentState):

    resume = state["resume"]
    internships = state["internships"]

    match_decisions = state["match_decisions"]
    jd_matching_results = state["jd_matching_results"]

    # Preserve any existing application records already present in state
    existing_applications = state.get("application_data") or {}
    application_data = dict(existing_applications)

    repo = get_application_repository()

    for internship in internships:

        decision = match_decisions[internship.internship_id]

        print("\n================ APPLICATION WRITER DEBUG ================")
        print("Internship:", internship.internship_id)
        print("Company:", internship.company)
        print("Should continue:", decision.should_continue)
        print("Category:", decision.category)
        print("Reason:", decision.reason)

        if not decision.should_continue:
            print("Skipping application for:", internship.internship_id)
            continue

        # Trust safety check: Never generate drafts for REJECTED or SUSPICIOUS opportunities
        ver_status = (getattr(internship, "verification_status", "UNVERIFIED") or "UNVERIFIED").upper()
        if ver_status in ["REJECTED", "SUSPICIOUS"]:
            print(f"Skipping application for {internship.internship_id} due to {ver_status} trust status.")
            continue

        # Deterministic application ID for candidate + internship
        expected_app_id = generate_application_id(
            resume.email, internship.internship_id
        )

        # 1. Check in-state memory first
        if (
            internship.internship_id in application_data
            and application_data[internship.internship_id].application_id == expected_app_id
        ):
            print(
                f"Reusing in-state application {expected_app_id} for internship {internship.internship_id}"
            )
            continue

        # 2. Check persistent SQLite storage
        persisted_app = repo.get_application_by_candidate_and_internship(
            resume.email, internship.internship_id
        )
        if persisted_app:
            print(
                f"Reusing persisted application {persisted_app.application_id} for internship {internship.internship_id}"
            )
            application_data[internship.internship_id] = persisted_app
            continue

        # 3. Generate new draft using LLM if not present in memory or storage
        jd_match = jd_matching_results[internship.internship_id]

        application = write_application(
            resume=resume,
            internship=internship,
            jd_match=jd_match,
        )

        # 4. Save newly generated application to persistent SQLite storage
        internship_title = (
            f"{internship.role} at {internship.company}"
            if hasattr(internship, "company")
            else internship.role
        )
        saved_app = repo.create_application(
            application,
            internship_title=internship_title,
            source_name=getattr(internship, "source_name", "internal"),
            original_listing_url=getattr(internship, "original_listing_url", None),
            verification_status=getattr(internship, "verification_status", "UNVERIFIED"),
            verification_reason=getattr(internship, "verification_reason", None),
            trust_evidence=getattr(internship, "trust_evidence", None),
        )

        application_data[internship.internship_id] = saved_app

        print("Application created and persisted:", saved_app.application_id)

    print("\nApplications created:")
    print(list(application_data.keys()))

    return {"application_data": application_data}
