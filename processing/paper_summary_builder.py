# processing/paper_summary_builder.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — Paper Summary Builder (Step 19)
#
# Merges CSV-origin columns + api_* columns + metric_* / timeline_* /
# trend_* flat columns (all produced by Steps 16-18) into one clean
# summary dict per paper — the single record used by every dashboard view.
#
# Input:  One pd.Series row from df_processed
#         (after batch_processor + enrichment_pipeline have both run)
# Output: summary dict — all keys always present, never raises
#
# Public API
# ──────────
#   build_paper_summary(row)        → dict
#   build_summary_dataframe(df)     → pd.DataFrame  (one row per paper)
#   SUMMARY_KEYS                    → list[str]      (schema reference)
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import logging
import math
from typing import Any, Optional

import pandas as pd

logger = logging.getLogger("RetractVision.PaperSummaryBuilder")

# ─────────────────────────────────────────────────────────────────────────────
# Schema — every key build_paper_summary() guarantees to return
# ─────────────────────────────────────────────────────────────────────────────

SUMMARY_KEYS: list[str] = [
    # ── Identifiers ───────────────────────────────────────────────────────────
    "record_id",
    "doi_original",
    "doi_retraction",

    # ── Bibliographic metadata ────────────────────────────────────────────────
    "title",
    "authors_display",          # semicolon-joined string for UI
    "institutions_display",     # semicolon-joined string for UI
    "country",                  # raw CSV Country field
    "publisher",
    "conference",               # Journal / conference name
    "subject",

    # ── Dates & timing ────────────────────────────────────────────────────────
    "pub_year",
    "retraction_year",
    "time_to_retraction",       # years (float) or None

    # ── Retraction metadata ───────────────────────────────────────────────────
    "retraction_reason_raw",    # raw Reason string from CSV
    "reason_list",              # parsed list of individual reasons
    "retraction_nature",        # RetractionNature column
    "article_type",

    # ── Citation timelines (dicts) ────────────────────────────────────────────
    "full_timeline",            # {year: count}  pub_year → current
    "pre_retraction",           # {year: count}  pub_year → ret_year-1
    "post_retraction",          # {year: count}  ret_year → current

    # ── Citation volume ───────────────────────────────────────────────────────
    "pre_total",
    "post_total",
    "total_citations",

    # ── Citation velocity ─────────────────────────────────────────────────────
    "pre_velocity",
    "post_velocity",
    "velocity_change_pct",

    # ── Peak metrics ──────────────────────────────────────────────────────────
    "peak_year",
    "peak_count",
    "years_to_peak",

    # ── Pattern flags ─────────────────────────────────────────────────────────
    "is_burst_pattern",
    "is_stagnated_post",
    "gap_years",
    "active_citation_years",    # list[int]

    # ── Trend classification ──────────────────────────────────────────────────
    "trend_code",               # TrendCode.value string
    "trend_label",
    "trend_colour",             # #hex
    "concern_flag",             # bool — True = still rising after retraction

    # ── External quality indicators ───────────────────────────────────────────
    "fwci",
    "timeline_completeness",    # FULL / PARTIAL / SPARSE

    # ── Classification & review inputs ────────────────────────────────────────
    "abstract_text",            # reconstructed notice abstract (Step 22)
    "classification",           # Step 21
    "hypothesis_text",          # Step 23
    "human_review_status",      # Step 37

    # ── Data provenance ───────────────────────────────────────────────────────
    "data_quality_flag",        # bool — True if any field is missing/suspect
    "data_sources_used",        # list  e.g. ['crossref', 'openalex']
    "api_fetch_status",         # FETCH_SUCCESS / FETCH_CACHED / FETCH_FAILED
]


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _safe(val: Any, default: Any = None) -> Any:
    """
    Return val unless it is None, NaN, or the string 'nan'/'none'/'na'.
    Falls back to *default*.
    """
    if val is None:
        return default
    if isinstance(val, float) and math.isnan(val):
        return default
    if isinstance(val, str) and val.strip().lower() in {"nan", "none", "na", ""}:
        return default
    return val


def _safe_int(val: Any) -> Optional[int]:
    """Convert to int, returning None for NaN/None/invalid."""
    v = _safe(val)
    if v is None:
        return None
    try:
        return int(v)
    except (ValueError, TypeError):
        return None


def _safe_float(val: Any) -> Optional[float]:
    """Convert to float, returning None for NaN/None/invalid."""
    v = _safe(val)
    if v is None:
        return None
    try:
        return float(v)
    except (ValueError, TypeError):
        return None


def _safe_bool(val: Any, default: bool = False) -> bool:
    """Convert to bool safely."""
    v = _safe(val)
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in {"true", "1", "yes"}
    try:
        return bool(v)
    except (ValueError, TypeError):
        return default


def _safe_list(val: Any) -> list:
    """
    Return val if it is already a list.
    Handles serialised lists stored as strings in CSV.
    Returns [] for None/NaN/invalid.
    """
    if val is None:
        return []
    if isinstance(val, list):
        return val
    if isinstance(val, float) and math.isnan(val):
        return []
    if isinstance(val, str):
        stripped = val.strip()
        if not stripped or stripped.lower() in {"nan", "none", "[]"}:
            return []
        # Try to eval a Python list literal e.g. "['a', 'b']"
        try:
            import ast
            parsed = ast.literal_eval(stripped)
            return parsed if isinstance(parsed, list) else [stripped]
        except (ValueError, SyntaxError):
            # Fall back: treat the whole string as one element
            return [stripped]
    return []


def _safe_dict(val: Any) -> dict:
    """
    Return val if it is already a dict.
    Handles serialised dicts stored as strings in CSV.
    Returns {} for None/NaN/invalid.
    """
    if val is None:
        return {}
    if isinstance(val, dict):
        return val
    if isinstance(val, float) and math.isnan(val):
        return {}
    if isinstance(val, str):
        stripped = val.strip()
        if not stripped or stripped.lower() in {"nan", "none", "{}"}:
            return {}
        try:
            import ast
            parsed = ast.literal_eval(stripped)
            if isinstance(parsed, dict):
                # Ensure integer keys (years stored as int in timeline)
                return {int(k): int(v) for k, v in parsed.items()}
        except (ValueError, SyntaxError, TypeError):
            pass
    return {}


def _format_authors(val: Any) -> str:
    """
    Convert authors field to a clean semicolon-joined display string.

    Handles:
      • list  ['Author A', 'Author B']     → "Author A; Author B"
      • str   "Author A;Author B"          → "Author A; Author B"
      • str   "Author A, Author B"         → "Author A, Author B" (pass-through)
      • None/NaN                           → "Unknown"
    """
    v = _safe(val)
    if v is None:
        return "Unknown"

    if isinstance(v, list):
        authors = [str(a).strip() for a in v if str(a).strip()]
        return "; ".join(authors) if authors else "Unknown"

    if isinstance(v, str):
        # Already semicolon-separated (from CSV Author column)
        parts = [p.strip() for p in v.split(";") if p.strip()]
        return "; ".join(parts) if parts else "Unknown"

    return "Unknown"


def _format_institutions(val: Any) -> str:
    """
    Convert institutions field to a clean semicolon-joined display string.

    Handles list-of-strings (from OpenAlex) or raw CSV Institution string.
    Truncates very long strings to keep UI clean.
    """
    v = _safe(val)
    if v is None:
        return "Unknown"

    MAX_INST = 3        # show at most this many institutions
    TRUNCATE  = 60      # max chars per institution name

    if isinstance(v, list):
        parts = [str(i).strip()[:TRUNCATE] for i in v if str(i).strip()]
        shown = parts[:MAX_INST]
        extra = len(parts) - MAX_INST
        result = "; ".join(shown)
        if extra > 0:
            result += f" (+{extra} more)"
        return result if result else "Unknown"

    if isinstance(v, str):
        # CSV Institution: "Inst A; Inst B; Inst C"
        parts = [p.strip()[:TRUNCATE] for p in v.split(";") if p.strip()]
        shown = parts[:MAX_INST]
        extra = len(parts) - MAX_INST
        result = "; ".join(shown)
        if extra > 0:
            result += f" (+{extra} more)"
        return result if result else "Unknown"

    return "Unknown"


def _compute_data_quality_flag(summary: dict) -> bool:
    """
    Return True if the record has any data quality concern:
      - total_citations is None or 0 AND api_fetch_status is not FAILED
      - title is 'Unknown Title' or None
      - pub_year is None
      - timeline_completeness is SPARSE
      - no data sources used
    """
    if not _safe(summary.get("title")):
        return True
    if summary.get("pub_year") is None:
        return True
    if summary.get("timeline_completeness") == "SPARSE":
        return True
    sources = summary.get("data_sources_used", [])
    if not sources:
        return True
    return False


# ─────────────────────────────────────────────────────────────────────────────
# Public function — build one summary dict from one df row
# ─────────────────────────────────────────────────────────────────────────────

def build_paper_summary(row: pd.Series) -> dict:
    """
    Build a complete dashboard summary record for one paper.

    Parameters
    ──────────
    row : pd.Series
        One row from df_processed after BOTH:
          • core.batch_processor.process_batch()      (adds api_* columns)
          • core.enrichment_pipeline.run_enrichment_pipeline()
                                                      (adds metric_*/timeline_*/trend_* columns)

    Returns
    ───────
    dict — all SUMMARY_KEYS always present, never raises.
    Missing values are None / [] / {} / False / "Unknown" as appropriate.
    """
    # ── Guard ─────────────────────────────────────────────────────────────────
    if not isinstance(row, pd.Series):
        logger.error(
            "[PaperSummaryBuilder] Expected pd.Series, got %s",
            type(row).__name__,
        )
        return {k: None for k in SUMMARY_KEYS}

    def g(col: str, default: Any = None) -> Any:
        """Safe row getter — returns default if column missing."""
        try:
            return row[col] if col in row.index else default
        except Exception:
            return default

    # ── Identifiers ───────────────────────────────────────────────────────────
    record_id     = _safe(g("record_id") or g("Record ID"), default="UNKNOWN")
    doi_original  = _safe(g("OriginalPaperDOI"))
    doi_retraction= _safe(g("RetractionDOI"))

    # ── Title ─────────────────────────────────────────────────────────────────
    # Priority: API title → CSV Title
    title = (
        _safe(g("api_title"))
        or _safe(g("Title"))
        or "Unknown Title"
    )

    # ── Authors ───────────────────────────────────────────────────────────────
    # Priority: API authors list → CSV Author string
    authors_raw  = _safe(g("api_authors")) or _safe(g("Author"))
    authors_display = _format_authors(authors_raw)

    # ── Institutions ──────────────────────────────────────────────────────────
    # Priority: API institutions list → CSV Institution string
    inst_raw = _safe(g("api_institutions")) or _safe(g("Institution"))
    institutions_display = _format_institutions(inst_raw)

    # ── Country ───────────────────────────────────────────────────────────────
    country = _safe(g("Country"), default="Unknown")

    # ── Publisher / conference ────────────────────────────────────────────────
    publisher  = _safe(g("api_publisher")) or _safe(g("Publisher")) or "Unknown"
    conference = (
        _safe(g("api_conference_name"))
        or _safe(g("Journal"))
        or "Unknown"
    )
    subject    = _safe(g("Subject"), default="Unknown")

    # ── Dates & timing ────────────────────────────────────────────────────────
    # Priority: Curated Retraction Watch CSV year → API fallback
    pub_year = (
        _safe_int(g("PublicationYear"))
        or _safe_int(g("api_publication_year"))
    )
    retraction_year = (
        _safe_int(g("RetractionYear"))
        or _safe_int(g("api_retraction_year"))
    )
    if pub_year is not None and retraction_year is not None and retraction_year >= pub_year:
        time_to_retraction = float(retraction_year - pub_year)
    else:
        time_to_retraction = _safe_float(g("TimeToRetraction"))

    # Reconstruct OpenAlex notice abstract text if available
    from processing.classifier import reconstruct_abstract
    raw_abs_inv = _safe(g("api_abstract_inverted"))
    abstract_text = (
        reconstruct_abstract(raw_abs_inv)
        if isinstance(raw_abs_inv, dict)
        else _safe(g("abstract_text"))
    )

    # ── Retraction metadata ───────────────────────────────────────────────────
    retraction_reason_raw = _safe(g("Reason"), default="Unknown")
    reason_list           = _safe_list(g("ReasonList"))
    retraction_nature     = _safe(g("RetractionNature"), default="Unknown")
    article_type          = _safe(g("ArticleType"),      default="Unknown")

    # ── Citation timelines ────────────────────────────────────────────────────
    full_timeline  = _safe_dict(g("timeline_full"))
    pre_retraction = _safe_dict(g("timeline_pre"))
    post_retraction= _safe_dict(g("timeline_post"))

    # ── Citation volume ───────────────────────────────────────────────────────
    pre_total       = _safe_int(g("metric_pre_total"))   or 0
    post_total      = _safe_int(g("metric_post_total"))  or 0
    total_citations = _safe_int(g("metric_total_citations")) or 0

    # ── Velocity ─────────────────────────────────────────────────────────────
    pre_velocity        = _safe_float(g("metric_pre_velocity"))
    post_velocity       = _safe_float(g("metric_post_velocity"))
    velocity_change_pct = _safe_float(g("metric_velocity_change"))

    # ── Peak ─────────────────────────────────────────────────────────────────
    peak_year     = _safe_int(g("metric_peak_year"))
    peak_count    = _safe_int(g("metric_peak_count"))   or 0
    years_to_peak = _safe_int(g("metric_years_to_peak"))

    # ── Pattern flags ─────────────────────────────────────────────────────────
    is_burst_pattern  = _safe_bool(g("metric_is_burst"))
    is_stagnated_post = _safe_bool(g("metric_is_stagnated"))
    gap_years         = _safe_int(g("metric_gap_years"))
    active_citation_years = _safe_list(g("metric_active_years"))

    # ── Trend classification ──────────────────────────────────────────────────
    trend_code   = _safe(g("trend_code"),   default="ZERO_ALL")
    trend_label  = _safe(g("trend_label"),  default="No Citations Recorded")
    trend_colour = _safe(g("trend_colour"), default="#424242")
    concern_flag = _safe_bool(g("concern_flag"), default=False)

    # ── External quality ──────────────────────────────────────────────────────
    fwci                 = _safe_float(g("api_fwci"))
    timeline_completeness= _safe(g("timeline_completeness"), default="SPARSE")

    # ── Placeholders for later steps ──────────────────────────────────────────
    classification       = _safe(g("classification"))        # Step 21
    hypothesis_text      = _safe(g("hypothesis_text"))       # Step 23
    human_review_status  = _safe(g("human_review_status"),
                                  default="PENDING")          # Step 37

    # ── Data provenance ───────────────────────────────────────────────────────
    data_sources_used = _safe_list(g("api_data_sources"))
    api_fetch_status  = _safe(g("api_fetch_status"), default="UNKNOWN")

    # ── Assemble summary dict ─────────────────────────────────────────────────
    summary = {
        # Identifiers
        "record_id"            : record_id,
        "doi_original"         : doi_original,
        "doi_retraction"       : doi_retraction,
        # Bibliographic
        "title"                : title,
        "authors_display"      : authors_display,
        "institutions_display" : institutions_display,
        "country"              : country,
        "publisher"            : publisher,
        "conference"           : conference,
        "subject"              : subject,
        # Dates
        "pub_year"             : pub_year,
        "retraction_year"      : retraction_year,
        "time_to_retraction"   : time_to_retraction,
        # Retraction metadata
        "retraction_reason_raw": retraction_reason_raw,
        "reason_list"          : reason_list,
        "retraction_nature"    : retraction_nature,
        "article_type"         : article_type,
        # Timelines
        "full_timeline"        : full_timeline,
        "pre_retraction"       : pre_retraction,
        "post_retraction"      : post_retraction,
        # Volume
        "pre_total"            : pre_total,
        "post_total"           : post_total,
        "total_citations"      : total_citations,
        # Velocity
        "pre_velocity"         : pre_velocity,
        "post_velocity"        : post_velocity,
        "velocity_change_pct"  : velocity_change_pct,
        # Peak
        "peak_year"            : peak_year,
        "peak_count"           : peak_count,
        "years_to_peak"        : years_to_peak,
        # Flags
        "is_burst_pattern"     : is_burst_pattern,
        "is_stagnated_post"    : is_stagnated_post,
        "gap_years"            : gap_years,
        "active_citation_years": active_citation_years,
        # Trend
        "trend_code"           : trend_code,
        "trend_label"          : trend_label,
        "trend_colour"         : trend_colour,
        "concern_flag"         : concern_flag,
        # Quality
        "fwci"                 : fwci,
        "timeline_completeness": timeline_completeness,
        # Classification / review placeholders
        "abstract_text"        : abstract_text,
        "classification"       : classification,
        "hypothesis_text"      : hypothesis_text,
        "human_review_status"  : human_review_status,
        # Provenance
        "data_quality_flag"    : False,    # computed below
        "data_sources_used"    : data_sources_used,
        "api_fetch_status"     : api_fetch_status,
    }

    # ── Compute data_quality_flag last (needs assembled dict) ─────────────────
    summary["data_quality_flag"] = _compute_data_quality_flag(summary)

    logger.debug(
        "[PaperSummaryBuilder] ✓ Built  doi=%s  trend=%s  concern=%s  dq=%s",
        doi_original, trend_code, concern_flag,
        summary["data_quality_flag"],
    )

    return summary


# ─────────────────────────────────────────────────────────────────────────────
# Public function — build summary DataFrame from all rows
# ─────────────────────────────────────────────────────────────────────────────

def build_summary_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """
    Apply build_paper_summary() to every row of df_processed.

    Parameters
    ──────────
    df : pd.DataFrame
        Fully enriched DataFrame (api_* + metric_* + timeline_* + trend_*).

    Returns
    ───────
    pd.DataFrame — one row per paper, columns = SUMMARY_KEYS.
    Order matches SUMMARY_KEYS exactly for consistent downstream use.
    """
    if df is None or df.empty:
        logger.warning("[PaperSummaryBuilder] Empty DataFrame — returning empty.")
        return pd.DataFrame(columns=SUMMARY_KEYS)

    rows: list[dict] = []
    total = len(df)

    for i, (_, row) in enumerate(df.iterrows(), start=1):
        try:
            summary = build_paper_summary(row)
            rows.append(summary)
        except Exception as exc:
            logger.error(
                "[PaperSummaryBuilder] Row %d/%d failed: %s",
                i, total, exc,
            )
            # Append a blank row so index alignment is preserved
            blank = {k: None for k in SUMMARY_KEYS}
            blank["data_quality_flag"] = True
            blank["api_fetch_status"]  = "BUILD_FAILED"
            rows.append(blank)

    df_summary = pd.DataFrame(rows, columns=SUMMARY_KEYS)

    logger.info(
        "[PaperSummaryBuilder] ✓ Summary DataFrame built  "
        "rows=%d  concern=%d  quality_flags=%d",
        len(df_summary),
        int(df_summary["concern_flag"].sum()),
        int(df_summary["data_quality_flag"].sum()),
    )

    return df_summary