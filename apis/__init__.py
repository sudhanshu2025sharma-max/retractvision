# apis/__init__.py — COMPLETE REPLACEMENT
# Import only leaf modules to avoid circular chains

from apis.base_api import (
    BaseAPI, APIError, RateLimitError,
    DOINotFoundError, RETRYABLE_CODES,
)
from apis.crossref_api  import CrossrefAPI
from apis.openalex_api  import OpenAlexAPI

# ── NOTE: these are NOT imported at package level ─────────────────────────────
# Import them directly where needed to avoid circular imports:
#
#   from apis.query_orchestrator import query_paper, query_batch
#   from apis.api_monitor        import check_api_status, get_all_statuses
#
# query_orchestrator imports CrossrefAPI + OpenAlexAPI (fine at module level)
# api_monitor       imports from core + apis internally (fine at function level)

__all__ = [
    "BaseAPI", "APIError", "RateLimitError",
    "DOINotFoundError", "RETRYABLE_CODES",
    "CrossrefAPI", "OpenAlexAPI",
]