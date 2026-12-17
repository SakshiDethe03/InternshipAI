from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

try:
    from schemas.internship import Internship
    from schemas.trust_verification import TrustStatus
    from sources.base import (
        BaseInternshipSource,
        SourceMetadata,
        SourceParseError,
    )
except ModuleNotFoundError:
    from app.schemas.internship import Internship
    from app.schemas.trust_verification import TrustStatus
    from app.sources.base import (
        BaseInternshipSource,
        SourceMetadata,
        SourceParseError,
    )


class MockInternshipSource(BaseInternshipSource):
    """
    Mock adapter representing an external internship job board platform.
    Demonstrates:
    - Ingesting heterogeneous raw input formats (camelCase, snake_case, abbreviated).
    - Missing optional fields handling without hallucinating values.
    - Dropping malformed / invalid records gracefully.
    - Internal deduplication.
    - Preserving provenance and source metadata.
    """

    def __init__(self, sample_data: Optional[List[Dict[str, Any]]] = None):
        super().__init__(
            metadata=SourceMetadata(
                source_name="mock_portal",
                display_name="Mock Internship Portal",
                base_url="https://mockinternships.example.com",
                is_active=True,
                supports_pagination=True,
                rate_limit_per_minute=120,
                default_page_size=10,
            )
        )
        self._custom_sample_data = sample_data

    @property
    def source_name(self) -> str:
        return "mock_portal"

    def _get_default_mock_data(self) -> List[Dict[str, Any]]:
        """Provides realistic mock listings in various real-world raw formats."""
        now = datetime.now(timezone.utc)
        return [
            # Format A: CamelCase keys (typical of REST/JSON APIs)
            {
                "id": "MOCK-101",
                "jobTitle": "AI/ML Engineering Intern",
                "employer": "NeuralForge AI",
                "techStack": ["Python", "PyTorch", "Generative AI", "Git"],
                "stipend": "₹25,000/month",
                "duration": "6 months",
                "location": "Remote",
                "workMode": "work from home",
                "postedDate": (now - timedelta(hours=2)).isoformat(),
                "details": "Work on deep learning and transformer pipelines for enterprise AI systems.",
                "applyLink": "https://mockinternships.example.com/apply/MOCK-101",
                "listingUrl": "https://mockinternships.example.com/listings/MOCK-101",
            },
            # Format B: snake_case keys (typical of Python/Scrapy scrapers)
            {
                "listing_id": "MOCK-102",
                "title": "GenAI & RAG Solutions Intern",
                "company": "CognitiveStream",
                "requirements": ["Python", "LangGraph", "LLMs", "RAG", "SQL"],
                "compensation": "₹20,000/month",
                "period": "3 months",
                "city": "Bangalore",
                "mode": "hybrid",
                "posted_at": (now - timedelta(hours=3)).isoformat(),
                "description": "Design and build production RAG agents using LangGraph and vector search.",
                "application_url": "https://cognitivestream.example.com/careers/intern-102",
                "url": "https://mockinternships.example.com/listings/MOCK-102",
            },
            # Format C: Incomplete record with missing optional fields (no stipend, no duration, no eligibility)
            {
                "listing_id": "MOCK-103",
                "title": "Computer Vision Research Intern",
                "company": "VisionPulse Labs",
                "skills": ["Python", "OpenCV", "Machine Learning"],
                "posted_at": (now - timedelta(hours=5)).isoformat(),
                "description": "Assist in computer vision research and benchmarking object detection models.",
                "city": "Remote",
                "mode": "Remote",
                "listing_url": "https://mockinternships.example.com/listings/MOCK-103",
            },
            # Format D: Duplicate record of MOCK-101 (same ID) to test deduplication
            {
                "id": "MOCK-101",
                "jobTitle": "AI/ML Engineering Intern",
                "employer": "NeuralForge AI",
                "techStack": ["Python", "PyTorch"],
                "postedDate": (now - timedelta(hours=2)).isoformat(),
                "details": "Duplicate posting for testing deduplication.",
            },
            # Format E: Incomplete / Invalid record (missing required job title)
            {
                "id": "MOCK-INVALID-01",
                "employer": "IncompleteCorp",
                "details": "Missing job title and skills.",
            },
            # Format F: Incomplete / Invalid record (missing required company name)
            {
                "id": "MOCK-INVALID-02",
                "title": "Ghost Intern Role",
                "description": "Missing company name.",
            },
            # Format G: Duplicate record with different ID but same company + title + location
            {
                "id": "MOCK-104-DUP",
                "jobTitle": "GenAI & RAG Solutions Intern",
                "employer": "CognitiveStream",
                "techStack": ["Python", "LangGraph"],
                "location": "Bangalore",
                "postedDate": (now - timedelta(hours=1)).isoformat(),
                "details": "Cross-posted duplicate role.",
            },
        ]

    def fetch_raw_listings(
        self,
        query: Optional[str] = None,
        page: int = 1,
        page_size: int = 10,
        **kwargs: Any,
    ) -> List[Any]:
        """Simulates fetching paginated raw listings with optional query filtering."""
        all_data = self._custom_sample_data or self._get_default_mock_data()

        # Optional query filter
        if query:
            q_lower = query.strip().lower()
            filtered = []
            for item in all_data:
                title = str(item.get("jobTitle") or item.get("title") or "").lower()
                company = str(item.get("employer") or item.get("company") or "").lower()
                desc = str(item.get("details") or item.get("description") or "").lower()
                skills = item.get("techStack") or item.get("requirements") or item.get("skills") or []
                skills_str = " ".join(str(s).lower() for s in skills)
                if q_lower in title or q_lower in company or q_lower in desc or q_lower in skills_str:
                    filtered.append(item)
            all_data = filtered

        # Pagination slice
        start_idx = max(0, (page - 1) * page_size)
        end_idx = start_idx + page_size
        return all_data[start_idx:end_idx]

    def parse_raw_listing(self, raw_item: Any) -> Optional[Internship]:
        """
        Parses diverse raw formats into the standardized Internship model.
        Returns None or raises SourceParseError for unparseable records.
        """
        if not isinstance(raw_item, dict):
            raise SourceParseError("Raw listing must be a dictionary", source_name=self.source_name)

        # 1. Extract source listing ID
        source_id = raw_item.get("id") or raw_item.get("listing_id")
        if not source_id:
            # Cannot identify listing
            raise SourceParseError("Listing missing identifier", source_name=self.source_name)
        source_id = str(source_id).strip()

        # 2. Extract Title / Role (Mandatory)
        title = raw_item.get("jobTitle") or raw_item.get("title")
        if not title or not str(title).strip():
            raise SourceParseError(f"Listing {source_id} missing mandatory title", source_name=self.source_name)
        title = str(title).strip()

        # 3. Extract Company / Employer (Mandatory)
        company = raw_item.get("employer") or raw_item.get("company")
        if not company or not str(company).strip():
            raise SourceParseError(f"Listing {source_id} missing mandatory company", source_name=self.source_name)
        company = str(company).strip()

        # 4. Extract Description
        description = raw_item.get("details") or raw_item.get("description") or ""

        # 5. Extract Required Skills
        raw_skills = (
            raw_item.get("techStack")
            or raw_item.get("requirements")
            or raw_item.get("skills")
            or []
        )
        if isinstance(raw_skills, list):
            required_skills = [str(s).strip() for s in raw_skills if str(s).strip()]
        elif isinstance(raw_skills, str):
            required_skills = [s.strip() for s in raw_skills.split(",") if s.strip()]
        else:
            required_skills = []

        # 6. Extract Location & Work Mode
        raw_location = raw_item.get("location") or raw_item.get("city") or "Remote"
        location = str(raw_location).strip() or "Remote"
        raw_mode = raw_item.get("workMode") or raw_item.get("mode")
        work_mode = self.normalize_work_mode(str(raw_mode) if raw_mode else None)

        # 7. Extract Compensation & Duration
        stipend = raw_item.get("stipend") or raw_item.get("compensation")
        stipend = str(stipend).strip() if stipend else None

        duration = raw_item.get("duration") or raw_item.get("period")
        duration = str(duration).strip() if duration else None

        # 8. Extract Posted Date
        posted_at = (
            raw_item.get("postedDate")
            or raw_item.get("posted_at")
            or datetime.now(timezone.utc).isoformat()
        )

        # 9. Extract URLs
        app_url = raw_item.get("applyLink") or raw_item.get("application_url")
        listing_url = (
            raw_item.get("listingUrl")
            or raw_item.get("url")
            or raw_item.get("listing_url")
        )

        # 10. Canonical Internship ID
        canonical_id = self.generate_canonical_id(source_id)

        # Build standardized Internship
        return Internship(
            internship_id=canonical_id,
            source_name=self.source_name,
            source_listing_id=source_id,
            internship_title=title,
            company_name=company,
            description=description,
            required_skills=required_skills,
            location=location,
            work_mode=work_mode,
            stipend=stipend,
            duration=duration,
            posted_at=str(posted_at),
            application_url=str(app_url) if app_url else None,
            original_listing_url=str(listing_url) if listing_url else None,
            # Trust evaluation default
            verification_status=TrustStatus.UNVERIFIED.value,
            company_verification_status=TrustStatus.UNVERIFIED.value,
            listing_verification_status=TrustStatus.UNVERIFIED.value,
        )

