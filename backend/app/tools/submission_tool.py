import base64
import logging
import mimetypes
import os
import re
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
import httpx

try:
    from schemas.submitted_application import SubmittedApplication
    from schemas.application_schema import ApplicationData
except ModuleNotFoundError:
    from app.schemas.submitted_application import SubmittedApplication
    from app.schemas.application_schema import ApplicationData

logger = logging.getLogger(__name__)

DEFAULT_SUBMISSION_TIMEOUT = 15.0
ANTI_BOT_MARKERS = (
    "captcha",
    "recaptcha",
    "hcaptcha",
    "turnstile",
    "verify you are human",
    "cf-chl",
    "bot protection",
)


def _split_candidate_name(full_name: str) -> tuple[str, str]:
    """Splits a full name into first_name and last_name for ATS payloads."""
    parts = (full_name or "").strip().split(maxsplit=1)
    if not parts:
        return "Candidate", "Applicant"
    if len(parts) == 1:
        return parts[0], parts[0]
    return parts[0], parts[1]


def _extract_greenhouse_board_and_job(
    application: ApplicationData,
    application_url: Optional[str] = None,
    source_listing_id: Optional[str] = None,
) -> tuple[Optional[str], Optional[str]]:
    """Extracts Greenhouse board_token and numeric job_id from metadata or URL."""
    evidence = getattr(application, "trust_evidence", None) or {}
    board_token = evidence.get("board_token")
    job_id = source_listing_id

    candidate_url = application_url or getattr(application, "original_listing_url", None) or ""
    match = re.search(
        r"boards\.greenhouse\.io/([a-zA-Z0-9_-]+)/jobs/([a-zA-Z0-9_-]+)",
        candidate_url,
        re.IGNORECASE,
    )
    if match:
        board_token = board_token or match.group(1)
        job_id = job_id or match.group(2)

    if job_id and job_id.startswith("gh-"):
        trailing = job_id.split("-")[-1]
        if trailing.isdigit():
            job_id = trailing

    return board_token, job_id


def _read_resume_attachment(application: ApplicationData) -> Optional[Tuple[str, bytes, str]]:
    """
    Loads the candidate's actual uploaded resume file copy if present on disk.
    Returns (filename, file_bytes, mime_type) or None.
    """
    raw_path = getattr(application, "resume_file_path", None)
    if not raw_path:
        return None
    p = Path(raw_path)
    if not p.is_file():
        return None
    filename = getattr(application, "resume_filename", None) or p.name
    mime_type, _ = mimetypes.guess_type(filename)
    if not mime_type:
        mime_type = "application/pdf" if p.suffix.lower() == ".pdf" else "application/octet-stream"
    return filename, p.read_bytes(), mime_type


def _build_submission_payload(
    application: ApplicationData,
    attachment: Optional[Tuple[str, bytes, str]] = None,
) -> Dict[str, Any]:
    """Builds a canonical structured JSON submission payload, attaching the resume copy if present."""
    first_name, last_name = _split_candidate_name(application.name)
    materials: Dict[str, Any] = {
        "resume": application.resume,
        "cover_letter": application.cover_letter,
        "answers": application.answers or {},
    }
    if attachment is not None:
        filename, file_bytes, mime_type = attachment
        materials["resume_filename"] = filename
        materials["resume_mime_type"] = mime_type
        materials["resume_file_base64"] = base64.b64encode(file_bytes).decode("ascii")

    return {
        "application_id": application.application_id,
        "internship_id": application.internship_id,
        "candidate": {
            "first_name": first_name,
            "last_name": last_name,
            "full_name": application.name,
            "email": application.email,
            "phone": application.phone,
            "linkedin": application.linkedin,
            "github": application.github,
        },
        "materials": materials,
        "provenance": {
            "source_name": getattr(application, "source_name", "internal"),
            "original_listing_url": getattr(application, "original_listing_url", None),
            "verification_status": getattr(application, "verification_status", "UNVERIFIED"),
        },
    }


def _response_has_anti_bot_gate(resp_text: str) -> bool:
    """Detects CAPTCHA or anti-bot gates so InternshipAI never tries to bypass them."""
    lowered = (resp_text or "").lower()
    return any(marker in lowered for marker in ANTI_BOT_MARKERS)


def _submit_via_webhook(
    application: ApplicationData,
    webhook_url: str,
    application_url: Optional[str],
    timeout: float = DEFAULT_SUBMISSION_TIMEOUT,
) -> SubmittedApplication:
    """Submits structured application payload (including resume copy if attached) to webhook."""
    attachment = _read_resume_attachment(application)
    attached_name = attachment[0] if attachment else None
    payload = _build_submission_payload(application, attachment=attachment)
    headers = {
        "Content-Type": "application/json",
        "Idempotency-Key": application.application_id,
        "X-InternshipAI-Application-ID": application.application_id,
    }
    try:
        response = httpx.post(
            webhook_url,
            json=payload,
            headers=headers,
            timeout=timeout,
            follow_redirects=False,
        )
    except httpx.TimeoutException:
        return SubmittedApplication(
            internship_id=application.internship_id,
            applicant_id=application.email,
            application_id=application.application_id,
            success=False,
            status="FAILED",
            message=f"Submission webhook timed out after {timeout}s; outcome uncertain—check endpoint before retrying.",
            submission_mode="webhook",
            application_url=application_url,
        )
    except httpx.HTTPError as exc:
        return SubmittedApplication(
            internship_id=application.internship_id,
            applicant_id=application.email,
            application_id=application.application_id,
            success=False,
            status="FAILED",
            message=f"Webhook transport error: {exc}",
            submission_mode="webhook",
            application_url=application_url,
        )

    if _response_has_anti_bot_gate(response.text):
        return SubmittedApplication(
            internship_id=application.internship_id,
            applicant_id=application.email,
            application_id=application.application_id,
            success=False,
            status="MANUAL_ACTION_REQUIRED",
            message="Destination endpoint returned an anti-bot/CAPTCHA challenge. Complete submission manually in your browser.",
            submission_mode="webhook",
            application_url=application_url,
            http_status=response.status_code,
        )

    if 200 <= response.status_code < 300:
        ext_ref = None
        try:
            data = response.json()
            if isinstance(data, dict):
                ext_ref = str(
                    data.get("id")
                    or data.get("reference_id")
                    or data.get("confirmation_id")
                    or ""
                ) or None
        except Exception:
            ext_ref = None

        attach_note = f" (resume copy '{attached_name}' attached)" if attached_name else ""
        return SubmittedApplication(
            internship_id=application.internship_id,
            applicant_id=application.email,
            application_id=application.application_id,
            success=True,
            status="SUBMITTED",
            message=f"Application delivered via authorized submission webhook (HTTP {response.status_code}){attach_note}.",
            submission_mode="webhook",
            external_reference=ext_ref,
            application_url=application_url,
            http_status=response.status_code,
            resume_attached=bool(attached_name),
            resume_filename=attached_name,
        )

    if response.status_code in (401, 403):
        return SubmittedApplication(
            internship_id=application.internship_id,
            applicant_id=application.email,
            application_id=application.application_id,
            success=False,
            status="MANUAL_ACTION_REQUIRED",
            message=f"Authorization required at destination (HTTP {response.status_code}). Please submit manually.",
            submission_mode="webhook",
            application_url=application_url,
            http_status=response.status_code,
        )

    return SubmittedApplication(
        internship_id=application.internship_id,
        applicant_id=application.email,
        application_id=application.application_id,
        success=False,
        status="FAILED",
        message=f"Webhook submission rejected with HTTP {response.status_code}.",
        submission_mode="webhook",
        application_url=application_url,
        http_status=response.status_code,
    )


def _submit_via_greenhouse_api(
    application: ApplicationData,
    board_token: str,
    job_id: str,
    api_key: str,
    application_url: Optional[str],
    timeout: float = DEFAULT_SUBMISSION_TIMEOUT,
) -> SubmittedApplication:
    """
    Submits via the official Greenhouse Job Board Application API using an
    authorized board API key (Basic Auth). Sends multipart/form-data with the
    candidate's uploaded resume file copy when available.
    """
    first_name, last_name = _split_candidate_name(application.name)
    endpoint = f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs/{job_id}"
    attachment = _read_resume_attachment(application)
    attached_name = attachment[0] if attachment else None

    payload: Dict[str, Any] = {
        "first_name": first_name,
        "last_name": last_name,
        "email": application.email,
        "cover_letter_text": application.cover_letter,
    }
    if not attachment:
        payload["resume_text"] = application.resume
    if application.phone:
        payload["phone"] = application.phone
    if application.linkedin:
        payload["website_url"] = application.linkedin

    try:
        if attachment:
            filename, file_bytes, mime_type = attachment
            response = httpx.post(
                endpoint,
                data=payload,
                files={"resume": (filename, file_bytes, mime_type)},
                auth=(api_key, ""),
                headers={"Idempotency-Key": application.application_id},
                timeout=timeout,
                follow_redirects=False,
            )
        else:
            response = httpx.post(
                endpoint,
                json=payload,
                auth=(api_key, ""),
                headers={"Idempotency-Key": application.application_id},
                timeout=timeout,
                follow_redirects=False,
            )
    except httpx.TimeoutException:
        return SubmittedApplication(
            internship_id=application.internship_id,
            applicant_id=application.email,
            application_id=application.application_id,
            success=False,
            status="FAILED",
            message=f"Greenhouse API request timed out after {timeout}s.",
            submission_mode="greenhouse_api",
            application_url=application_url,
        )
    except httpx.HTTPError as exc:
        return SubmittedApplication(
            internship_id=application.internship_id,
            applicant_id=application.email,
            application_id=application.application_id,
            success=False,
            status="FAILED",
            message=f"Greenhouse API network error: {exc}",
            submission_mode="greenhouse_api",
            application_url=application_url,
        )

    if _response_has_anti_bot_gate(response.text):
        return SubmittedApplication(
            internship_id=application.internship_id,
            applicant_id=application.email,
            application_id=application.application_id,
            success=False,
            status="MANUAL_ACTION_REQUIRED",
            message="Greenhouse endpoint requires CAPTCHA verification. Open the official listing to submit manually.",
            submission_mode="greenhouse_api",
            application_url=application_url,
            http_status=response.status_code,
        )

    if 200 <= response.status_code < 300:
        ext_ref = None
        try:
            body = response.json()
            if isinstance(body, dict) and body.get("id"):
                ext_ref = str(body["id"])
        except Exception:
            pass
        attach_note = f" with resume copy '{attached_name}'" if attached_name else ""
        return SubmittedApplication(
            internship_id=application.internship_id,
            applicant_id=application.email,
            application_id=application.application_id,
            success=True,
            status="SUBMITTED",
            message=f"Submitted to Greenhouse board '{board_token}'{attach_note} (HTTP {response.status_code}).",
            submission_mode="greenhouse_api",
            external_reference=ext_ref,
            application_url=application_url,
            http_status=response.status_code,
            resume_attached=bool(attached_name),
            resume_filename=attached_name,
        )

    if response.status_code in (401, 403):
        return SubmittedApplication(
            internship_id=application.internship_id,
            applicant_id=application.email,
            application_id=application.application_id,
            success=False,
            status="MANUAL_ACTION_REQUIRED",
            message=f"Greenhouse rejected API credentials (HTTP {response.status_code}). Complete application manually.",
            submission_mode="greenhouse_api",
            application_url=application_url,
            http_status=response.status_code,
        )

    return SubmittedApplication(
        internship_id=application.internship_id,
        applicant_id=application.email,
        application_id=application.application_id,
        success=False,
        status="FAILED",
        message=f"Greenhouse API returned HTTP {response.status_code}.",
        submission_mode="greenhouse_api",
        application_url=application_url,
        http_status=response.status_code,
    )


def submission_tool(
    application: ApplicationData,
    mode: Optional[str] = None,
    application_url: Optional[str] = None,
    source_name: Optional[str] = None,
    source_listing_id: Optional[str] = None,
    webhook_url: Optional[str] = None,
    greenhouse_api_key: Optional[str] = None,
) -> SubmittedApplication:
    """
    Modular application submission boundary.

    Supports:
    - 'mock' (default when no live integration is requested/configured): explicit
      simulated submission for safe testing without contacting employers.
    - 'webhook': sends structured JSON payload with Idempotency-Key to a configured
      authorized webhook URL (SUBMISSION_WEBHOOK_URL).
    - 'greenhouse_api': submits to official Greenhouse Job Board Application API when
      an authorized GREENHOUSE_SUBMISSION_API_KEY is configured.
    - 'live': automatically selects webhook or Greenhouse API when authorized credentials
      exist; otherwise safely returns MANUAL_ACTION_REQUIRED with the official URL
      rather than spoofing success or bypassing portal protections.
    """
    ver_status = (getattr(application, "verification_status", "UNVERIFIED") or "UNVERIFIED").upper()
    resolved_url = application_url or getattr(application, "original_listing_url", None)

    if ver_status in ("REJECTED", "SUSPICIOUS"):
        return SubmittedApplication(
            internship_id=application.internship_id,
            applicant_id=application.email,
            application_id=application.application_id,
            success=False,
            status="BLOCKED_UNSAFE",
            message=f"Blocked unsafe submission for {ver_status} opportunity.",
            submission_mode="blocked",
            application_url=resolved_url,
        )

    effective_mode = (mode or os.getenv("SUBMISSION_MODE", "mock")).strip().lower()
    resolved_webhook = webhook_url or os.getenv("SUBMISSION_WEBHOOK_URL", "").strip() or None
    resolved_gh_key = greenhouse_api_key or os.getenv("GREENHOUSE_SUBMISSION_API_KEY", "").strip() or None
    resolved_source = (source_name or getattr(application, "source_name", "internal") or "internal").strip().lower()

    if effective_mode == "webhook":
        if not resolved_webhook:
            return SubmittedApplication(
                internship_id=application.internship_id,
                applicant_id=application.email,
                application_id=application.application_id,
                success=False,
                status="FAILED",
                message="Webhook submission requested, but SUBMISSION_WEBHOOK_URL is not configured.",
                submission_mode="webhook",
                application_url=resolved_url,
            )
        return _submit_via_webhook(application, resolved_webhook, resolved_url)

    if effective_mode == "greenhouse_api":
        board_token, job_id = _extract_greenhouse_board_and_job(
            application, application_url=resolved_url, source_listing_id=source_listing_id
        )
        if not (resolved_gh_key and board_token and job_id):
            return SubmittedApplication(
                internship_id=application.internship_id,
                applicant_id=application.email,
                application_id=application.application_id,
                success=False,
                status="MANUAL_ACTION_REQUIRED",
                message=(
                    "Greenhouse live API submission requires board_token, job_id, and "
                    "GREENHOUSE_SUBMISSION_API_KEY. Use the official apply URL to submit manually."
                ),
                submission_mode="greenhouse_api",
                application_url=resolved_url,
            )
        return _submit_via_greenhouse_api(
            application, board_token, job_id, resolved_gh_key, resolved_url
        )

    if effective_mode == "live":
        if resolved_webhook:
            return _submit_via_webhook(application, resolved_webhook, resolved_url)

        if resolved_source == "greenhouse" and resolved_gh_key:
            board_token, job_id = _extract_greenhouse_board_and_job(
                application, application_url=resolved_url, source_listing_id=source_listing_id
            )
            if board_token and job_id:
                return _submit_via_greenhouse_api(
                    application, board_token, job_id, resolved_gh_key, resolved_url
                )

        return SubmittedApplication(
            internship_id=application.internship_id,
            applicant_id=application.email,
            application_id=application.application_id,
            success=False,
            status="MANUAL_ACTION_REQUIRED",
            message=(
                "No authorized direct submission API/webhook is configured for this portal. "
                "Open the official application URL to complete submission safely in your browser."
            ),
            submission_mode="manual_required",
            application_url=resolved_url,
        )

    # Explicit Mock / Dry-Run Mode
    logger.info(
        "[MOCK SUBMISSION] Application %s for internship %s (%s)",
        application.application_id,
        application.internship_id,
        application.name,
    )
    print("\n===================================")
    print("SIMULATED SUBMISSION (MOCK MODE)")
    print("===================================")
    print("Application ID:", application.application_id)
    print("Internship ID:", application.internship_id)
    print("Candidate:", application.name)

    mock_attachment = _read_resume_attachment(application)
    mock_attached_name = mock_attachment[0] if mock_attachment else getattr(application, "resume_filename", None)
    return SubmittedApplication(
        internship_id=application.internship_id,
        applicant_id=application.email,
        application_id=application.application_id,
        success=True,
        status="SUBMITTED",
        message="Simulated submission completed in mock mode (not sent to external employer).",
        submission_mode="mock",
        application_url=resolved_url,
        resume_attached=bool(mock_attachment),
        resume_filename=mock_attached_name,
    )
