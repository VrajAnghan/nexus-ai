"""Universal Search service package."""

from app.services.universal_search.service import (
    clear_search_history,
    get_search_history,
    universal_search,
)

__all__ = [
    "clear_search_history",
    "get_search_history",
    "universal_search",
]
