from langgraph.types import Command

from app.schemas.resume import Resume
from graph.internship_graph import graph


def run_main():
    resume = Resume(
        name="Sakshi Dethe",
        email="sakshi@example.com",
        phone="1234567890",
        linkedin="linkedin.com/in/sakshi",
        github="github.com/SakshiDethe03",
        role="AI Engineer",
        experience="Fresher",
        skills=["Python", "LangGraph", "LLMS", "RAG"],
        projects=["AI Support Agent", "AI Recruitment Agent"],
        summary="Final-year B.Tech student interested in Agentic AI.",
    )

    initial_state = {"resume": resume}
    config = {"configurable": {"thread_id": "internship-application-session"}}

    print("\nStarting Internship Application Workflow...")

    # 1. Initial Graph Invocation
    graph.invoke(initial_state, config)

    # 2. Check for HITL Interrupts & handle resume loop
    snapshot = graph.get_state(config)

    while snapshot.tasks and any(t.interrupts for t in snapshot.tasks):
        for task in snapshot.tasks:
            for interrupt_obj in task.interrupts:
                payload = interrupt_obj.value

                print("\n============================")
                print("APPLICATION REQUIRES APPROVAL")
                print("============================")
                print("Application ID:", payload.get("application_id"))
                print("Internship ID:", payload.get("internship_id"))
                print("Status:", payload.get("status"))
                print(f"Candidate: {payload.get('name')} ({payload.get('email')})")
                print("\nCover Letter:")
                print(payload.get("cover_letter"))

                if payload.get("answers"):
                    print("\nAnswers:")
                    for q, a in payload.get("answers", {}).items():
                        print(f"Q: {q}\nA: {a}")

                user_input = input("\nDo you want to approve this application? (YES/NO): ").strip().upper()

                # 3. Resume the SAME graph execution thread
                graph.invoke(Command(resume=user_input), config)

        snapshot = graph.get_state(config)

    result = snapshot.values

    print("\n=============================")
    print("WORKFLOW STATUS")
    print("=============================")
    print("Status:", result.get("workflow_status"))
    print("Message:", result.get("workflow_message"))

    print("\n===============================")
    print("FINAL RESULT")
    print("===============================")
    print("Submitted Applications:")
    submitted = result.get("submitted_applications", {})
    if submitted:
        for app_id, sub_app in submitted.items():
            print(f"[{app_id}] Success: {sub_app.success} | Status: {sub_app.status}")
    else:
        print("None submitted.")


if __name__ == "__main__":
    run_main()
