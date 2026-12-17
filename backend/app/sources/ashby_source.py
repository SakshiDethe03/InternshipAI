import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import httpx

try:
    from schemas.internship import Internship
    from schemas.trust_verification import TrustStatus
    from sources.base import BaseInternshipSource, SourceMetadata, SourceParseError
    from sources.utils import (
        DEFAULT_MAX_RETRIES,
        DEFAULT_TIMEOUT_SECONDS,
        clean_html_content,
        extract_skills_from_text,
        fetch_json_with_retries,
        is_target_internship,
    )
except ModuleNotFoundError:
    from app.schemas.internship import Internship
    from app.schemas.trust_verification import TrustStatus
    from app.sources.base import BaseInternshipSource, SourceMetadata, SourceParseError
    from app.sources.utils import (
        DEFAULT_MAX_RETRIES,
        DEFAULT_TIMEOUT_SECONDS,
        clean_html_content,
        extract_skills_from_text,
        fetch_json_with_retries,
        is_target_internship,
    )

logger = logging.getLogger(__name__)

ASHBY_BASE_API_URL = "https://api.ashbyhq.com/posting-api/job-board"


class AshbySource(BaseInternshipSource):
    """
    Read-only internship discovery adapter connecting to the public Ashby Job Board API.
    Endpoint: GET https://api.ashbyhq.com/posting-api/job-board/{job_board_name}
    """

    def __init__(
        self,
        board_names: Optional[List[str]] = None,
        filter_internships_only: bool = True,
        target_patterns: Optional[List[str]] = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        client: Optional[httpx.Client] = None,
        fail_silently: bool = True,
    ):
        super().__init__(
            metadata=SourceMetadata(
                source_name="ashby",
                display_name="Ashby Job Board",
                base_url=ASHBY_BASE_API_URL,
                is_active=True,
                supports_pagination=True,
                rate_limit_per_minute=100,
                default_page_size=10,
            )
        )
        self.board_names = self._resolve_board_names(board_names)
        self.filter_internships_only = filter_internships_only
        self.target_patterns = target_patterns
        self.timeout = timeout
        self.max_retries = max_retries
        self._client = client
        self.fail_silently = fail_silently

    @property
    def source_name(self) -> str:
        return "ashby"

    @staticmethod
    def _resolve_board_names(names: Optional[List[str]]) -> List[str]:
        if names is not None:
            return [n.strip() for n in names if n.strip()]
        env_val = os.getenv("ASHBY_BOARD_NAMES", "")
        if env_val.strip():
            return [n.strip() for n in env_val.split(",") if n.strip()]
        return []

    def _get_client(self) -> httpx.Client:
        if self._client is not None:
            return self._client
        return httpx.Client(
            timeout=self.timeout,
            headers={
                "User-Agent": "InternshipAI-SourceAdapter/1.0",
                "Accept": "application/json",
            },
        )

    def fetch_raw_listings(
        self,
        query: Optional[str] = None,
        page: int = 1,
        page_size: int = 10,
        **kwargs: Any,
    ) -> List[Any]:
        if not self.board_names:
            return []

        all_raw: List[Dict[str, Any]] = []
        should_close = self._client is None
        client = self._get_client()

        try:
            for board in self.board_names:
                url = f"{ASHBY_BASE_API_URL}/{board}"
                data = fetch_json_with_retries(
                    client=client,
                    url=url,
                    source_name=self.source_name,
                    board_label=board,
                    max_retries=self.max_retries,
                    fail_silently=self.fail_silently,
                )
                if isinstance(data, dict):
                    jobs = data.get("jobs", [])
                    if isinstance(jobs, list):
                        for job in jobs:
                            if isinstance(job, dict):
                                job["_board_name"] = board
                                all_raw.append(job)
        finally:
            if should_close:
                client.close()

        filtered: List[Dict[str, Any]] = []
        for job in all_raw:
            title = str(job.get("title") or "")
            raw_desc = job.get("descriptionPlain") or clean_html_content(job.get("descriptionHtml"))
            desc = str(raw_desc or "")
            if is_target_internship(
                title=title,
                description=desc,
                filter_internships_only=self.filter_internships_only,
                target_patterns=self.target_patterns,
            ):
                job["_cleaned_description"] = desc
                filtered.append(job)

        if query:
            q_lower = query.strip().lower()
            filtered = [
                j
                for j in filtered
                if q_lower in str(j.get("title") or "").lower()
                or q_lower in str(j.get("_board_name") or "").lower()
                or q_lower in str(j.get("_cleaned_description") or "").lower()
            ]

        start_idx = max(0, (page - 1) * page_size)
        return filtered[start_idx : start_idx + page_size]

    def parse_raw_listing(self, raw_item: Any) -> Optional[Internship]:
        if not isinstance(raw_item, dict):
            raise SourceParseError("Ashby listing must be a dictionary", source_name=self.source_name)

        job_id = raw_item.get("id")
        if not job_id:
            raise SourceParseError("Ashby listing missing 'id'", source_name=self.source_name)
        source_listing_id = str(job_id).strip()

        title = raw_item.get("title")
        if not title or not str(title).strip():
            raise SourceParseError(
                f"Ashby job {source_listing_id} missing title",
                source_name=self.source_name,
            )
        internship_title = str(title).strip()

        board_name = raw_item.get("_board_name") or "ashby"
        company_name = board_name.replace("-", " ").replace("_", " ").title()

        clean_desc = str(
            raw_item.get("_cleaned_description")
            or raw_item.get("descriptionPlain")
            or clean_html_content(raw_item.get("descriptionHtml"))
            or ""
        )

        location_str = str(raw_item.get("location") or "Remote").strip() or "Remote"

        if raw_item.get("isRemote") is True:
            work_mode = "Remote"
        else:
            workplace = raw_item.get("workplaceType") or location_str
            work_mode = self.normalize_work_mode(str(workplace))

        job_url = raw_item.get("jobUrl")
        apply_url = raw_item.get("applyUrl") or job_url

        posted_at = raw_item.get("publishedAt") or datetime.now(timezone.utc).isoformat()
        skills = extract_skills_from_text(internship_title, clean_desc)
        canonical_id = f"ashby_{board_name.lower()}_{source_listing_id}"

        return Internship(
            internship_id=canonical_id,
            source_name=self.source_name,
            source_listing_id=source_listing_id,
            internship_title=internship_title,
            company_name=company_name,
            description=clean_desc,
            required_skills=skills,
            location=location_str,
            work_mode=work_mode,
            posted_at=str(posted_at),
            application_url=str(apply_url).strip() if apply_url else None,
            original_listing_url=str(job_url).strip() if job_url else None,
            verification_status=TrustStatus.UNVERIFIED.value,
            company_verification_status=TrustStatus.UNVERIFIED.value,
            listing_verification_status=TrustStatus.UNVERIFIED.value,
            verification_reason="Newly ingested from Ashby public API; pending trust verification.",
        )
