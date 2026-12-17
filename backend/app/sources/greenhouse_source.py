import html
import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set
import httpx

try:
    from schemas.internship import Internship
    from schemas.trust_verification import TrustStatus
    from sources.base import (
        BaseInternshipSource,
        SourceMetadata,
        SourceError,
        SourceFetchError,
        SourceParseError,
        SourceRateLimitError,
    )
except ModuleNotFoundError:
    from app.schemas.internship import Internship
    from app.schemas.trust_verification import TrustStatus
    from app.sources.base import (
        BaseInternshipSource,
        SourceMetadata,
        SourceError,
        SourceFetchError,
        SourceParseError,
        SourceRateLimitError,
    )

logger = logging.getLogger(__name__)

# =====================================================================
# Constants & Defaults
# =====================================================================

GREENHOUSE_BASE_API_URL = "https://boards-api.greenhouse.io/v1/boards"
DEFAULT_TIMEOUT_SECONDS = 15.0
DEFAULT_MAX_RETRIES = 3

# Regex for detecting internship indicators in titles or descriptions
INTERN_INDICATOR_REGEX = re.compile(
    r"\b(?:intern|internship|co-?op|trainee|apprentice|working\s+student|fellowship)\b",
    re.IGNORECASE,
)

# Common domain keywords for tech/AI internships (using word boundaries for short acronyms)
DEFAULT_TECH_KEYWORDS = [
    r"\bai\b",
    r"\bml\b",
    r"\bmachine\s+learning\b",
    r"\bdeep\s+learning\b",
    r"\bgenerative\s+ai\b",
    r"\bgenai\b",
    r"\bllm\b",
    r"\bnlp\b",
    r"\bcomputer\s+vision\b",
    r"\bagent(?:ic)?\b",
    r"\bpython\b",
    r"\bsoftware\b",
    r"\bswe\b",
    r"\bbackend\b",
    r"\bfull\s*stack\b",
    r"\bdata\s+science\b",
    r"\bdata\s+engineer(?:ing)?\b",
]

# Vocabulary of technical skills to extract from descriptions
SKILL_VOCABULARY = [
    "Python", "PyTorch", "TensorFlow", "Keras", "Scikit-Learn",
    "Generative AI", "LangGraph", "LangChain", "LLMs", "RAG",
    "Machine Learning", "Deep Learning", "NLP", "Computer Vision",
    "Git", "SQL", "Pandas", "NumPy", "Docker", "Kubernetes",
    "AWS", "GCP", "Azure", "FastAPI", "Flask", "Django",
    "React", "TypeScript", "JavaScript", "C++", "Java", "Go", "Rust",
]


# =====================================================================
# HTML Sanitization Helper
# =====================================================================

def clean_html_content(raw_html: Optional[str]) -> str:
    """
    Converts Greenhouse HTML job descriptions into clean, readable plain text.
    Handles HTML entities (including multi-pass unescaping), preserves paragraph
    and list breaks, and removes tags.
    """
    if not raw_html or not str(raw_html).strip():
        return ""

    # 1. Unescape HTML entities (loop handles double-escaped strings like &amp;amp; or &amp;lt;)
    text = raw_html
    for _ in range(3):
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped

    # Replace non-breaking spaces
    text = text.replace("\xa0", " ").replace("&nbsp;", " ")

    # 2. Insert line breaks for common structural block elements
    text = re.sub(r"<(?:br|p|li|h[1-6]|tr)\b[^>]*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(?:p|li|tr|h[1-6])>", "\n", text, flags=re.IGNORECASE)

    # 3. Strip all remaining HTML tags
    text = re.sub(r"<[^>]+>", " ", text)

    # 4. Clean up whitespace per line and remove excessive blank lines
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    cleaned_text = "\n".join(line for line in lines if line)
    return cleaned_text.strip()


# =====================================================================
# Internship Filtering Logic
# =====================================================================

def is_target_internship(
    title: str,
    description: str = "",
    filter_internships_only: bool = True,
    target_patterns: Optional[List[str]] = None,
) -> bool:
    """
    Evaluates whether a job posting is a relevant internship.

    Rules:
    1. If filter_internships_only is True, title must contain an internship indicator
       (e.g., 'intern', 'co-op'). This prevents false positives like 'Retail Associate'
       or 'Senior AI Engineer'.
    2. If target_patterns are provided, title or description must match at least one
       relevant technical/domain keyword.
    """
    if not title:
        return False

    clean_title = title.strip()

    # Rule 1: Internship role check
    if filter_internships_only:
        if not INTERN_INDICATOR_REGEX.search(clean_title):
            # If not in title, check if first paragraph or summary explicitly declares it an internship
            desc_head = description[:300] if description else ""
            if not INTERN_INDICATOR_REGEX.search(desc_head):
                return False

    # Rule 2: Domain / tech keyword match
    patterns = target_patterns if target_patterns is not None else DEFAULT_TECH_KEYWORDS
    if patterns:
        content_to_check = f"{clean_title} {description[:600]}"
        matches_domain = any(
            re.search(pat, content_to_check, re.IGNORECASE) for pat in patterns
        )
        if not matches_domain:
            return False

    return True


# =====================================================================
# Greenhouse Source Adapter
# =====================================================================

class GreenhouseSource(BaseInternshipSource):
    """
    Real-world internship discovery source connecting to the official
    Greenhouse Job Board API.

    API Endpoint:
    GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true

    Features:
    - Multi-board token ingestion.
    - Automatic HTML description parsing & unescaping.
    - Targeted internship & domain filtering.
    - Configurable timeouts and exponential retry backoff.
    - Rate-limit (HTTP 429) backoff handling.
    - Independent UNVERIFIED trust initialization.
    """

    def __init__(
        self,
        board_tokens: Optional[List[str]] = None,
        filter_internships_only: bool = True,
        target_patterns: Optional[List[str]] = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        client: Optional[httpx.Client] = None,
        fail_silently: bool = True,
    ):
        super().__init__(
            metadata=SourceMetadata(
                source_name="greenhouse",
                display_name="Greenhouse Job Board",
                base_url=GREENHOUSE_BASE_API_URL,
                is_active=True,
                supports_pagination=True,
                rate_limit_per_minute=100,
                default_page_size=10,
            )
        )
        self.board_tokens = self._resolve_board_tokens(board_tokens)
        self.filter_internships_only = filter_internships_only
        self.target_patterns = target_patterns
        self.timeout = timeout
        self.max_retries = max_retries
        self._client = client
        self.fail_silently = fail_silently

    @property
    def source_name(self) -> str:
        return "greenhouse"

    @staticmethod
    def _resolve_board_tokens(tokens: Optional[List[str]]) -> List[str]:
        """Resolves board tokens from parameter or GREENHOUSE_BOARD_TOKENS env var."""
        if tokens:
            return [t.strip().lower() for t in tokens if t.strip()]

        env_val = os.getenv("GREENHOUSE_BOARD_TOKENS")
        if env_val:
            return [t.strip().lower() for t in env_val.split(",") if t.strip()]

        # Default verified active boards for live discovery when none configured
        return ["cloudflare", "stripe", "affirm", "scaleai", "databricks"]

    def _get_client(self) -> httpx.Client:
        """Returns injected HTTP client or creates a standard one."""
        if self._client is not None:
            return self._client
        return httpx.Client(
            timeout=self.timeout,
            headers={
                "User-Agent": "InternshipAI-SourceAdapter/1.0 (+https://github.com/SakshiDethe03/InternshipAI)",
                "Accept": "application/json",
            },
        )

    def _fetch_board_jobs(
        self, board_token: str, client: httpx.Client
    ) -> List[Dict[str, Any]]:
        """
        Fetches all published jobs for a single board token with retry and backoff logic.
        Handles HTTP 404 (non-existent board) and HTTP 429 (rate-limiting) gracefully.
        """
        url = f"{GREENHOUSE_BASE_API_URL}/{board_token}/jobs?content=true"
        retries = 0

        while True:
            try:
                logger.debug(f"Fetching Greenhouse board '{board_token}' from {url}")
                resp = client.get(url)

                # HTTP 404: Board does not exist or has no active public board
                if resp.status_code == 404:
                    logger.warning(
                        f"Greenhouse board token '{board_token}' not found (HTTP 404). Skipping board."
                    )
                    return []

                # HTTP 429: Rate limited
                if resp.status_code == 429:
                    retry_after = int(resp.headers.get("Retry-After", 2))
                    if retries < self.max_retries:
                        retries += 1
                        logger.warning(
                            f"Rate limit hit on Greenhouse board '{board_token}'. Backing off for {retry_after}s (attempt {retries}/{self.max_retries})"
                        )
                        time.sleep(retry_after)
                        continue
                    else:
                        raise SourceRateLimitError(
                            f"Rate limit exceeded on Greenhouse board '{board_token}'.",
                            source_name=self.source_name,
                        )

                # 5xx Server Errors: retry with exponential backoff
                if 500 <= resp.status_code < 600:
                    if retries < self.max_retries:
                        retries += 1
                        backoff = 0.5 * (2 ** (retries - 1))
                        logger.warning(
                            f"Server error {resp.status_code} for board '{board_token}'. Retrying in {backoff:.1f}s (attempt {retries}/{self.max_retries})"
                        )
                        time.sleep(backoff)
                        continue
                    resp.raise_for_status()

                # Raise for any other 4xx errors
                resp.raise_for_status()

                # Parse JSON
                try:
                    data = resp.json()
                except Exception as json_err:
                    raise SourceParseError(
                        f"Malformed JSON response from board '{board_token}': {str(json_err)}",
                        source_name=self.source_name,
                    ) from json_err

                raw_jobs = data.get("jobs", [])
                logger.info(
                    f"Successfully fetched {len(raw_jobs)} total listings from Greenhouse board '{board_token}'"
                )

                # Enrich each job with board_token metadata
                for job in raw_jobs:
                    job["_board_token"] = board_token

                return raw_jobs

            except httpx.RequestError as req_err:
                if retries < self.max_retries:
                    retries += 1
                    backoff = 0.5 * (2 ** (retries - 1))
                    logger.warning(
                        f"Network error connecting to Greenhouse board '{board_token}': {req_err}. Retrying in {backoff:.1f}s"
                    )
                    time.sleep(backoff)
                    continue

                if self.fail_silently:
                    logger.error(
                        f"Failed to fetch Greenhouse board '{board_token}' after {self.max_retries} attempts: {req_err}"
                    )
                    return []
                raise SourceFetchError(
                    f"Network error on Greenhouse board '{board_token}': {str(req_err)}",
                    source_name=self.source_name,
                ) from req_err

    def fetch_raw_listings(
        self,
        query: Optional[str] = None,
        page: int = 1,
        page_size: int = 10,
        **kwargs: Any,
    ) -> List[Any]:
        """
        Fetches listings across all configured board tokens, filters for
        targeted internships, and returns a paginated slice.
        """
        all_raw_jobs: List[Dict[str, Any]] = []

        # Use shared or temporary client
        should_close = self._client is None
        client = self._get_client()

        try:
            for board_token in self.board_tokens:
                board_jobs = self._fetch_board_jobs(board_token, client)
                all_raw_jobs.extend(board_jobs)
        finally:
            if should_close:
                client.close()

        # Step 1: Filter for internships and target domain
        filtered_jobs: List[Dict[str, Any]] = []
        for job in all_raw_jobs:
            title = str(job.get("title") or "")
            content = str(job.get("content") or "")
            clean_desc = clean_html_content(content)

            if is_target_internship(
                title=title,
                description=clean_desc,
                filter_internships_only=self.filter_internships_only,
                target_patterns=self.target_patterns,
            ):
                # Attach cleaned description for subsequent parsing
                job["_cleaned_description"] = clean_desc
                filtered_jobs.append(job)

        # Step 2: Query keyword filter (if specified)
        if query:
            q_lower = query.strip().lower()
            query_matched = []
            for job in filtered_jobs:
                title = str(job.get("title") or "").lower()
                board = str(job.get("_board_token") or "").lower()
                desc = str(job.get("_cleaned_description") or "").lower()
                if q_lower in title or q_lower in board or q_lower in desc:
                    query_matched.append(job)
            filtered_jobs = query_matched

        # Step 3: Pagination slice
        start_idx = max(0, (page - 1) * page_size)
        end_idx = start_idx + page_size
        return filtered_jobs[start_idx:end_idx]

    def _extract_skills(self, title: str, description: str) -> List[str]:
        """Scans title and description for known technical skills."""
        combined_text = f"{title}\n{description}"
        found_skills: List[str] = []
        for skill in SKILL_VOCABULARY:
            # Word boundary search for each skill
            pattern = rf"\b{re.escape(skill)}\b"
            if re.search(pattern, combined_text, re.IGNORECASE):
                found_skills.append(skill)
        return found_skills

    def parse_raw_listing(self, raw_item: Any) -> Optional[Internship]:
        """
        Maps a Greenhouse job payload into the standardized canonical Internship model.
        Initializes trust verification to UNVERIFIED.
        """
        if not isinstance(raw_item, dict):
            raise SourceParseError(
                "Greenhouse listing must be a dictionary", source_name=self.source_name
            )

        job_id = raw_item.get("id")
        if not job_id:
            raise SourceParseError(
                "Greenhouse listing missing 'id'", source_name=self.source_name
            )
        source_listing_id = str(job_id).strip()

        # Title
        title = raw_item.get("title")
        if not title or not str(title).strip():
            raise SourceParseError(
                f"Greenhouse job {source_listing_id} missing title",
                source_name=self.source_name,
            )
        internship_title = str(title).strip()

        # Board token / Company identity
        board_token = raw_item.get("_board_token") or "greenhouse"
        company_name = board_token.replace("-", " ").replace("_", " ").title()

        # Description
        clean_desc = (
            raw_item.get("_cleaned_description")
            or clean_html_content(raw_item.get("content"))
        )

        # Location & Work Mode
        loc_obj = raw_item.get("location")
        location_str = "Remote"
        if isinstance(loc_obj, dict):
            location_str = loc_obj.get("name") or "Remote"
        elif isinstance(loc_obj, str) and loc_obj.strip():
            location_str = loc_obj.strip()

        work_mode = self.normalize_work_mode(location_str)
        # Check title/desc for remote indicator if work_mode not yet determined
        if not work_mode:
            if "remote" in internship_title.lower() or "remote" in clean_desc[:200].lower():
                work_mode = "Remote"
            elif "hybrid" in internship_title.lower():
                work_mode = "Hybrid"

        # URLs
        absolute_url = raw_item.get("absolute_url")
        url_str = str(absolute_url).strip() if absolute_url else None

        # Posted timestamp (Greenhouse updated_at)
        posted_at = raw_item.get("updated_at") or datetime.now(timezone.utc).isoformat()

        # Skills
        required_skills = self._extract_skills(internship_title, clean_desc)

        # Canonical ID: greenhouse_{board_token}_{job_id}
        canonical_id = f"greenhouse_{board_token}_{source_listing_id}"

        return Internship(
            internship_id=canonical_id,
            source_name=self.source_name,
            source_listing_id=source_listing_id,
            internship_title=internship_title,
            company_name=company_name,
            description=clean_desc,
            required_skills=required_skills,
            location=location_str,
            work_mode=work_mode,
            stipend=None,  # Greenhouse Job Board API rarely exposes compensation in public schema
            duration=None,
            posted_at=str(posted_at),
            application_url=url_str,
            original_listing_url=url_str,
            # Trust Verification (Requirement 4: ALWAYS start UNVERIFIED)
            verification_status=TrustStatus.UNVERIFIED.value,
            company_verification_status=TrustStatus.UNVERIFIED.value,
            listing_verification_status=TrustStatus.UNVERIFIED.value,
            verification_reason="Newly ingested from Greenhouse public API; pending trust verification.",
        )
