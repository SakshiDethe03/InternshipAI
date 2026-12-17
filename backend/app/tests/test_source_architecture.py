import pytest
import sqlite3
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from schemas.internship import Internship
from schemas.trust_verification import TrustStatus, TrustVerification
from schemas.application_schema import ApplicationData
from sources.base import (
    BaseInternshipSource,
    SourceMetadata,
    SourceError,
    SourceFetchError,
    SourceParseError,
)
from sources.mock_source import MockInternshipSource
from sources.aggregator import InternshipSourceAggregator
from db.repository import ApplicationRepository, get_application_repository, reset_global_repository


# =====================================================================
# Fixture: Isolated Temporary Database for Migration & Persistence
# =====================================================================

@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    """Provides a fresh isolated SQLite DB for each test."""
    db_file = str(tmp_path / "test_sources.db")
    monkeypatch.setenv("INTERNSHIP_AI_DB_PATH", db_file)
    reset_global_repository()
    repo = ApplicationRepository(db_path=db_file)
    yield repo, db_file
    reset_global_repository()


# =====================================================================
# 1. Source Adapter Interface & Contract
# =====================================================================

def test_source_adapter_interface_contract():
    """Verify BaseInternshipSource is an abstract base class requiring key methods."""
    class IncompleteSource(BaseInternshipSource):
        pass

    # Must fail to instantiate without implementing abstract properties & methods
    with pytest.raises(TypeError):
        IncompleteSource()


def test_source_metadata_model():
    """Verify SourceMetadata configuration and defaults."""
    meta = SourceMetadata(
        source_name="test_portal",
        display_name="Test Portal",
        base_url="https://test.example.com",
        supports_pagination=True,
    )
    assert meta.source_name == "test_portal"
    assert meta.display_name == "Test Portal"
    assert meta.is_active is True
    assert meta.supports_pagination is True
    assert meta.rate_limit_per_minute == 60


# =====================================================================
# 2. Internship Normalization (Different Input Formats)
# =====================================================================

def test_normalization_camel_case_format():
    """Demonstrate normalizing camelCase format (API style) into standardized Internship."""
    source = MockInternshipSource()
    raw_item = {
        "id": "CAMEL-001",
        "jobTitle": "Generative AI Research Intern",
        "employer": "OpenFrontier",
        "techStack": ["Python", "LangChain", "RAG"],
        "stipend": "₹30,000/month",
        "duration": "6 months",
        "location": "Remote",
        "workMode": "work from home",
        "postedDate": "2026-11-07T10:00:00Z",
        "details": "Research transformer architectures and autonomous agents.",
        "applyLink": "https://openfrontier.example.com/apply/001",
        "listingUrl": "https://openfrontier.example.com/jobs/001",
    }

    internship = source.parse_raw_listing(raw_item)
    assert isinstance(internship, Internship)
    assert internship.internship_id == "mock_portal_CAMEL-001"
    assert internship.source_name == "mock_portal"
    assert internship.source_listing_id == "CAMEL-001"
    assert internship.internship_title == "Generative AI Research Intern"
    assert internship.company_name == "OpenFrontier"
    assert internship.required_skills == ["Python", "LangChain", "RAG"]
    assert internship.stipend == "₹30,000/month"
    assert internship.duration == "6 months"
    assert internship.work_mode == "Remote"
    assert internship.original_listing_url == "https://openfrontier.example.com/jobs/001"
    assert internship.application_url == "https://openfrontier.example.com/apply/001"

    # Backward compatibility properties
    assert internship.company == "OpenFrontier"
    assert internship.role == "Generative AI Research Intern"
    assert internship.requirements == ["Python", "LangChain", "RAG"]


def test_normalization_snake_case_format():
    """Demonstrate normalizing snake_case format (scraper style) into standardized Internship."""
    source = MockInternshipSource()
    raw_item = {
        "listing_id": "SNAKE-002",
        "title": "Machine Learning Engineer Intern",
        "company": "DataMatrix Labs",
        "requirements": ["Python", "PyTorch", "Git"],
        "compensation": "₹22,000/month",
        "period": "3 months",
        "city": "Hyderabad",
        "mode": "hybrid",
        "posted_at": "2026-11-07T09:00:00Z",
        "description": "Develop automated feature pipelines and model benchmarks.",
        "application_url": "https://datamatrix.example.com/careers/002",
        "url": "https://datamatrix.example.com/listings/002",
    }

    internship = source.parse_raw_listing(raw_item)
    assert isinstance(internship, Internship)
    assert internship.internship_id == "mock_portal_SNAKE-002"
    assert internship.source_name == "mock_portal"
    assert internship.internship_title == "Machine Learning Engineer Intern"
    assert internship.company_name == "DataMatrix Labs"
    assert internship.required_skills == ["Python", "PyTorch", "Git"]
    assert internship.work_mode == "Hybrid"
    assert internship.location == "Hyderabad"


# =====================================================================
# 3. Missing Optional Fields (No Hallucinations)
# =====================================================================

def test_missing_optional_fields_preserves_none():
    """Verify missing optional fields remain None without inventing details."""
    source = MockInternshipSource()
    raw_item = {
        "listing_id": "MIN-003",
        "title": "Python Developer Intern",
        "company": "Minimalist Inc",
        "description": "General Python development.",
        "posted_at": "2026-11-07T08:00:00Z",
    }

    internship = source.parse_raw_listing(raw_item)
    assert isinstance(internship, Internship)
    assert internship.internship_title == "Python Developer Intern"
    assert internship.company_name == "Minimalist Inc"
    assert internship.stipend is None
    assert internship.duration is None
    assert internship.work_mode is None
    assert internship.application_deadline is None
    assert internship.application_url is None
    assert internship.original_listing_url is None
    assert internship.eligibility_criteria is None
    assert internship.required_skills == []


# =====================================================================
# 4. Invalid Listing Handling (Graceful Skipping)
# =====================================================================

def test_invalid_listing_handling():
    """Verify invalid listings are skipped without crashing get_internships()."""
    test_data = [
        {"id": "VALID-01", "title": "AI Intern", "company": "Alpha Corp", "posted_at": "2026-11-07T08:00:00Z"},
        {"id": "INVALID-NO-TITLE", "company": "Beta Corp"},  # Missing title
        {"id": "INVALID-NO-COMPANY", "title": "Data Intern"},  # Missing company
        "non-dict string record",  # Corrupt type
        None,  # Null entry
        {"id": "VALID-02", "title": "ML Intern", "company": "Gamma Corp", "posted_at": "2026-11-07T08:30:00Z"},
    ]

    source = MockInternshipSource(sample_data=test_data)
    results = source.get_internships()

    # Only the 2 valid records should be returned
    assert len(results) == 2
    assert results[0].internship_title == "AI Intern"
    assert results[1].internship_title == "ML Intern"


# =====================================================================
# 5. Duplicate Internship Detection
# =====================================================================

def test_duplicate_internship_detection_within_source():
    """Verify intra-source duplicate detection drops identical IDs and identical company+title+location."""
    test_data = [
        {"id": "DUP-01", "title": "AI Intern", "company": "Delta AI", "location": "Remote", "posted_at": "2026-11-07T08:00:00Z"},
        {"id": "DUP-01", "title": "AI Intern", "company": "Delta AI", "location": "Remote", "posted_at": "2026-11-07T08:00:00Z"},  # Identical ID
        {"id": "DUP-02-DIFF-ID", "title": "AI Intern", "company": "Delta AI", "location": "Remote", "posted_at": "2026-11-07T08:00:00Z"},  # Same job reposted with different ID
        {"id": "UNIQUE-03", "title": "AI Intern", "company": "Epsilon AI", "location": "Remote", "posted_at": "2026-11-07T08:00:00Z"},
    ]

    source = MockInternshipSource(sample_data=test_data)
    results = source.get_internships()

    assert len(results) == 2
    companies = [r.company_name for r in results]
    assert companies == ["Delta AI", "Epsilon AI"]


# =====================================================================
# 6. Multiple Source Adapters & Cross-Source Deduplication
# =====================================================================

class SecondaryMockSource(BaseInternshipSource):
    """A second mock source adapter to test multi-source aggregation."""
    @property
    def source_name(self) -> str:
        return "partner_portal"

    def fetch_raw_listings(self, query=None, page=1, page_size=10, **kwargs):
        return [
            # Job exclusive to partner portal
            {
                "partner_id": "PARTNER-501",
                "role_title": "NLP Engineer Intern",
                "organization": "LinguisticAI",
                "city": "Pune",
                "skills": ["Python", "NLP", "BERT"],
                "posted": "2026-11-07T07:00:00Z",
            },
            # Cross-posted job already present on mock_portal (CognitiveStream GenAI Intern)
            {
                "partner_id": "PARTNER-502",
                "role_title": "GenAI & RAG Solutions Intern",
                "organization": "CognitiveStream",
                "city": "Bangalore",
                "skills": ["Python", "LangGraph"],
                "posted": "2026-11-07T07:30:00Z",
            },
        ]

    def parse_raw_listing(self, raw_item):
        return Internship(
            internship_id=f"partner_{raw_item['partner_id']}",
            source_name=self.source_name,
            source_listing_id=raw_item["partner_id"],
            internship_title=raw_item["role_title"],
            company_name=raw_item["organization"],
            description="Partner listing description",
            required_skills=raw_item.get("skills", []),
            location=raw_item.get("city", "Remote"),
            posted_at=raw_item["posted"],
        )


def test_multiple_source_adapters_aggregation_and_deduplication():
    """Verify aggregator registers multiple sources and deduplicates cross-posted listings."""
    source_a = MockInternshipSource()
    source_b = SecondaryMockSource()

    aggregator = InternshipSourceAggregator([source_a, source_b])

    assert "mock_portal" in aggregator.list_sources()
    assert "partner_portal" in aggregator.list_sources()

    all_listings = aggregator.fetch_all_internships()

    # Check that listings from both sources are present
    sources_found = {listing.source_name for listing in all_listings}
    assert "mock_portal" in sources_found
    assert "partner_portal" in sources_found

    # Check cross-source deduplication: 'CognitiveStream' :: 'GenAI & RAG Solutions Intern' :: 'Bangalore'
    cognitive_stream_listings = [
        item for item in all_listings
        if item.company_name.lower() == "cognitivestream"
    ]
    # Should only appear once, despite existing on both sources!
    assert len(cognitive_stream_listings) == 1


# =====================================================================
# 7. Source Error Resilience
# =====================================================================

class BrokenSource(BaseInternshipSource):
    """Simulates a failing source that raises an error."""
    @property
    def source_name(self) -> str:
        return "broken_portal"

    def fetch_raw_listings(self, query=None, page=1, page_size=10, **kwargs):
        raise SourceFetchError("Simulated HTTP 500 Server Error", source_name=self.source_name)

    def parse_raw_listing(self, raw_item):
        return None


def test_source_error_resilience():
    """Verify a crashing source does not halt the entire aggregation pipeline."""
    healthy_source = MockInternshipSource()
    broken_source = BrokenSource()

    aggregator = InternshipSourceAggregator([healthy_source, broken_source])
    results = aggregator.fetch_all_internships()

    # Healthy source should still yield results despite broken source throwing
    assert len(results) > 0


# =====================================================================
# 8. Source Metadata & Trust Verification Preservation
# =====================================================================

def test_source_metadata_and_trust_verification_defaults():
    """Verify trust verification fields, statuses, and independence from matching."""
    source = MockInternshipSource()
    listings = source.get_internships()
    assert len(listings) > 0

    for item in listings:
        assert item.source_name == "mock_portal"
        assert item.source_listing_id is not None
        assert item.fetched_at is not None

        # Trust verification fields
        trust = item.get_trust_verification()
        assert isinstance(trust, TrustVerification)
        assert trust.verification_status == TrustStatus.UNVERIFIED.value
        assert trust.company_verification_status == TrustStatus.UNVERIFIED.value
        assert trust.listing_verification_status == TrustStatus.UNVERIFIED.value
        assert trust.verification_reason is None


# =====================================================================
# 9. SQLite Migration Compatibility & Data Preservation
# =====================================================================

def test_sqlite_safe_migration_preserves_existing_records(tmp_path):
    """
    Test safe schema migration:
    1. Create an 'old' SQLite database table with only legacy columns (pre-migration).
    2. Insert an application record into the legacy table.
    3. Initialize ApplicationRepository, which executes _migrate_schema().
    4. Verify existing record survived completely intact.
    5. Verify new columns (source_name, original_listing_url, verification_status) exist and function.
    """
    db_file = str(tmp_path / "legacy_migration.db")

    # Step 1: Create table with ONLY legacy columns
    conn = sqlite3.connect(db_file)
    conn.execute(
        """
        CREATE TABLE applications (
            application_id TEXT PRIMARY KEY,
            candidate_email TEXT NOT NULL,
            internship_id TEXT NOT NULL,
            candidate_name TEXT NOT NULL,
            internship_title TEXT NOT NULL,
            application_status TEXT NOT NULL,
            cover_letter TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            submitted_at TEXT,
            phone TEXT,
            linkedin TEXT,
            github TEXT,
            resume_text TEXT,
            answers_json TEXT,
            UNIQUE(candidate_email, internship_id)
        );
        """
    )
    # Insert legacy application record
    conn.execute(
        """
        INSERT INTO applications (
            application_id, candidate_email, internship_id, candidate_name,
            internship_title, application_status, cover_letter, created_at, updated_at
        ) VALUES (
            'APP-LEGACY-001', 'legacy@example.com', 'INT-OLD-01', 'Legacy Candidate',
            'AI Intern', 'AWAITING APPROVAL', 'Old cover letter', '2026-11-01T00:00:00Z', '2026-11-01T00:00:00Z'
        );
        """
    )
    conn.commit()
    conn.close()

    # Step 2: Initialize ApplicationRepository which runs safe migration
    repo = ApplicationRepository(db_path=db_file)

    # Step 3: Verify legacy record survived intact
    legacy_app = repo.get_application_by_id("APP-LEGACY-001")
    assert legacy_app is not None
    assert legacy_app.application_id == "APP-LEGACY-001"
    assert legacy_app.email == "legacy@example.com"
    assert legacy_app.cover_letter == "Old cover letter"
    assert legacy_app.source_name == "internal"
    assert legacy_app.verification_status == "UNVERIFIED"

    # Step 4: Verify new columns exist in table info
    raw_record = repo.get_application_record_by_id("APP-LEGACY-001")
    assert "source_name" in raw_record
    assert "original_listing_url" in raw_record
    assert "verification_status" in raw_record

    # Step 5: Insert a new application with explicit source metadata
    new_app = ApplicationData(
        application_id="APP-NEW-002",
        internship_id="MOCK-101",
        status="AWAITING APPROVAL",
        name="Modern Candidate",
        email="modern@example.com",
        resume="Modern resume text",
        cover_letter="Modern cover letter",
        answers={"q1": "a1"},
        source_name="mock_portal",
        original_listing_url="https://mockinternships.example.com/listings/MOCK-101",
        verification_status="UNVERIFIED",
    )
    repo.create_application(new_app, internship_title="AI/ML Intern at NeuralForge AI")

    saved_new = repo.get_application_by_id("APP-NEW-002")
    assert saved_new is not None
    assert saved_new.source_name == "mock_portal"
    assert saved_new.original_listing_url == "https://mockinternships.example.com/listings/MOCK-101"
    assert saved_new.verification_status == "UNVERIFIED"


# =====================================================================
# 10. Application Workflow & Metadata Propagation Regression
# =====================================================================

def test_application_writer_preserves_source_metadata(temp_db):
    """Verify application_writer_node propagates source_name and original_listing_url into SQLite."""
    repo, _ = temp_db

    internship = Internship(
        internship_id="TEST-SRC-001",
        source_name="partner_board",
        source_listing_id="PART-001",
        internship_title="Robotics Software Intern",
        company_name="RoboDynamics",
        description="Write ROS2 nodes for autonomous navigation.",
        required_skills=["Python", "C++", "ROS2"],
        posted_at="2026-11-07T12:00:00Z",
        original_listing_url="https://robodynamics.example.com/careers/001",
        verification_status="UNVERIFIED",
    )

    app_data = ApplicationData(
        application_id="APP-ROBO-001",
        internship_id=internship.internship_id,
        status="AWAITING APPROVAL",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Robotics resume",
        cover_letter="Tailored cover letter",
        answers={},
    )

    # Persist via repo with metadata
    saved = repo.create_application(
        app_data,
        internship_title=f"{internship.role} at {internship.company}",
        source_name=internship.source_name,
        original_listing_url=internship.original_listing_url,
        verification_status=internship.verification_status,
    )

    assert saved.source_name == "partner_board"
    assert saved.original_listing_url == "https://robodynamics.example.com/careers/001"

    # Verify directly from database
    persisted = repo.get_application_by_id("APP-ROBO-001")
    assert persisted is not None
    assert persisted.source_name == "partner_board"
    assert persisted.original_listing_url == "https://robodynamics.example.com/careers/001"
    assert persisted.verification_status == "UNVERIFIED"

