# core/__init__.py — COMPLETE REPLACEMENT
# ─────────────────────────────────────────────────────────────────────────────
# Only import modules that have NO dependency on apis/
# batch_processor imports apis/ → must be imported directly, not via core
# ─────────────────────────────────────────────────────────────────────────────

from core.cache_manager   import (
    init_db, cache_get, cache_set,
    cache_clear, cache_stats, log_processing,
)
from core.config          import (
    APP_NAME, APP_VERSION, APP_DEBUG,
    CROSSREF_BASE, OPENALEX_BASE,
    API_TIMEOUT, API_MAX_RETRIES,
    BASE_DIR, CACHE_DIR, PROCESSED_DIR,
)
from core.session_manager import (
    init_session_state, log_event,
    reset_processing_state, set_api_status,
    clear_data, get_session_summary,
)
from core.data_ingestion  import (
    validate_columns,
    get_column_report,
    render_validation_ui,
    ValidationResult,
    REQUIRED_COLUMNS,
    OPTIONAL_COLUMNS,
    COLUMN_ALIASES,
    filter_article_type,
    clean_dataframe,
    get_cleaning_summary,
    render_filter_ui,
    FilterResult,
    CONFERENCE_ARTICLE_TYPES,
    NAN_REPLACEMENTS,
)
from core.doi_manager import (
    clean_doi,
    validate_doi_format,
    detect_doi_type,
    validate_doi_pair,
    apply_doi_cleaning_to_df,
    get_doi_summary,
    DOIResult,
    RETRACTION_NOTE_KEYWORDS,
    DOI_PREFIXES_TO_STRIP,
    NULL_STRINGS,
)

# ── NOTE: batch_processor is NOT imported here ────────────────────────────────
# Import it directly where needed:
#   from core.batch_processor import process_batch, BatchResult
# This avoids circular: core → apis → core

__all__ = [
    # cache
    "init_db", "cache_get", "cache_set",
    "cache_clear", "cache_stats", "log_processing",
    # config
    "APP_NAME", "APP_VERSION", "APP_DEBUG",
    "CROSSREF_BASE", "OPENALEX_BASE",
    "API_TIMEOUT", "API_MAX_RETRIES",
    "BASE_DIR", "CACHE_DIR", "PROCESSED_DIR",
    # session
    "init_session_state", "log_event",
    "reset_processing_state", "set_api_status",
    "clear_data", "get_session_summary",
    # data ingestion
    "validate_columns", "get_column_report",
    "render_validation_ui", "ValidationResult",
    "REQUIRED_COLUMNS", "OPTIONAL_COLUMNS", "COLUMN_ALIASES",
    "filter_article_type", "clean_dataframe",
    "get_cleaning_summary", "render_filter_ui",
    "FilterResult", "CONFERENCE_ARTICLE_TYPES", "NAN_REPLACEMENTS",
    # doi manager
    "clean_doi", "validate_doi_format", "detect_doi_type",
    "validate_doi_pair", "apply_doi_cleaning_to_df",
    "get_doi_summary", "DOIResult",
    "RETRACTION_NOTE_KEYWORDS", "DOI_PREFIXES_TO_STRIP", "NULL_STRINGS",
]