import logging
from typing import Dict, List, Optional, Set
try:
    from schemas.internship import Internship
    from sources.base import BaseInternshipSource, SourceError
except ModuleNotFoundError:
    from app.schemas.internship import Internship
    from app.sources.base import BaseInternshipSource, SourceError

logger = logging.getLogger(__name__)


class InternshipSourceAggregator:
    """
    Orchestrates multiple independent internship sources.
    Features:
    - Dynamic source registration & configuration.
    - Cross-source deduplication.
    - Fault tolerance: failure in one source does not halt other sources.
    - Uniform standardized output.
    """

    def __init__(self, sources: Optional[List[BaseInternshipSource]] = None):
        self._sources: Dict[str, BaseInternshipSource] = {}
        if sources:
            for source in sources:
                self.register_source(source)

    def register_source(self, source: BaseInternshipSource) -> None:
        """Registers a new internship source adapter."""
        if not isinstance(source, BaseInternshipSource):
            raise TypeError("Source must inherit from BaseInternshipSource")
        self._sources[source.source_name] = source
        logger.info(f"Registered internship source: {source.source_name}")

    def unregister_source(self, source_name: str) -> bool:
        """Removes a registered source adapter by name."""
        if source_name in self._sources:
            del self._sources[source_name]
            logger.info(f"Unregistered internship source: {source_name}")
            return True
        return False

    def get_source(self, source_name: str) -> Optional[BaseInternshipSource]:
        """Retrieves a registered source adapter."""
        return self._sources.get(source_name)

    def list_sources(self) -> List[str]:
        """Lists names of all registered sources."""
        return list(self._sources.keys())

    @staticmethod
    def _composite_key(internship: Internship) -> str:
        """Calculates a normalized composite key to detect cross-source duplicates."""
        norm_company = internship.company_name.strip().lower()
        norm_title = internship.internship_title.strip().lower()
        norm_loc = (internship.location or "remote").strip().lower()
        return f"{norm_company}::{norm_title}::{norm_loc}"

    def fetch_all_internships(
        self,
        query: Optional[str] = None,
        page: int = 1,
        page_size_per_source: int = 10,
        **kwargs,
    ) -> List[Internship]:
        """
        Discovers internships across all enabled sources, deduplicates
        results, and returns a unified list of standardized Internship models.
        """
        aggregated: List[Internship] = []
        seen_composite_keys: Set[str] = set()
        seen_ids: Set[str] = set()

        for source_name, source in self._sources.items():
            if hasattr(source, "metadata") and not source.metadata.is_active:
                logger.debug(f"Skipping inactive source: {source_name}")
                continue

            try:
                listings = source.get_internships(
                    query=query, page=page, page_size=page_size_per_source, **kwargs
                )
                for item in listings:
                    # 1. Deduplicate by unique ID
                    if item.internship_id in seen_ids:
                        continue

                    # 2. Deduplicate cross-source by company + title + location
                    comp_key = self._composite_key(item)
                    if comp_key in seen_composite_keys:
                        continue

                    seen_ids.add(item.internship_id)
                    seen_composite_keys.add(comp_key)
                    aggregated.append(item)

            except SourceError as se:
                logger.warning(
                    f"Source '{source_name}' encountered an error: {str(se)}. Continuing with remaining sources."
                )
            except Exception as exc:
                logger.error(
                    f"Unexpected error in source '{source_name}': {str(exc)}. Continuing with remaining sources."
                )

        return aggregated


def create_default_aggregator(
    include_mock: bool = True,
    include_greenhouse: bool = True,
    include_lever: bool = True,
    include_ashby: bool = True,
    board_tokens: Optional[List[str]] = None,
    lever_slugs: Optional[List[str]] = None,
    ashby_boards: Optional[List[str]] = None,
) -> InternshipSourceAggregator:
    """
    Factory creating a configured aggregator with standard sources registered.
    """
    sources: List[BaseInternshipSource] = []
    if include_mock:
        try:
            from sources.mock_source import MockInternshipSource
        except ModuleNotFoundError:
            from app.sources.mock_source import MockInternshipSource
        sources.append(MockInternshipSource())

    if include_greenhouse:
        try:
            from sources.greenhouse_source import GreenhouseSource
        except ModuleNotFoundError:
            from app.sources.greenhouse_source import GreenhouseSource
        sources.append(GreenhouseSource(board_tokens=board_tokens))

    if include_lever:
        try:
            from sources.lever_source import LeverSource
        except ModuleNotFoundError:
            from app.sources.lever_source import LeverSource
        sources.append(LeverSource(company_slugs=lever_slugs))

    if include_ashby:
        try:
            from sources.ashby_source import AshbySource
        except ModuleNotFoundError:
            from app.sources.ashby_source import AshbySource
        sources.append(AshbySource(board_names=ashby_boards))

    return InternshipSourceAggregator(sources)


