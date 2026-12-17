import json
import pytest
from unittest.mock import MagicMock, patch
import httpx

from schemas.internship import Internship
from schemas.trust_verification import TrustStatus
from sources.base import SourceRateLimitError, SourceParseError, SourceFetchError
from sources.mock_source import MockInternshipSource
from sources.greenhouse_source import (
    GreenhouseSource,
    clean_html_content,
    is_target_internship,
)
from sources.aggregator import InternshipSourceAggregator, create_default_aggregator


# =====================================================================
# Sample Mock Greenhouse Responses
# =====================================================================

MOCK_GREENHOUSE_JOBS_RESPONSE = {
    "jobs": [
        {
            "id": 881001,
            "title": "Machine Learning Engineer Intern - Summer 2027",
            "updated_at": "2026-11-06T15:20:00Z",
            "requisition_id": "REQ-ML-01",
            "absolute_url": "https://boards.greenhouse.io/cloudflare/jobs/881001",
            "location": {"name": "San Francisco, CA; Remote"},
            "content": (
                "&lt;h2&gt;About Cloudflare&lt;/h2&gt;"
                "&lt;p&gt;We help build a better Internet.&lt;/p&gt;"
                "&lt;h3&gt;The Role&lt;/h3&gt;"
                "&lt;p&gt;As an ML Intern, you will train deep learning and transformer models using Python and PyTorch.&lt;/p&gt;"
                "&lt;ul&gt;&lt;li&gt;Hands-on Python and PyTorch experience&lt;/li&gt;&lt;li&gt;Knowledge of LLMs and RAG&lt;/li&gt;&lt;/ul&gt;"
            ),
            "departments": [{"id": 1, "name": "AI & Research"}],
            "offices": [{"id": 10, "name": "San Francisco"}],
        },
        {
            "id": 881002,
            "title": "Software Engineering Intern - Agentic AI",
            "updated_at": "2026-11-06T12:00:00Z",
            "requisition_id": "REQ-SWE-02",
            "absolute_url": "https://boards.greenhouse.io/cloudflare/jobs/881002",
            "location": {"name": "Remote"},
            "content": (
                "<p>Join our autonomous systems team.</p>"
                "<p>Requirements: Python, LangGraph, Git, Docker, and SQL.</p>"
            ),
            "departments": [{"id": 2, "name": "Platform Engineering"}],
            "offices": [{"id": 20, "name": "Remote"}],
        },
        {
            "id": 881003,
            "title": "Senior AI Infrastructure Architect",
            "updated_at": "2026-11-05T10:00:00Z",
            "requisition_id": "REQ-SNR-03",
            "absolute_url": "https://boards.greenhouse.io/cloudflare/jobs/881003",
            "location": {"name": "Austin, TX"},
            "content": "<p>10+ years experience required. Senior leadership role.</p>",
            "departments": [{"id": 3, "name": "Infrastructure"}],
            "offices": [],
        },
        {
            "id": 881004,
            "title": "Retail Operations Coordinator",
            "updated_at": "2026-11-05T09:00:00Z",
            "requisition_id": "REQ-OPS-04",
            "absolute_url": "https://boards.greenhouse.io/cloudflare/jobs/881004",
            "location": {"name": "London, UK"},
            "content": "<p>Oversee store operations and customer logistics.</p>",
            "departments": [],
            "offices": [],
        },
    ]
}


# =====================================================================
# 1. HTML Sanitization Tests
# =====================================================================

def test_clean_html_content():
    """Verify HTML entities and markup tags are converted to clean plain text."""
    raw = (
        "&lt;h1&gt;Job Overview&lt;/h1&gt;"
        "&lt;p&gt;We are looking for an &amp;amp; exceptional intern!&lt;/p&gt;"
        "&lt;br&gt;&lt;p&gt;Key Skills:&amp;nbsp;Python &amp;amp; PyTorch&lt;/p&gt;"
    )
    cleaned = clean_html_content(raw)
    assert "Job Overview" in cleaned
    assert "exceptional intern!" in cleaned
    assert "&lt;" not in cleaned
    assert "&amp;" not in cleaned
    assert "&nbsp;" not in cleaned
    assert "<h1" not in cleaned


def test_clean_html_content_empty_or_none():
    """Verify empty or None HTML safely returns an empty string."""
    assert clean_html_content("") == ""
    assert clean_html_content(None) == ""
    assert clean_html_content("   ") == ""


# =====================================================================
# 2. Internship Filtering Logic Tests
# =====================================================================

def test_is_target_internship_positive():
    """Verify valid AI/SWE internships are identified correctly."""
    assert is_target_internship("Software Engineering Intern", "Work with Python and cloud.") is True
    assert is_target_internship("Machine Learning Co-op", "Train ML models.") is True
    assert is_target_internship("Generative AI Research Intern - Summer 2027", "LLM development.") is True
    assert is_target_internship("Python Developer Student Trainee", "Build backend APIs.") is True


def test_is_target_internship_excludes_non_internships():
    """Verify senior/full-time roles without intern indicators are rejected."""
    # Senior role with AI in title is NOT an internship
    assert is_target_internship("Senior AI Infrastructure Architect", "10+ years exp.") is False
    assert is_target_internship("Full-Stack Software Engineer", "Build web apps.") is False


def test_is_target_internship_word_boundaries():
    """Verify word boundaries prevent substring false positives."""
    # 'Chairman' contains 'ai' as substring, but is not AI or an internship!
    assert is_target_internship("Board Chairman", "Executive role.") is False
    # 'Retail Associate' contains 'ai' in retail, but is not a target role
    assert is_target_internship("Retail Associate", "Customer service.") is False


def test_is_target_internship_configurable_patterns():
    """Verify filtering can be customized with specific patterns or disabled."""
    # When filter_internships_only=False, non-internships pass
    assert is_target_internship(
        "AI Research Scientist",
        "NLP research",
        filter_internships_only=False,
    ) is True


# =====================================================================
# 3. Successful Listing Retrieval & Canonical Schema Mapping
# =====================================================================

def test_greenhouse_source_successful_mapping():
    """Verify Greenhouse jobs are mapped accurately to the canonical Internship schema."""
    mock_resp = httpx.Response(
        status_code=200,
        json=MOCK_GREENHOUSE_JOBS_RESPONSE,
        request=httpx.Request("GET", "https://boards-api.greenhouse.io/v1/boards/cloudflare/jobs?content=true"),
    )

    with patch.object(httpx.Client, "get", return_value=mock_resp):
        source = GreenhouseSource(board_tokens=["cloudflare"])
        listings = source.get_internships()

        # From our 4 mock jobs:
        # - Job 881001: ML Intern (Valid)
        # - Job 881002: SWE Intern - Agentic AI (Valid)
        # - Job 881003: Senior AI (Filtered out: not intern)
        # - Job 881004: Retail Operations (Filtered out: not tech/intern)
        assert len(listings) == 2

        ml_intern = listings[0]
        assert isinstance(ml_intern, Internship)
        assert ml_intern.internship_id == "greenhouse_cloudflare_881001"
        assert ml_intern.source_name == "greenhouse"
        assert ml_intern.source_listing_id == "881001"
        assert ml_intern.internship_title == "Machine Learning Engineer Intern - Summer 2027"
        assert ml_intern.company_name == "Cloudflare"
        assert "About Cloudflare" in ml_intern.description
        assert "PyTorch" in ml_intern.required_skills
        assert "Python" in ml_intern.required_skills
        assert ml_intern.work_mode == "Remote"
        assert ml_intern.application_url == "https://boards.greenhouse.io/cloudflare/jobs/881001"
        assert ml_intern.original_listing_url == "https://boards.greenhouse.io/cloudflare/jobs/881001"

        # Requirement 4: Initial trust verification must be UNVERIFIED
        assert ml_intern.verification_status == TrustStatus.UNVERIFIED.value
        assert ml_intern.company_verification_status == TrustStatus.UNVERIFIED.value
        assert ml_intern.listing_verification_status == TrustStatus.UNVERIFIED.value

        swe_intern = listings[1]
        assert swe_intern.internship_id == "greenhouse_cloudflare_881002"
        assert "Agentic AI" in swe_intern.internship_title
        assert "LangGraph" in swe_intern.required_skills


# =====================================================================
# 4. Missing Optional Fields Handling
# =====================================================================

def test_greenhouse_missing_optional_fields():
    """Verify listings with null locations, missing content, and missing departments parse safely."""
    minimal_resp = {
        "jobs": [
            {
                "id": 999001,
                "title": "Software Engineering Intern",
                "location": None,  # Missing location object
                "content": None,   # Missing description
                "absolute_url": "https://boards.greenhouse.io/minimal/jobs/999001",
                "updated_at": "2026-11-06T00:00:00Z",
            }
        ]
    }
    mock_resp = httpx.Response(
        status_code=200,
        json=minimal_resp,
        request=httpx.Request("GET", "https://boards-api.greenhouse.io/v1/boards/minimal/jobs?content=true"),
    )

    with patch.object(httpx.Client, "get", return_value=mock_resp):
        source = GreenhouseSource(board_tokens=["minimal"])
        listings = source.get_internships()

        assert len(listings) == 1
        item = listings[0]
        assert item.location == "Remote"  # Safe default
        assert item.description == ""
        assert item.stipend is None
        assert item.duration is None


# =====================================================================
# 5. Pagination & Query Slicing Tests
# =====================================================================

def test_greenhouse_pagination():
    """Verify page and page_size parameters slice listings correctly."""
    many_jobs = {
        "jobs": [
            {
                "id": 1000 + i,
                "title": f"Software Engineer Intern #{i}",
                "updated_at": "2026-11-06T00:00:00Z",
                "absolute_url": f"https://boards.greenhouse.io/page/jobs/{1000+i}",
                "location": {"name": "Remote"},
                "content": "<p>Python programming role.</p>",
            }
            for i in range(12)
        ]
    }
    mock_resp = httpx.Response(
        status_code=200,
        json=many_jobs,
        request=httpx.Request("GET", "https://boards-api.greenhouse.io/v1/boards/page/jobs?content=true"),
    )

    with patch.object(httpx.Client, "get", return_value=mock_resp):
        source = GreenhouseSource(board_tokens=["page"])

        page_1 = source.get_internships(page=1, page_size=5)
        assert len(page_1) == 5
        assert page_1[0].source_listing_id == "1000"

        page_2 = source.get_internships(page=2, page_size=5)
        assert len(page_2) == 5
        assert page_2[0].source_listing_id == "1005"


# =====================================================================
# 6. HTTP Error Handling & Resilience
# =====================================================================

def test_greenhouse_404_board_not_found():
    """Verify non-existent Greenhouse board returns empty list without raising exception."""
    mock_404 = httpx.Response(
        status_code=404,
        json={"error": "Board not found"},
        request=httpx.Request("GET", "https://boards-api.greenhouse.io/v1/boards/nonexistent/jobs?content=true"),
    )

    with patch.object(httpx.Client, "get", return_value=mock_404):
        source = GreenhouseSource(board_tokens=["nonexistent"])
        results = source.get_internships()
        assert results == []


def test_greenhouse_429_rate_limit_backoff():
    """Verify HTTP 429 rate limit triggers backoff and retry."""
    resp_429 = httpx.Response(
        status_code=429,
        headers={"Retry-After": "1"},
        request=httpx.Request("GET", "https://boards-api.greenhouse.io/v1/boards/rate/jobs?content=true"),
    )
    resp_200 = httpx.Response(
        status_code=200,
        json=MOCK_GREENHOUSE_JOBS_RESPONSE,
        request=httpx.Request("GET", "https://boards-api.greenhouse.io/v1/boards/rate/jobs?content=true"),
    )

    with patch.object(httpx.Client, "get", side_effect=[resp_429, resp_200]):
        with patch("time.sleep") as mock_sleep:
            source = GreenhouseSource(board_tokens=["rate"], max_retries=2)
            results = source.get_internships()

            assert len(results) == 2
            mock_sleep.assert_called_with(1)


def test_greenhouse_500_server_error_retry():
    """Verify 5xx server errors trigger exponential backoff retries."""
    resp_500 = httpx.Response(
        status_code=500,
        request=httpx.Request("GET", "https://boards-api.greenhouse.io/v1/boards/err/jobs?content=true"),
    )
    resp_200 = httpx.Response(
        status_code=200,
        json=MOCK_GREENHOUSE_JOBS_RESPONSE,
        request=httpx.Request("GET", "https://boards-api.greenhouse.io/v1/boards/err/jobs?content=true"),
    )

    with patch.object(httpx.Client, "get", side_effect=[resp_500, resp_200]):
        with patch("time.sleep"):
            source = GreenhouseSource(board_tokens=["err"], max_retries=2)
            results = source.get_internships()
            assert len(results) == 2


def test_greenhouse_malformed_json_handling():
    """Verify invalid JSON response raises SourceParseError or skips safely."""
    mock_bad_json = httpx.Response(
        status_code=200,
        text="<!DOCTYPE html><html>Not JSON</html>",
        request=httpx.Request("GET", "https://boards-api.greenhouse.io/v1/boards/bad/jobs?content=true"),
    )

    with patch.object(httpx.Client, "get", return_value=mock_bad_json):
        source = GreenhouseSource(board_tokens=["bad"], fail_silently=False)
        with pytest.raises(SourceParseError):
            source.get_internships()


# =====================================================================
# 7. Multiple Board Tokens & Fault Isolation
# =====================================================================

def test_multiple_board_tokens_with_one_failing():
    """Verify one failing board token does not prevent other boards from contributing."""
    resp_github = httpx.Response(
        status_code=200,
        json={
            "jobs": [
                {
                    "id": 771001,
                    "title": "Machine Learning Intern",
                    "updated_at": "2026-11-06T00:00:00Z",
                    "absolute_url": "https://boards.greenhouse.io/github/jobs/771001",
                    "location": {"name": "Remote"},
                    "content": "<p>Python and PyTorch machine learning role.</p>",
                }
            ]
        },
        request=httpx.Request("GET", "https://boards-api.greenhouse.io/v1/boards/github/jobs?content=true"),
    )
    resp_404 = httpx.Response(
        status_code=404,
        request=httpx.Request("GET", "https://boards-api.greenhouse.io/v1/boards/brokenboard/jobs?content=true"),
    )

    def route_request(url, *args, **kwargs):
        if "github" in str(url):
            return resp_github
        return resp_404

    with patch.object(httpx.Client, "get", side_effect=route_request):
        source = GreenhouseSource(board_tokens=["brokenboard", "github"])
        listings = source.get_internships()

        assert len(listings) == 1
        assert listings[0].internship_id == "greenhouse_github_771001"
        assert listings[0].company_name == "Github"


# =====================================================================
# 8. Aggregator Integration & Deduplication
# =====================================================================

def test_aggregator_with_greenhouse_and_mock_sources():
    """Verify InternshipSourceAggregator works with both GreenhouseSource and MockInternshipSource."""
    mock_resp = httpx.Response(
        status_code=200,
        json=MOCK_GREENHOUSE_JOBS_RESPONSE,
        request=httpx.Request("GET", "https://boards-api.greenhouse.io/v1/boards/cloudflare/jobs?content=true"),
    )

    with patch.object(httpx.Client, "get", return_value=mock_resp):
        mock_src = MockInternshipSource()
        gh_src = GreenhouseSource(board_tokens=["cloudflare"])

        aggregator = InternshipSourceAggregator([mock_src, gh_src])
        assert "mock_portal" in aggregator.list_sources()
        assert "greenhouse" in aggregator.list_sources()

        all_listings = aggregator.fetch_all_internships()

        sources_found = {listing.source_name for listing in all_listings}
        assert "mock_portal" in sources_found
        assert "greenhouse" in sources_found
        assert len(all_listings) >= 3


def test_create_default_aggregator_factory():
    """Verify factory helper creates aggregator with configured sources."""
    aggregator = create_default_aggregator(
        include_mock=True,
        include_greenhouse=True,
        board_tokens=["cloudflare"],
    )
    sources = aggregator.list_sources()
    assert "mock_portal" in sources
    assert "greenhouse" in sources

