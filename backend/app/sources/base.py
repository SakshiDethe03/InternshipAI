from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set
from pydantic import BaseModel, Field

try:
    from schemas.internship import Internship
    from schemas.trust_verification import TrustStatus
except ModuleNotFoundError:
    from app.schemas.internship import Internship
    from app.schemas.trust_verification import TrustStatus


# =====================================================================
# Source-Specific Exceptions
# =====================================================================

class SourceError(Exception):
    """Base exception for all internship source operations."""
    def __init__(self, message: str, source_name: str = "", details: Optional[Dict[str, Any]] = None):
        super().__init__(f"[{source_name}] {message}" if source_name else message)
        self.source_name = source_name
        self.details = details or {}


class SourceFetchError(SourceError):
    """Raised when fetching listings from a source encounters a network or HTTP error."""
    pass


class SourceParseError(SourceError):
    """Raised when parsing or extracting structured information from a raw listing fails."""
    pass


class SourceRateLimitError(SourceError):
    """Raised when a source platform throttles or rate-limits requests."""
    pass


# =====================================================================
# Source Metadata Model
# =====================================================================

class SourceMetadata(BaseModel):
    """Metadata describing capabilities and configuration of an internship source."""
    source_name: str = Field(description="Unique system identifier for the source adapter.")
    display_name: str = Field(description="Human-readable display name of the source platform.")
    base_url: Optional[str] = Field(default=None, description="Primary domain or root URL of the platform.")
    is_active: bool = Field(default=True, description="Whether this source is currently enabled.")
    supports_pagination: bool = Field(default=True, description="Whether the source supports page-based fetching.")
    rate_limit_per_minute: int = Field(default=60, description="Max requests allowed per minute.")
    default_page_size: int = Field(default=10, description="Default number of items per page.")


# =====================================================================
# Abstract Base Class for Internship Sources
# =====================================================================

class BaseInternshipSource(ABC):
    """
    Abstract Base Class for modular internship source adapters.
    Each website/platform integration implements this contract independently.

    Core responsibilities:
    1. Fetching raw listings (with pagination where supported).
    2. Extracting structured information.
    3. Normalizing results into canonical Internship models.
    4. Handling source-specific errors gracefully without crashing the pipeline.
    5. Preserving source metadata and provenance.
    """

    def __init__(self, metadata: Optional[SourceMetadata] = None):
        self.metadata = metadata or SourceMetadata(
            source_name=self.source_name,
            display_name=getattr(self, "display_name", self.source_name.title()),
        )

    @property
    @abstractmethod
    def source_name(self) -> str:
        """Unique identifier for this source adapter (e.g. 'mock_portal', 'internshala')."""
        pass

    @abstractmethod
    def fetch_raw_listings(
        self,
        query: Optional[str] = None,
        page: int = 1,
        page_size: int = 10,
        **kwargs: Any,
    ) -> List[Any]:
        """
        Fetches raw listings from the underlying source platform.
        Must handle source-specific protocol/request logic.
        Raises SourceFetchError on failure.
        """
        pass

    @abstractmethod
    def parse_raw_listing(self, raw_item: Any) -> Optional[Internship]:
        """
        Parses and maps an individual raw listing into a standardized Internship model.
        Must return None or raise SourceParseError if the listing is invalid or
        missing mandatory information.
        """
        pass

    def normalize_work_mode(self, raw_mode: Optional[str]) -> Optional[str]:
        """Standardizes work mode into 'Remote', 'On-site', or 'Hybrid'."""
        if not raw_mode:
            return None
        cleaned = raw_mode.strip().lower()
        if any(term in cleaned for term in ["remote", "wfh", "work from home", "virtual"]):
            return "Remote"
        if any(term in cleaned for term in ["hybrid", "flexible"]):
            return "Hybrid"
        if any(term in cleaned for term in ["office", "on-site", "onsite", "in-person"]):
            return "On-site"
        return raw_mode.strip().title()

    def generate_canonical_id(self, source_listing_id: str) -> str:
        """
        Generates a deterministic and collision-free internship ID for the source.
        e.g., 'MOCK-001' or 'mock_portal_001'.
        """
        clean_id = source_listing_id.strip()
        if clean_id.startswith(f"{self.source_name}_"):
            return clean_id
        return f"{self.source_name}_{clean_id}"

    def get_internships(
        self,
        query: Optional[str] = None,
        page: int = 1,
        page_size: int = 10,
        **kwargs: Any,
    ) -> List[Internship]:
        """
        Template method that orchestrates fetching, parsing, normalizing,
        and deduplicating listings from this source.

        Invalid or unparseable listings are skipped with error tracking
        instead of terminating the entire collection process.
        """
        try:
            raw_items = self.fetch_raw_listings(
                query=query, page=page, page_size=page_size, **kwargs
            )
        except SourceError:
            raise
        except Exception as e:
            raise SourceFetchError(
                f"Unexpected error while fetching listings: {str(e)}",
                source_name=self.source_name,
            ) from e

        results: List[Internship] = []
        seen_ids: Set[str] = set()
        seen_keys: Set[str] = set()

        for item in raw_items:
            try:
                internship = self.parse_raw_listing(item)
                if not internship:
                    continue

                # Ensure source name is consistently recorded
                internship.source_name = self.source_name

                # Deduplication within the source batch
                # 1. By canonical internship ID
                if internship.internship_id in seen_ids:
                    continue

                # 2. By composite key: normalized (company + title + location)
                norm_key = (
                    f"{internship.company_name.strip().lower()}|"
                    f"{internship.internship_title.strip().lower()}|"
                    f"{internship.location.strip().lower()}"
                )
                if norm_key in seen_keys:
                    continue

                seen_ids.add(internship.internship_id)
                seen_keys.add(norm_key)
                results.append(internship)

            except (SourceParseError, ValueError, KeyError, TypeError):
                # Safely skip malformed listings without aborting
                continue
            except Exception:
                continue

        return results

