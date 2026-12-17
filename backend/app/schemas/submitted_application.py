from typing import Optional
from pydantic import BaseModel


class SubmittedApplication(BaseModel):
    internship_id: str
    applicant_id: str
    application_id: str
    success: bool
    status: str
    message: str
    submission_mode: str = "mock"
    external_reference: Optional[str] = None
    application_url: Optional[str] = None
    http_status: Optional[int] = None
    resume_attached: bool = False
    resume_filename: Optional[str] = None
