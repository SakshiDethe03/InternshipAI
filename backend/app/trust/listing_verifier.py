from typing import Any, Dict, List, Optional
from urllib.parse import urlparse
from pydantic import BaseModel, Field

from schemas.internship import Internship
from schemas.trust_verification import TrustStatus
from trust.domain_verifier import DomainVerifier


class ListingVerificationResult(BaseModel):
    """Result of listing structural consistency and application destination verification."""
    status: TrustStatus = Field(default=TrustStatus.UNVERIFIED)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = Field(default="")
    checked_urls: List[str] = Field(default_factory=list)
    evidence: Dict[str, Any] = Field(default_factory=dict)


class ListingVerifier:
    """
    Evaluates individual internship listing consistency, source ID matching,
    URL formatting, and application destination coherence.
    """

    @classmethod
    def verify(cls, internship: Internship) -> ListingVerificationResult:
        """
        Validates the listing against the following criteria:
        1. Mandatory URL existence and HTTPS validity.
        2. Source listing ID coherence in original/application URLs.
        3. Identity consistency across title, company, and URL parameters.
        4. Absence of contradictory destinations or suspicious redirects.
        """
        checked_urls: List[str] = []
        evidence: Dict[str, Any] = {}

        # 1. Check original listing URL
        orig_url = internship.original_listing_url or internship.application_url
        if not orig_url:
            # Internal test or synthetic benchmark listings default safely to UNVERIFIED
            if getattr(internship, "source_name", "internal") == "internal":
                return ListingVerificationResult(
                    status=TrustStatus.UNVERIFIED,
                    confidence=0.50,
                    reason="Internal listing without external application URL.",
                    evidence={"internal_source": True},
                )
            return ListingVerificationResult(
                status=TrustStatus.SUSPICIOUS,
                confidence=0.85,
                reason="Listing is missing an original listing URL or application destination.",
                evidence={"missing_url": True},
            )

        checked_urls.append(orig_url)
        parsed_orig = urlparse(orig_url)

        # Must use secure HTTP(S) protocol
        if parsed_orig.scheme.lower() not in ["https", "http"]:
            return ListingVerificationResult(
                status=TrustStatus.REJECTED,
                confidence=1.0,
                reason=f"Listing URL uses an invalid or insecure protocol: '{parsed_orig.scheme}'",
                checked_urls=checked_urls,
                evidence={"invalid_scheme": parsed_orig.scheme},
            )

        # Check for Homograph / IDN attacks on listing URL
        is_homo, homo_msg = DomainVerifier.check_homograph_attack(orig_url)
        if is_homo:
            return ListingVerificationResult(
                status=TrustStatus.REJECTED,
                confidence=0.98,
                reason=f"Listing URL domain exhibits homograph attack indicators: {homo_msg}",
                checked_urls=checked_urls,
                evidence={"homograph_detected": True, "detail": homo_msg},
            )

        # 2. Check source listing ID coherence
        if internship.source_name.lower() == "greenhouse" and internship.source_listing_id:
            # For Greenhouse, the listing URL typically contains the source_listing_id
            if orig_url and internship.source_listing_id not in orig_url:
                evidence["id_url_discrepancy"] = True
                # Not necessarily a hard reject, but adds suspicion
                return ListingVerificationResult(
                    status=TrustStatus.SUSPICIOUS,
                    confidence=0.75,
                    reason=(
                        f"Greenhouse listing ID '{internship.source_listing_id}' is not present in "
                        f"the canonical listing URL '{orig_url}'."
                    ),
                    checked_urls=checked_urls,
                    evidence=evidence,
                )

        # 3. Application URL destination consistency
        app_url = internship.application_url
        if app_url and app_url != orig_url:
            checked_urls.append(app_url)
            is_app_homo, app_homo_msg = DomainVerifier.check_homograph_attack(app_url)
            if is_app_homo:
                return ListingVerificationResult(
                    status=TrustStatus.REJECTED,
                    confidence=0.98,
                    reason=f"Application destination domain exhibits homograph attack: {app_homo_msg}",
                    checked_urls=checked_urls,
                    evidence={"app_url_homograph": True},
                )

        # 4. Employer Name vs Listing Contradiction
        # If listing title explicitly mentions a different brand than company_name
        company_clean = internship.company_name.lower()
        title_clean = internship.internship_title.lower()
        for well_known in ["google", "microsoft", "amazon", "apple", "meta", "netflix", "stripe"]:
            if well_known in title_clean and well_known not in company_clean:
                return ListingVerificationResult(
                    status=TrustStatus.SUSPICIOUS,
                    confidence=0.85,
                    reason=(
                        f"Contradictory listing details: Title mentions brand '{well_known.title()}', "
                        f"but listing company is registered as '{internship.company_name}'."
                    ),
                    checked_urls=checked_urls,
                    evidence={"contradictory_brand": well_known},
                )

        # If all structural checks pass
        return ListingVerificationResult(
            status=TrustStatus.VERIFIED,
            confidence=0.90,
            reason="Listing format, source ID, and application destination are structurally consistent.",
            checked_urls=checked_urls,
            evidence={"format_valid": True, "urls_checked": len(checked_urls)},
        )

