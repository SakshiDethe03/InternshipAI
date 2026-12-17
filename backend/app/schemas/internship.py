from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, model_validator

try:
    from schemas.trust_verification import TrustStatus, TrustVerification
except ModuleNotFoundError:
    from app.schemas.trust_verification import TrustStatus, TrustVerification


class Internship(BaseModel):
    """
    Standardized, canonical model representing an internship posting from any source.
    Accommodates multiple source websites, rich metadata, and trust verification.
    """
    internship_id: str = Field(
        description="Globally unique identifier for the internship within InternshipAI."
    )
    source_name: str = Field(
        default="internal",
        description="Name of the source platform or website (e.g., 'mock_portal', 'internshala', 'linkedin')."
    )
    source_listing_id: Optional[str] = Field(
        default=None,
        description="Original identifier used by the source website or platform."
    )
    internship_title: str = Field(
        description="Job title or role of the internship (e.g., 'AI/ML Intern')."
    )
    company_name: str = Field(
        description="Name of the hiring organization or employer."
    )
    description: str = Field(
        description="Full job description and responsibility overview."
    )
    required_skills: List[str] = Field(
        default_factory=list,
        description="List of technical and non-technical skills required for the role."
    )
    eligibility_criteria: Optional[List[str]] = Field(
        default=None,
        description="Specific eligibility requirements such as graduation year, degree, or GPA."
    )
    location: str = Field(
        default="Remote",
        description="Geographic location of the internship or 'Remote'."
    )
    work_mode: Optional[str] = Field(
        default=None,
        description="Work arrangement: 'Remote', 'On-site', or 'Hybrid'."
    )
    stipend: Optional[str] = Field(
        default=None,
        description="Compensation or stipend details if specified."
    )
    duration: Optional[str] = Field(
        default=None,
        description="Expected duration of the internship (e.g., '3 months', '6 months')."
    )
    posted_at: str = Field(
        description="ISO-8601 formatted timestamp when the internship was posted."
    )
    application_deadline: Optional[str] = Field(
        default=None,
        description="ISO-8601 formatted timestamp or date of the application deadline."
    )
    application_url: Optional[str] = Field(
        default=None,
        description="Direct external URL for applying to the internship."
    )
    original_listing_url: Optional[str] = Field(
        default=None,
        description="Canonical URL of the original web page where the listing was found."
    )
    fetched_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="ISO-8601 timestamp when this record was scraped or ingested."
    )

    # -------------------------------------------------------------
    # Trust & Authenticity Verification Fields
    # -------------------------------------------------------------
    verification_status: str = Field(
        default=TrustStatus.UNVERIFIED.value,
        description="Overall trust status: UNVERIFIED, VERIFIED, SUSPICIOUS, or REJECTED."
    )
    company_verification_status: str = Field(
        default=TrustStatus.UNVERIFIED.value,
        description="Verification status of the hiring company identity."
    )
    listing_verification_status: str = Field(
        default=TrustStatus.UNVERIFIED.value,
        description="Verification status of the specific job posting."
    )
    verification_reason: Optional[str] = Field(
        default=None,
        description="Explanation or audit notes justifying the current verification status."
    )
    last_verified_at: Optional[str] = Field(
        default=None,
        description="Timestamp of when verification was last evaluated."
    )
    trust_evidence: Dict[str, Any] = Field(
        default_factory=dict,
        description="Detailed audit evidence dictionary gathered by TrustVerificationEngine."
    )
    risk_indicators: List[str] = Field(
        default_factory=list,
        description="Risk indicators flagged by TrustVerificationEngine."
    )
    trust_confidence: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Confidence score computed by the trust engine."
    )

    # -------------------------------------------------------------
    # Legacy Compatibility Fields
    # -------------------------------------------------------------
    experience: Optional[str] = Field(
        default=None,
        description="Target candidate experience level (e.g., 'Fresher', '0-1 years')."
    )

    @model_validator(mode="before")
    @classmethod
    def handle_legacy_and_alias_fields(cls, data: Any) -> Any:
        """
        Ensures full backward compatibility with existing code that passes
        'company', 'role', or 'requirements'.
        """
        if isinstance(data, dict):
            data = dict(data)

            # Map company <-> company_name
            if "company" in data and "company_name" not in data:
                data["company_name"] = data["company"]
            elif "company_name" in data and "company" not in data:
                data["company"] = data["company_name"]

            # Map role <-> internship_title
            if "role" in data and "internship_title" not in data:
                data["internship_title"] = data["role"]
            elif "internship_title" in data and "role" not in data:
                data["role"] = data["internship_title"]

            # Map requirements <-> required_skills
            if "requirements" in data and "required_skills" not in data:
                data["required_skills"] = data["requirements"]
            elif "required_skills" in data and "requirements" not in data:
                data["requirements"] = data["required_skills"]

            # Ensure source_name has a sensible default
            if "source_name" not in data or not data["source_name"]:
                data["source_name"] = "internal"

            # Ensure location has a sensible default
            if "location" not in data or not data["location"]:
                data["location"] = "Remote"

        return data

    @property
    def company(self) -> str:
        """Backward compatible accessor for company_name."""
        return self.company_name

    @property
    def role(self) -> str:
        """Backward compatible accessor for internship_title."""
        return self.internship_title

    @property
    def requirements(self) -> List[str]:
        """Backward compatible accessor for required_skills."""
        return self.required_skills

    def get_trust_verification(self) -> TrustVerification:
        """Returns the structured trust verification sub-object."""
        return TrustVerification(
            verification_status=self.verification_status,
            company_verification_status=self.company_verification_status,
            listing_verification_status=self.listing_verification_status,
            verification_reason=self.verification_reason,
            evidence=self.trust_evidence,
            risk_indicators=self.risk_indicators,
            confidence=self.trust_confidence,
            last_verified_at=self.last_verified_at,
        )
