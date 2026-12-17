import base64
import io
import mimetypes
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from sources.utils import SKILL_VOCABULARY
except ModuleNotFoundError:
    from app.sources.utils import SKILL_VOCABULARY

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
MAX_RESUME_BYTES = 5 * 1024 * 1024  # 5 MB

EXTRA_RESUME_SKILLS = [
    "LangChain", "LangGraph", "FastAPI", "Flask", "Django", "SQLite", "PostgreSQL",
    "Docker", "Kubernetes", "AWS", "GCP", "Azure", "PyTorch", "TensorFlow",
    "Scikit-Learn", "HuggingFace", "OpenAI", "OpenRouter", "RAG", "LLMs",
    "Machine Learning", "Deep Learning", "Generative AI", "NLP", "Computer Vision",
    "Git", "GitHub", "REST API", "TypeScript", "JavaScript", "React", "Next.js",
]


def get_resume_storage_dir(db_path: Optional[str] = None) -> Path:
    """
    Resolves the storage directory for uploaded candidate resume files.
    Uses INTERNSHIP_AI_RESUME_DIR if set, or co-locates a 'resumes' folder
    alongside the active SQLite database (so tests using tmp_path stay isolated).
    """
    env_dir = os.getenv("INTERNSHIP_AI_RESUME_DIR", "").strip()
    if env_dir:
        p = Path(env_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    if db_path and db_path != ":memory:":
        p = Path(db_path).resolve().parent / "resumes"
        p.mkdir(parents=True, exist_ok=True)
        return p

    p = Path(__file__).resolve().parent.parent / "data" / "resumes"
    p.mkdir(parents=True, exist_ok=True)
    return p


def sanitize_filename(filename: str) -> str:
    """Sanitizes user-supplied filenames to prevent path traversal or invalid characters."""
    base = Path(filename or "resume.pdf").name
    cleaned = re.sub(r"[^a-zA-Z0-9._-]", "_", base).strip("._")
    return cleaned or "resume.pdf"


def extract_text_from_bytes(file_bytes: bytes, ext: str) -> str:
    """Extracts readable plain text from .pdf, .docx, .txt, or .md resume bytes."""
    ext_lower = ext.lower()
    if ext_lower == ".pdf":
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(file_bytes))
            pages_text = []
            for page in reader.pages:
                txt = page.extract_text() or ""
                if txt.strip():
                    pages_text.append(txt.strip())
            return "\n\n".join(pages_text).strip()
        except Exception as exc:
            raise ValueError(f"Could not read PDF file: {exc}") from exc

    if ext_lower == ".docx":
        import docx

        try:
            document = docx.Document(io.BytesIO(file_bytes))
            parts = [p.text.strip() for p in document.paragraphs if p.text and p.text.strip()]
            for table in document.tables:
                for row in table.rows:
                    row_text = " | ".join(c.text.strip() for c in row.cells if c.text and c.text.strip())
                    if row_text:
                        parts.append(row_text)
            return "\n".join(parts).strip()
        except Exception as exc:
            raise ValueError(f"Could not read DOCX file: {exc}") from exc

    if ext_lower in (".txt", ".md"):
        try:
            return file_bytes.decode("utf-8").strip()
        except UnicodeDecodeError:
            return file_bytes.decode("latin-1", errors="ignore").strip()

    raise ValueError(f"Unsupported resume file format '{ext}'. Allowed: .pdf, .docx, .txt, .md")


def extract_resume_fields(raw_text: str) -> Dict[str, Any]:
    """
    Deterministically extracts contact details and known technical skills
    from resume text without inventing or hallucinating facts.
    """
    extracted: Dict[str, Any] = {}
    if not raw_text:
        return extracted

    # Email
    email_match = re.search(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", raw_text)
    if email_match:
        extracted["email"] = email_match.group(0).lower()

    # Phone (international or 10-digit formats)
    phone_match = re.search(r"(?:\+?\d{1,3}[\s-]?)?(?:\(?\d{3,4}\)?[\s-]?)?\d{3,5}[\s-]?\d{4,5}", raw_text)
    if phone_match:
        digits = re.sub(r"\D", "", phone_match.group(0))
        if 10 <= len(digits) <= 13:
            extracted["phone"] = phone_match.group(0).strip()

    # LinkedIn & GitHub URLs
    li_match = re.search(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[a-zA-Z0-9_-]+/?", raw_text, re.IGNORECASE)
    if li_match:
        extracted["linkedin"] = li_match.group(0)

    gh_match = re.search(r"(?:https?://)?(?:www\.)?github\.com/[a-zA-Z0-9_-]+/?", raw_text, re.IGNORECASE)
    if gh_match:
        extracted["github"] = gh_match.group(0)

    # Candidate Name (first short clean text line if it doesn't look like email/url/heading)
    for line in raw_text.splitlines():
        cand = line.strip()
        if (
            cand
            and 2 <= len(cand.split()) <= 4
            and "@" not in cand
            and "http" not in cand.lower()
            and not any(ch.isdigit() for ch in cand)
            and cand.lower() not in ("resume", "curriculum vitae", "cv")
        ):
            extracted["name"] = cand
            break

    # Technical Skills
    vocab = list(dict.fromkeys(list(SKILL_VOCABULARY) + EXTRA_RESUME_SKILLS))
    found_skills: List[str] = []
    for skill in vocab:
        if re.search(rf"(?<!\w){re.escape(skill)}(?!\w)", raw_text, re.IGNORECASE):
            found_skills.append(skill)
    if found_skills:
        extracted["skills"] = found_skills

    return extracted


def save_and_parse_resume(
    filename: str,
    file_bytes: bytes,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Validates, saves, and parses an uploaded candidate resume file (.pdf, .docx, .txt, .md).
    Returns saved file metadata and deterministically extracted resume fields.
    """
    if not file_bytes:
        raise ValueError("Uploaded resume file is empty.")
    if len(file_bytes) > MAX_RESUME_BYTES:
        raise ValueError(f"Resume file exceeds maximum allowed size of {MAX_RESUME_BYTES // (1024 * 1024)} MB.")

    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(
            f"Unsupported resume format '{ext or 'none'}'. Please upload PDF, DOCX, TXT, or MD."
        )

    raw_text = extract_text_from_bytes(file_bytes, ext)
    storage_dir = get_resume_storage_dir(db_path=db_path)
    target_path = storage_dir / safe_name
    target_path.write_bytes(file_bytes)

    mime_type, _ = mimetypes.guess_type(safe_name)
    if not mime_type:
        mime_type = (
            "application/pdf"
            if ext == ".pdf"
            else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            if ext == ".docx"
            else "text/plain"
        )

    extracted = extract_resume_fields(raw_text)

    return {
        "resume_filename": safe_name,
        "resume_file_path": str(target_path),
        "resume_mime_type": mime_type,
        "resume_size_bytes": len(file_bytes),
        "raw_text": raw_text,
        "extracted": extracted,
    }


def decode_base64_file_payload(content_base64: str) -> bytes:
    """Decodes raw base64 or Data URL ('data:application/pdf;base64,...') into bytes."""
    raw = (content_base64 or "").strip()
    if not raw:
        raise ValueError("Missing base64 file content.")
    if "," in raw and raw.lower().startswith("data:"):
        raw = raw.split(",", 1)[1]
    try:
        return base64.b64decode(raw, validate=True)
    except Exception as exc:
        raise ValueError(f"Invalid base64 resume payload: {exc}") from exc
