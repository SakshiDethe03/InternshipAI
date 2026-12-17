from pydantic import BaseModel, Field
from typing import Optional, Dict, Any


class ApplicationData(BaseModel):
    application_id: str
    internship_id: str

    status: str

    # Applicant info
    name: str
    email: str
    phone: Optional[str] = None
    linkedin: Optional[str] = None
    github: Optional[str] = None

    # Applicant Resume
    resume: str
    resume_filename: Optional[str] = Field(
        default=None,
        description="Original filename of the uploaded candidate resume copy (e.g. 'Resume.pdf')."
    )
    resume_file_path: Optional[str] = Field(
        default=None,
        description="Local path to the persisted candidate resume file copy for submission attachment."
    )

    # Application Cover Letter
    cover_letter: str

    # Application answers
    answers: Dict[str, str]

    # Source & Verification Metadata (Milestone: Modular Internship Source)
    source_name: Optional[str] = Field(
        default="internal",
        description="Name of the source platform where the internship originated."
    )
    original_listing_url: Optional[str] = Field(
        default=None,
        description="Original website URL of the internship listing."
    )
    verification_status: Optional[str] = Field(
        default="UNVERIFIED",
        description="Trust verification status at time of application."
    )
    verification_reason: Optional[str] = Field(
        default=None,
        description="Audit notes justifying trust verification status."
    )
    trust_evidence: Optional[Dict[str, Any]] = Field(
        default_factory=dict,
        description="Structured verification audit evidence."
    )
