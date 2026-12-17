import os
from datetime import datetime, timedelta
from typing import List, Optional

from app.data.internships import internships


def search_internships(
    live: Optional[bool] = None,
    board_tokens: Optional[List[str]] = None,
    lever_slugs: Optional[List[str]] = None,
    ashby_boards: Optional[List[str]] = None,
    page_size_per_source: int = 20,
):
    """
    Discovers recent internships.
    When live=True (or INTERNSHIP_AI_LIVE_MODE=true), fetches real postings from
    configured public ATS sources (Greenhouse, Lever, Ashby) without mock data.
    Otherwise uses the local benchmark listings for deterministic offline runs.
    """
    use_live = (
        live
        if live is not None
        else os.getenv("INTERNSHIP_AI_LIVE_MODE", "").strip().lower() in ("1", "true", "yes")
    )

    if use_live:
        try:
            from sources.aggregator import create_default_aggregator
        except ModuleNotFoundError:
            from app.sources.aggregator import create_default_aggregator

        aggregator = create_default_aggregator(
            include_mock=False,
            include_greenhouse=True,
            include_lever=True,
            include_ashby=True,
            board_tokens=board_tokens,
            lever_slugs=lever_slugs,
            ashby_boards=ashby_boards,
        )
        return aggregator.fetch_all_internships(page=1, page_size_per_source=page_size_per_source)

    now = datetime.now()
    cutoff_time = now - timedelta(hours=24)

    print("Current time:", now)
    print("Cutoff time:", cutoff_time)

    for internship in internships:
        posted_time = datetime.fromisoformat(internship.posted_at)

        print(
            internship.company,
            "| Posted:",
            posted_time,
            "| Recent:",
            posted_time >= cutoff_time,
        )

    recent_internships = []

    for internship in internships:
        posted_time = datetime.fromisoformat(internship.posted_at)

        if posted_time >= cutoff_time:
            recent_internships.append(internship)

    return recent_internships
