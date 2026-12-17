import html
import logging
import re
import time
from typing import Any, List, Optional
import httpx

try:
    from sources.base import (
        SourceFetchError,
        SourceParseError,
        SourceRateLimitError,
    )
except ModuleNotFoundError:
    from app.sources.base import (
        SourceFetchError,
        SourceParseError,
        SourceRateLimitError,
    )

logger = logging.getLogger(__name__)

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


def clean_html_content(raw_html: Optional[str]) -> str:
    """
    Converts HTML job descriptions into clean, readable plain text.
    Handles multi-pass HTML entities, structural breaks, and strips tags.
    """
    if not raw_html or not str(raw_html).strip():
        return ""

    text = str(raw_html)
    for _ in range(3):
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped

    text = text.replace("\xa0", " ").replace("&nbsp;", " ")
    text = re.sub(r"<(?:br|p|li|h[1-6]|tr)\b[^>]*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(?:p|li|tr|h[1-6])>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)

    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line).strip()


def is_target_internship(
    title: str,
    description: str = "",
    filter_internships_only: bool = True,
    target_patterns: Optional[List[str]] = None,
) -> bool:
    """
    Evaluates whether a job posting is a relevant internship.
    """
    if not title:
        return False

    clean_title = title.strip()

    if filter_internships_only:
        if not INTERN_INDICATOR_REGEX.search(clean_title):
            desc_head = description[:300] if description else ""
            if not INTERN_INDICATOR_REGEX.search(desc_head):
                return False

    patterns = target_patterns if target_patterns is not None else DEFAULT_TECH_KEYWORDS
    if patterns:
        content_to_check = f"{clean_title} {description[:600]}"
        matches_domain = any(
            re.search(pat, content_to_check, re.IGNORECASE) for pat in patterns
        )
        if not matches_domain:
            return False

    return True


def extract_skills_from_text(title: str, description: str) -> List[str]:
    """Scans title and description for known technical skills."""
    combined_text = f"{title}\n{description}"
    found_skills: List[str] = []
    for skill in SKILL_VOCABULARY:
        pattern = rf"\b{re.escape(skill)}\b"
        if re.search(pattern, combined_text, re.IGNORECASE):
            found_skills.append(skill)
    return found_skills


def fetch_json_with_retries(
    client: httpx.Client,
    url: str,
    source_name: str,
    board_label: str,
    max_retries: int = DEFAULT_MAX_RETRIES,
    fail_silently: bool = True,
) -> Optional[Any]:
    """
    Shared HTTP GET + JSON parser with 404 handling, 429 Retry-After backoff,
    5xx exponential backoff, and malformed JSON detection.
    """
    retries = 0
    while True:
        try:
            resp = client.get(url)

            if resp.status_code == 404:
                logger.warning(
                    f"[{source_name}] Board '{board_label}' not found (HTTP 404). Skipping."
                )
                return None

            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", 2))
                if retries < max_retries:
                    retries += 1
                    logger.warning(
                        f"[{source_name}] Rate limit on '{board_label}'. Backing off {retry_after}s ({retries}/{max_retries})"
                    )
                    time.sleep(retry_after)
                    continue
                raise SourceRateLimitError(
                    f"Rate limit exceeded on {source_name} board '{board_label}'.",
                    source_name=source_name,
                )

            if 500 <= resp.status_code < 600:
                if retries < max_retries:
                    retries += 1
                    backoff = 0.5 * (2 ** (retries - 1))
                    time.sleep(backoff)
                    continue
                resp.raise_for_status()

            resp.raise_for_status()

            try:
                return resp.json()
            except Exception as json_err:
                raise SourceParseError(
                    f"Malformed JSON response from {source_name} board '{board_label}': {json_err}",
                    source_name=source_name,
                ) from json_err

        except httpx.RequestError as req_err:
            if retries < max_retries:
                retries += 1
                backoff = 0.5 * (2 ** (retries - 1))
                time.sleep(backoff)
                continue
            if fail_silently:
                logger.error(
                    f"[{source_name}] Failed to fetch '{board_label}' after {max_retries} attempts: {req_err}"
                )
                return None
            raise SourceFetchError(
                f"Network error on {source_name} board '{board_label}': {req_err}",
                source_name=source_name,
            ) from req_err
