import logging
from typing import Any, Dict, List

from state.agent_state import AIApplicationAgentState
from schemas.internship import Internship
from schemas.trust_verification import TrustStatus
from trust.engine import TrustVerificationEngine

logger = logging.getLogger(__name__)


def trust_evaluation_node(state: AIApplicationAgentState) -> Dict[str, Any]:
    """
    Evaluates authenticity and safety for all discovered internships
    using TrustVerificationEngine.

    Filters out REJECTED (fraudulent) and SUSPICIOUS listings before
    eligibility evaluation and application drafting.
    """
    internships: List[Internship] = state.get("internships", [])
    engine = TrustVerificationEngine()

    trust_evaluations: Dict[str, Dict[str, Any]] = {}
    blocked_internships: Dict[str, Dict[str, Any]] = {}
    active_internships: List[Internship] = []

    print("\n===================================")
    print("TRUST VERIFICATION ENGINE AUDIT")
    print("===================================")

    for internship in internships:
        # Evaluate trust status using dedicated engine
        trust_res = engine.verify_internship(internship)

        # Fail-safe check: never treat missing or empty status as VERIFIED
        raw_status = (internship.verification_status or "").strip().upper()
        if not raw_status or raw_status not in [
            TrustStatus.VERIFIED.value,
            TrustStatus.UNVERIFIED.value,
            TrustStatus.SUSPICIOUS.value,
            TrustStatus.REJECTED.value,
        ]:
            raw_status = TrustStatus.UNVERIFIED.value
            internship.verification_status = TrustStatus.UNVERIFIED.value
            internship.verification_reason = "Missing or unrecognized trust status; defaulted to UNVERIFIED for safety."

        trust_evaluations[internship.internship_id] = trust_res.model_dump()

        print(
            f"[{internship.internship_id}] {internship.company_name} - {internship.internship_title}: "
            f"STATUS={raw_status} (conf={trust_res.confidence:.2f})"
        )
        print(f"    Reason: {internship.verification_reason}")
        if trust_res.risk_indicators:
            print(f"    Risk Indicators: {', '.join(trust_res.risk_indicators)}")

        # Enforce routing rules:
        # REJECTED or SUSPICIOUS -> blocked from continuing
        if raw_status in [TrustStatus.REJECTED.value, TrustStatus.SUSPICIOUS.value]:
            blocked_internships[internship.internship_id] = {
                "internship_id": internship.internship_id,
                "company_name": internship.company_name,
                "internship_title": internship.internship_title,
                "verification_status": raw_status,
                "verification_reason": internship.verification_reason,
                "risk_indicators": trust_res.risk_indicators,
                "evidence": trust_res.evidence,
                "confidence": trust_res.confidence,
            }
            logger.warning(
                f"[SECURITY AUDIT] Blocked {raw_status} internship {internship.internship_id}: "
                f"{internship.verification_reason}"
            )
        else:
            # VERIFIED or UNVERIFIED -> proceed to matching
            active_internships.append(internship)

    if not active_internships:
        logger.warning("All discovered internships were blocked by trust verification.")
        return {
            "internships": [],
            "trust_evaluations": trust_evaluations,
            "blocked_internships": blocked_internships,
            "workflow_status": "TRUST_VERIFICATION_BLOCKED",
            "workflow_message": "All discovered internship opportunities were blocked by trust verification.",
        }

    return {
        "internships": active_internships,
        "trust_evaluations": trust_evaluations,
        "blocked_internships": blocked_internships,
    }


def trust_router(state: AIApplicationAgentState) -> str:
    """
    Routes the LangGraph workflow based on trust evaluation outcomes:
    - 'proceed': at least one non-blocked (VERIFIED or UNVERIFIED) opportunity exists.
    - 'blocked': all opportunities were blocked (REJECTED or SUSPICIOUS) or none exist.
    """
    workflow_status = state.get("workflow_status")
    if workflow_status == "TRUST_VERIFICATION_BLOCKED":
        return "blocked"

    internships = state.get("internships", [])
    if not internships:
        return "blocked"

    return "proceed"


def blocked_trust_node(state: AIApplicationAgentState) -> Dict[str, Any]:
    """
    Terminal node displaying audit explanations for opportunities blocked
    by the Trust Verification Engine.
    """
    blocked = state.get("blocked_internships", {})

    print("\n===================================")
    print("OPPORTUNITIES BLOCKED BY TRUST VERIFICATION")
    print("===================================")

    for item_id, details in blocked.items():
        print(f"\nOpportunity: {item_id}")
        print(f"Company: {details.get('company_name')}")
        print(f"Title: {details.get('internship_title')}")
        print(f"Status: {details.get('verification_status')}")
        print(f"Reason: {details.get('verification_reason')}")
        risks = details.get("risk_indicators", [])
        if risks:
            print(f"Risk Signals: {', '.join(risks)}")

    return {
        "workflow_status": "TRUST_VERIFICATION_BLOCKED",
        "workflow_message": "Opportunities blocked by trust verification.",
    }

