from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from schemas.trust_verification import TrustStatus
from trust.domain_verifier import DomainVerifier
from trust.registry import CompanyRegistry, CompanyRegistryEntry


class CompanyVerificationResult(BaseModel):
    """Result of company identity and employer provenance evaluation."""
    status: TrustStatus = Field(default=TrustStatus.UNVERIFIED)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = Field(default="")
    verified_domains: List[str] = Field(default_factory=list)
    evidence: Dict[str, Any] = Field(default_factory=dict)


class CompanyVerifier:
    """
    Evaluates employer identity, matching company credentials against
    the authorized company registry and ATS board authorizations.
    """

    def __init__(self, registry: Optional[CompanyRegistry] = None):
        self.registry = registry or CompanyRegistry()

    def verify(
        self,
        company_name: str,
        source_name: str,
        application_url: Optional[str] = None,
        original_listing_url: Optional[str] = None,
    ) -> CompanyVerificationResult:
        """
        Validates company identity using multi-point verification:
        1. Registry membership & authorized domains.
        2. Authorized ATS board token linkage (for Greenhouse, Lever, etc.).
        3. Prevention of employer impersonation / unauthorized ATS board tokens.
        """
        if not company_name or not company_name.strip():
            return CompanyVerificationResult(
                status=TrustStatus.REJECTED,
                confidence=1.0,
                reason="Employer name is missing or empty in listing.",
                evidence={"error": "missing_company_name"},
            )

        clean_company = company_name.strip()
        matched_entry = self.registry.find_by_name(clean_company)

        # -------------------------------------------------------------
        # Scenario A: Company is present in the Verified Registry
        # -------------------------------------------------------------
        if matched_entry:
            # 1. Verify ATS board token for Greenhouse, Lever, or Ashby uniformly
            ats_hosts = {
                "greenhouse": ["boards.greenhouse.io"],
                "lever": ["jobs.lever.co"],
                "ashby": ["jobs.ashbyhq.com"],
            }
            platform, extracted_token = DomainVerifier.extract_ats_board(
                application_url or "", source_hint=source_name
            )
            if not extracted_token:
                p2, t2 = DomainVerifier.extract_ats_board(
                    original_listing_url or "", source_hint=source_name
                )
                platform = platform or p2
                extracted_token = t2

            if platform and extracted_token:
                display_platform = platform.title()
                is_auth = self.registry.is_board_authorized(
                    matched_entry.company_name, platform, extracted_token
                )
                if is_auth:
                    return CompanyVerificationResult(
                        status=TrustStatus.VERIFIED,
                        confidence=0.95,
                        reason=(
                            f"Employer '{matched_entry.company_name}' is verified in registry with "
                            f"authorized {display_platform} board token '{extracted_token}'."
                        ),
                        verified_domains=matched_entry.official_domains + ats_hosts.get(platform, []),
                        evidence={
                            "registry_match": matched_entry.canonical_slug,
                            "ats_platform": platform,
                            "board_token": extracted_token,
                            "token_authorized": True,
                        },
                    )
                return CompanyVerificationResult(
                    status=TrustStatus.SUSPICIOUS,
                    confidence=0.90,
                    reason=(
                        f"Listing claims to be from '{matched_entry.company_name}', but uses "
                        f"unauthorized {display_platform} board token '{extracted_token}'."
                    ),
                    verified_domains=matched_entry.official_domains,
                    evidence={
                        "registry_match": matched_entry.canonical_slug,
                        "ats_platform": platform,
                        "board_token": extracted_token,
                        "token_authorized": False,
                        "impersonation_risk": True,
                    },
                )

            # 2. If application URL is on official company domain
            if application_url:
                app_domain = DomainVerifier.extract_domain(application_url)
                for trusted_dom in matched_entry.official_domains + matched_entry.careers_domains:
                    if DomainVerifier.is_same_or_subdomain(app_domain, trusted_dom):
                        return CompanyVerificationResult(
                            status=TrustStatus.VERIFIED,
                            confidence=0.90,
                            reason=(
                                f"Employer '{matched_entry.company_name}' is verified in registry, and "
                                f"application URL points to official domain '{app_domain}'."
                            ),
                            verified_domains=matched_entry.official_domains,
                            evidence={
                                "registry_match": matched_entry.canonical_slug,
                                "domain_match": app_domain,
                            },
                        )

            # In registry, but application URL destination is external or unknown
            return CompanyVerificationResult(
                status=TrustStatus.UNVERIFIED,
                confidence=0.60,
                reason=(
                    f"Employer '{matched_entry.company_name}' is in registry, but application destination "
                    f"could not be independently linked to an authorized domain."
                ),
                verified_domains=matched_entry.official_domains,
                evidence={
                    "registry_match": matched_entry.canonical_slug,
                    "destination_unlinked": True,
                },
            )

        # -------------------------------------------------------------
        # Scenario B: Company is NOT in the Verified Registry
        # -------------------------------------------------------------
        # Check if the domain/URL is trying to impersonate a known brand
        all_registered_brands = [e.company_name for e in self.registry._entries_by_slug.values()]
        cand_domain = DomainVerifier.extract_domain(application_url or original_listing_url or "")

        is_lookalike, spoofed_brand, lookalike_reason = DomainVerifier.check_lookalike_domain(
            cand_domain, all_registered_brands
        )
        if is_lookalike:
            return CompanyVerificationResult(
                status=TrustStatus.SUSPICIOUS,
                confidence=0.85,
                reason=lookalike_reason,
                evidence={"lookalike_domain": cand_domain, "spoofed_brand": spoofed_brand},
            )

        # Honest default: Company is not in verified registry
        return CompanyVerificationResult(
            status=TrustStatus.UNVERIFIED,
            confidence=0.30,
            reason=(
                f"Employer '{clean_company}' is not registered in the verified company registry; "
                f"further independent verification required."
            ),
            evidence={"company_name": clean_company, "in_registry": False},
        )

