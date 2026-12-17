from typing import List, Tuple
from schemas.trust_verification import TrustStatus, TrustVerification
from trust.company_verifier import CompanyVerificationResult
from trust.listing_verifier import ListingVerificationResult
from trust.scam_detector import ScamCheckResult


class TrustPolicy:
    """
    Decides overall trust status and enforces autonomous application safety rules.
    Decoupled from candidate resume matching scores.
    """

    @classmethod
    def evaluate_overall_status(
        cls,
        company_result: CompanyVerificationResult,
        listing_result: ListingVerificationResult,
        scam_result: ScamCheckResult,
    ) -> Tuple[TrustStatus, float, str]:
        """
        Synthesizes company identity, listing consistency, and scam detection into
        a single authoritative TrustStatus with confidence and explanation.

        Precedence Rules:
        1. Confirmed fraud / critical scam signals -> REJECTED.
        2. Homograph / invalid scheme / domain spoofing -> REJECTED.
        3. Multiple suspicious indicators / impersonation risk -> SUSPICIOUS.
        4. Independent company verification + listing consistency + zero scam signals -> VERIFIED.
        5. Incomplete / unverified third-party listing without red flags -> UNVERIFIED.
        """
        # Rule 1: Immediate Rejection on Critical Scam Flags
        if scam_result.has_critical_indicators:
            reasons = "; ".join(scam_result.critical_indicators)
            return (
                TrustStatus.REJECTED,
                0.99,
                f"Rejected due to critical scam indicators: {reasons}.",
            )

        # Rule 2: Immediate Rejection on Hard Listing Failures
        if listing_result.status == TrustStatus.REJECTED:
            return (
                TrustStatus.REJECTED,
                listing_result.confidence,
                f"Rejected due to listing integrity failure: {listing_result.reason}",
            )

        # Rule 3: Immediate Rejection on Hard Company Failures
        if company_result.status == TrustStatus.REJECTED:
            return (
                TrustStatus.REJECTED,
                company_result.confidence,
                f"Rejected due to company identity invalidity: {company_result.reason}",
            )

        # Rule 4: Suspicious Status
        # Lookalikes, unauthorized ATS board tokens, contradictory brands, or accumulated scam warnings
        if (
            company_result.status == TrustStatus.SUSPICIOUS
            or listing_result.status == TrustStatus.SUSPICIOUS
            or scam_result.warning_indicators
        ):
            reasons: List[str] = []
            if company_result.status == TrustStatus.SUSPICIOUS:
                reasons.append(company_result.reason)
            if listing_result.status == TrustStatus.SUSPICIOUS:
                reasons.append(listing_result.reason)
            if scam_result.warning_indicators:
                reasons.append(f"Risk warnings: {', '.join(scam_result.warning_indicators)}")

            return (
                TrustStatus.SUSPICIOUS,
                max(company_result.confidence, listing_result.confidence, scam_result.risk_score),
                f"Flagged as suspicious: {' | '.join(reasons)}",
            )

        # Rule 5: Verified Status
        # Both company AND listing must be VERIFIED with zero scam warnings
        if (
            company_result.status == TrustStatus.VERIFIED
            and listing_result.status == TrustStatus.VERIFIED
            and not scam_result.warning_indicators
            and not scam_result.has_critical_indicators
        ):
            combined_conf = round(
                (company_result.confidence * 0.6) + (listing_result.confidence * 0.4), 2
            )
            return (
                TrustStatus.VERIFIED,
                combined_conf,
                f"Authenticity verified: {company_result.reason}",
            )

        # Rule 6: Default Honest Fallback (UNVERIFIED)
        # Listing appears benign but lacks independent registry proof
        return (
            TrustStatus.UNVERIFIED,
            round((company_result.confidence + listing_result.confidence) / 2, 2),
            f"Unverified opportunity: {company_result.reason}",
        )

    @classmethod
    def can_apply_autonomously(cls, trust: TrustVerification) -> Tuple[bool, str]:
        """
        Autonomous Application Safety Policy:
        - VERIFIED: Eligible for autonomous submission if match criteria are met.
        - UNVERIFIED: Blocked from autonomous submission (requires user authorization).
        - SUSPICIOUS: Blocked and permanently flagged for manual safety review.
        - REJECTED: Blocked completely.
        """
        status = str(trust.verification_status).upper()

        if status == TrustStatus.VERIFIED.value:
            return (
                True,
                "Listing and employer are independently verified; eligible for autonomous application.",
            )

        if status == TrustStatus.UNVERIFIED.value:
            return (
                False,
                "Listing is UNVERIFIED; blocked from autonomous submission. Requires explicit human review.",
            )

        if status == TrustStatus.SUSPICIOUS.value:
            return (
                False,
                f"Listing flagged as SUSPICIOUS; autonomous submission blocked. Audit reason: {trust.verification_reason}",
            )

        if status == TrustStatus.REJECTED.value:
            return (
                False,
                f"Listing is REJECTED as fraudulent or unsafe. Audit reason: {trust.verification_reason}",
            )

        return False, "Unknown trust verification status; autonomous submission blocked."

