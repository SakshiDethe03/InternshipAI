from enum import Enum
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone
from pydantic import BaseModel, Field


class TrustStatus(str, Enum):
    """
    Standard trust verification statuses for internships, employers, and listings.
    An internship is never assumed to be verified merely because it was
    discovered on a recognized platform.
    """
    UNVERIFIED = "UNVERIFIED"
    VERIFIED = "VERIFIED"
    SUSPICIOUS = "SUSPICIOUS"
    REJECTED = "REJECTED"


class TrustVerification(BaseModel):
    """
    Structured outcome of the Company Verification & Domain Trust Engine.
    Operates independently from candidate-to-JD matching and eligibility scoring.
    """
    verification_status: str = Field(
        default=TrustStatus.UNVERIFIED.value,
        description="Overall trust verification status: UNVERIFIED, VERIFIED, SUSPICIOUS, or REJECTED."
    )
    company_verification_status: str = Field(
        default=TrustStatus.UNVERIFIED.value,
        description="Verification status of the hiring employer identity."
    )
    listing_verification_status: str = Field(
        default=TrustStatus.UNVERIFIED.value,
        description="Verification status of the specific job posting authenticity and destination."
    )
    verification_reason: Optional[str] = Field(
        default="Pending trust verification.",
        description="Explainable rationale and audit notes justifying the current verification status."
    )
    evidence: Dict[str, Any] = Field(
        default_factory=dict,
        description="Structured key-value audit evidence collected across verification stages."
    )
    risk_indicators: List[str] = Field(
        default_factory=list,
        description="Specific warning or fraud signals detected during inspection."
    )
    verified_domains: List[str] = Field(
        default_factory=list,
        description="List of verified employer and authorized platform domains."
    )
    checked_urls: List[str] = Field(
        default_factory=list,
        description="List of URLs inspected during the verification process."
    )
    confidence: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Confidence score (0.0 to 1.0) in the verification evaluation, kept separate from status."
    )
    last_verified_at: Optional[str] = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="ISO-8601 timestamp of when trust verification was evaluated."
    )
