from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import logging

from schemas.internship import Internship
from schemas.trust_verification import TrustStatus, TrustVerification
from trust.registry import CompanyRegistry
from trust.domain_verifier import DomainVerifier
from trust.company_verifier import CompanyVerifier
from trust.listing_verifier import ListingVerifier
from trust.scam_detector import ScamDetector
from trust.policies import TrustPolicy

logger = logging.getLogger(__name__)


class TrustVerificationEngine:
    """
    Dedicated Company Verification & Domain Trust Engine.
    Operates independently from candidate resume matching to prevent automated
    applications to fraudulent, impersonated, or unsafe internship postings.
    """

    def __init__(self, registry: Optional[CompanyRegistry] = None):
        self.registry = registry or CompanyRegistry()
        self.company_verifier = CompanyVerifier(registry=self.registry)
        self.listing_verifier = ListingVerifier()
        self.scam_detector = ScamDetector()
        self.policy = TrustPolicy()

    def verify_internship(self, internship: Internship) -> TrustVerification:
        """
        Executes the complete multi-stage trust verification pipeline for an internship:
        1. Company identity verification against authorized registry.
        2. Listing format, source ID, and application destination coherence.
        3. Rule-based scam and fraud indicator detection.
        4. Authoritative policy synthesis into TrustVerification.
        5. Updates canonical internship model in-place.
        """
        now_iso = datetime.now(timezone.utc).isoformat()

        # Step 1: Company Identity Check
        company_res = self.company_verifier.verify(
            company_name=internship.company_name,
            source_name=internship.source_name,
            application_url=internship.application_url,
            original_listing_url=internship.original_listing_url,
        )

        # Step 2: Listing Coherence Check
        listing_res = self.listing_verifier.verify(internship)

        # Step 3: Scam & Fraud Detection
        scam_res = self.scam_detector.evaluate(
            title=internship.internship_title,
            description=internship.description,
            application_url=internship.application_url,
            original_listing_url=internship.original_listing_url,
            company_name=internship.company_name,
        )

        # Step 4: Policy Evaluation & Synthesis
        overall_status, confidence, reason = self.policy.evaluate_overall_status(
            company_result=company_res,
            listing_result=listing_res,
            scam_result=scam_res,
        )

        # Step 5: Consolidate Audit Artifacts
        evidence: Dict[str, Any] = {
            "company_evaluation": company_res.evidence,
            "listing_evaluation": listing_res.evidence,
            "scam_evaluation": scam_res.details,
            "company_name": internship.company_name,
            "source_name": internship.source_name,
        }

        risk_indicators = scam_res.critical_indicators + scam_res.warning_indicators
        checked_urls = list(set(listing_res.checked_urls))
        verified_domains = list(set(company_res.verified_domains))

        trust_obj = TrustVerification(
            verification_status=overall_status.value,
            company_verification_status=company_res.status.value,
            listing_verification_status=listing_res.status.value,
            verification_reason=reason,
            evidence=evidence,
            risk_indicators=risk_indicators,
            verified_domains=verified_domains,
            checked_urls=checked_urls,
            confidence=confidence,
            last_verified_at=now_iso,
        )

        # Synchronize canonical Internship instance
        internship.verification_status = overall_status.value
        internship.company_verification_status = company_res.status.value
        internship.listing_verification_status = listing_res.status.value
        internship.verification_reason = reason
        internship.trust_confidence = confidence
        internship.trust_evidence = evidence
        internship.risk_indicators = risk_indicators
        internship.last_verified_at = now_iso

        logger.info(
            f"Trust evaluation for '{internship.internship_id}' ({internship.company_name}): "
            f"STATUS={overall_status.value} (conf={confidence:.2f}) - {reason}"
        )

        return trust_obj

    def verify_internships(self, internships: List[Internship]) -> List[Internship]:
        """Runs the trust verification pipeline across a batch of internships."""
        for item in internships:
            self.verify_internship(item)
        return internships

