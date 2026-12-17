# core/data_ingestion.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — CSV Column Validator & Data Ingestion Pipeline
# Validates Retraction Watch CSV structure, maps columns, cleans data
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import logging
import pandas  as pd

from difflib  import SequenceMatcher
from typing   import Optional

logger = logging.getLogger("RetractVision.DataIngestion")

# ─────────────────────────────────────────────────────────────────────────────
# Column Definitions
# ─────────────────────────────────────────────────────────────────────────────

# Columns that MUST exist for core features to work
REQUIRED_COLUMNS: list[str] = [
    "Title",
    "Institution",
    "Journal",
    "Publisher",
    "Country",
    "Author",
    "ArticleType",
    "RetractionDate",
    "RetractionDOI",
    "OriginalPaperDOI",
    "Reason",
]

# Columns that are useful but not critical
OPTIONAL_COLUMNS: list[str] = [
    "Record ID",
    "Subject",
    "URLS",
    "OriginalPaperDate",
    "Paywalled",
    "Notes",
]

# All columns we ideally want
ALL_EXPECTED_COLUMNS: list[str] = REQUIRED_COLUMNS + OPTIONAL_COLUMNS

# ── Column aliases ─────────────────────────────────────────────────────────────
# Maps alternative names → canonical name
# Handles different Retraction Watch export versions
COLUMN_ALIASES: dict[str, str] = {
    # Record ID variants
    "record id"          : "Record ID",
    "recordid"           : "Record ID",
    "id"                 : "Record ID",
    # Title variants
    "paper title"        : "Title",
    "article title"      : "Title",
    # Author variants
    "authors"            : "Author",
    "author name"        : "Author",
    # Journal variants
    "journal name"       : "Journal",
    "publication"        : "Journal",
    # DOI variants
    "doi"                : "OriginalPaperDOI",
    "original doi"       : "OriginalPaperDOI",
    "paper doi"          : "OriginalPaperDOI",
    "retraction doi"     : "RetractionDOI",
    # Date variants
    "retraction date"    : "RetractionDate",
    "date retracted"     : "RetractionDate",
    "original date"      : "OriginalPaperDate",
    "publication date"   : "OriginalPaperDate",
    # Reason variants
    "retraction reason"  : "Reason",
    "reasons"            : "Reason",
    # ArticleType variants
    "article type"       : "ArticleType",
    "type"               : "ArticleType",
    "paper type"         : "ArticleType",
    # Country variants
    "countries"          : "Country",
    # Institution variants
    "institutions"       : "Institution",
    "university"         : "Institution",
    # Publisher variants
    "publishers"         : "Publisher",
    # Subject variants
    "subjects"           : "Subject",
    "field"              : "Subject",
    # URL variants
    "url"                : "URLS",
    "links"              : "URLS",
    # Paywalled variants
    "paywall"            : "Paywalled",
    "open access"        : "Paywalled",
}

# Similarity threshold for fuzzy matching (0.0 – 1.0)
FUZZY_MATCH_THRESHOLD: float = 0.82


# ─────────────────────────────────────────────────────────────────────────────
# ValidationResult — structured return type
# ─────────────────────────────────────────────────────────────────────────────

class ValidationResult:
    """
    Holds the full output of validate_columns().

    Attributes
    ──────────
    is_valid         : True if all REQUIRED_COLUMNS are present (after mapping)
    df_mapped        : DataFrame with columns renamed to canonical names
    missing_required : Required columns not found anywhere
    missing_optional : Optional columns not present (informational only)
    mapped_columns   : dict {original_name → canonical_name} for renamed cols
    fuzzy_suggestions: dict {missing_col → best_fuzzy_match_in_csv}
    original_columns : list of columns as they appeared in the uploaded file
    row_count        : number of data rows
    col_count        : number of columns after mapping
    warnings         : list of non-fatal warning strings
    errors           : list of fatal error strings
    """

    def __init__(self):
        self.is_valid          : bool              = False
        self.df_mapped         : Optional[pd.DataFrame] = None
        self.missing_required  : list[str]         = []
        self.missing_optional  : list[str]         = []
        self.mapped_columns    : dict[str, str]    = {}
        self.fuzzy_suggestions : dict[str, str]    = {}
        self.original_columns  : list[str]         = []
        self.row_count         : int               = 0
        self.col_count         : int               = 0
        self.warnings          : list[str]         = []
        self.errors            : list[str]         = []

    def to_dict(self) -> dict:
        return {
            "is_valid"          : self.is_valid,
            "missing_required"  : self.missing_required,
            "missing_optional"  : self.missing_optional,
            "mapped_columns"    : self.mapped_columns,
            "fuzzy_suggestions" : self.fuzzy_suggestions,
            "original_columns"  : self.original_columns,
            "row_count"         : self.row_count,
            "col_count"         : self.col_count,
            "warnings"          : self.warnings,
            "errors"            : self.errors,
        }


# ─────────────────────────────────────────────────────────────────────────────
# Core Function: validate_columns()
# ─────────────────────────────────────────────────────────────────────────────

def validate_columns(df: pd.DataFrame) -> ValidationResult:
    """
    Validate a Retraction Watch DataFrame against required column schema.

    Process
    ───────
    1. Record original column names
    2. Apply alias mapping  (exact, case-insensitive)
    3. Apply fuzzy matching (for near-miss column names)
    4. Check required columns are all present
    5. Report missing optional columns as warnings
    6. Return ValidationResult with full details

    Parameters
    ──────────
    df : Raw DataFrame from csv_loader.load_csv()

    Returns
    ───────
    ValidationResult instance
    """
    result = ValidationResult()
    result.original_columns = df.columns.tolist()
    result.row_count        = len(df)

    # ── Step 1: Build rename map (original → canonical) ───────────────────────
    rename_map: dict[str, str] = {}
    current_cols_lower         = {c.lower().strip(): c for c in df.columns}

    # Pass 1 — exact alias match (case-insensitive) ───────────────────────────
    for original_lower, original_case in current_cols_lower.items():
        if original_lower in COLUMN_ALIASES:
            canonical = COLUMN_ALIASES[original_lower]
            if original_case != canonical:
                rename_map[original_case] = canonical
                logger.info(
                    f"[Validator] Alias match: "
                    f"'{original_case}' → '{canonical}'"
                )

    # Apply alias renames to a working copy
    df_work = df.rename(columns=rename_map)
    result.mapped_columns = rename_map.copy()

    # Pass 2 — fuzzy match for still-missing required columns ─────────────────
    still_missing = [
        col for col in REQUIRED_COLUMNS
        if col not in df_work.columns
    ]

    fuzzy_renames: dict[str, str] = {}

    for missing_col in still_missing:
        best_match, score = _best_fuzzy_match(
            missing_col,
            [c for c in df_work.columns if c not in rename_map.values()],
        )
        if best_match and score >= FUZZY_MATCH_THRESHOLD:
            fuzzy_renames[best_match] = missing_col
            result.fuzzy_suggestions[missing_col] = (
                f"'{best_match}' (similarity {score:.0%})"
            )
            logger.info(
                f"[Validator] Fuzzy match: "
                f"'{best_match}' → '{missing_col}'  score={score:.2f}"
            )
        elif best_match:
            # Below threshold — suggest but don't auto-rename
            result.fuzzy_suggestions[missing_col] = (
                f"Closest: '{best_match}' "
                f"(similarity {score:.0%} — below threshold)"
            )

    # Apply fuzzy renames
    if fuzzy_renames:
        df_work = df_work.rename(columns=fuzzy_renames)
        result.mapped_columns.update(fuzzy_renames)

    # ── Step 2: Check required columns ────────────────────────────────────────
    result.missing_required = [
        col for col in REQUIRED_COLUMNS
        if col not in df_work.columns
    ]

    # ── Step 3: Check optional columns ───────────────────────────────────────
    result.missing_optional = [
        col for col in OPTIONAL_COLUMNS
        if col not in df_work.columns
    ]

    # ── Step 4: Build warnings & errors ──────────────────────────────────────
    if result.missing_optional:
        result.warnings.append(
            f"Optional columns not found: "
            f"{result.missing_optional}. "
            f"Some features will be limited."
        )

    if result.mapped_columns:
        mapped_str = ", ".join(
            f"'{k}' → '{v}'"
            for k, v in result.mapped_columns.items()
        )
        result.warnings.append(f"Column names auto-mapped: {mapped_str}")

    if result.missing_required:
        for col in result.missing_required:
            suggestion = result.fuzzy_suggestions.get(col, "")
            msg = f"Required column missing: '{col}'"
            if suggestion:
                msg += f"  (Did you mean {suggestion}?)"
            result.errors.append(msg)

    # ── Step 5: Final verdict ─────────────────────────────────────────────────
    result.is_valid  = len(result.missing_required) == 0
    result.df_mapped = df_work
    result.col_count = len(df_work.columns)

    if result.is_valid:
        logger.info(
            f"[Validator] ✓ Validation PASSED  "
            f"rows={result.row_count}  cols={result.col_count}"
        )
    else:
        logger.warning(
            f"[Validator] ✗ Validation FAILED  "
            f"missing={result.missing_required}"
        )

    return result


# ─────────────────────────────────────────────────────────────────────────────
# _best_fuzzy_match() — Find closest column name using SequenceMatcher
# ─────────────────────────────────────────────────────────────────────────────

def _best_fuzzy_match(
    target    : str,
    candidates: list[str],
) -> tuple[Optional[str], float]:
    """
    Find the most similar string in candidates to target.

    Uses Python's difflib.SequenceMatcher (no extra dependencies).

    Returns
    ───────
    (best_match_string, similarity_score)  or  (None, 0.0)
    """
    if not candidates:
        return None, 0.0

    best_match : Optional[str] = None
    best_score : float         = 0.0

    for candidate in candidates:
        score = SequenceMatcher(
            None,
            target.lower().strip(),
            candidate.lower().strip(),
        ).ratio()

        if score > best_score:
            best_score = score
            best_match = candidate

    return best_match, best_score


# ─────────────────────────────────────────────────────────────────────────────
# get_column_report() — Human-readable column status table
# ─────────────────────────────────────────────────────────────────────────────

def get_column_report(
    result: ValidationResult,
) -> pd.DataFrame:
    """
    Build a DataFrame showing status of every expected column.

    Returns
    ───────
    pd.DataFrame with columns:
        Column, Category, Status, Note
    """
    rows = []

    for col in REQUIRED_COLUMNS:
        if col in (result.df_mapped.columns if result.df_mapped is not None else []):
            # Check if it was remapped
            was_mapped = any(v == col for v in result.mapped_columns.values())
            status = "✅ Present (remapped)" if was_mapped else "✅ Present"
            note   = (
                f"Remapped from "
                f"'{[k for k,v in result.mapped_columns.items() if v==col][0]}'"
                if was_mapped else ""
            )
        else:
            status = "❌ Missing"
            note   = result.fuzzy_suggestions.get(col, "Not found in CSV")

        rows.append({
            "Column"  : col,
            "Category": "Required",
            "Status"  : status,
            "Note"    : note,
        })

    for col in OPTIONAL_COLUMNS:
        if col in (result.df_mapped.columns if result.df_mapped is not None else []):
            was_mapped = any(v == col for v in result.mapped_columns.values())
            status = "✅ Present (remapped)" if was_mapped else "✅ Present"
            note   = ""
        else:
            status = "⚠️ Not found"
            note   = result.fuzzy_suggestions.get(col, "")

        rows.append({
            "Column"  : col,
            "Category": "Optional",
            "Status"  : status,
            "Note"    : note,
        })

    return pd.DataFrame(rows)


# ─────────────────────────────────────────────────────────────────────────────
# render_validation_ui() — Streamlit UI for validation results
# ─────────────────────────────────────────────────────────────────────────────

def render_validation_ui(result: ValidationResult) -> None:
    """
    Render Streamlit components showing full validation report.
    Call this from ui/upload_page.py after validation.
    """
    import streamlit as st

    # ── SUCCESS ───────────────────────────────────────────────────────────────
    if result.is_valid:
        st.success(
            f"✅ **CSV Validated Successfully**  \n"
            f"📄 {result.row_count:,} rows · "
            f"{result.col_count} columns · "
            f"All {len(REQUIRED_COLUMNS)} required columns present"
        )
    # ── FAILURE ───────────────────────────────────────────────────────────────
    else:
        st.error(
            f"❌ **Validation Failed** — "
            f"{len(result.missing_required)} required column(s) missing"
        )
        with st.expander("🔍 Missing Required Columns — Details", expanded=True):
            for err in result.errors:
                st.markdown(f"- {err}")

    # ── Column mapping notice ─────────────────────────────────────────────────
    if result.mapped_columns:
        with st.expander(
            f"🔄 {len(result.mapped_columns)} Column(s) Auto-Renamed",
            expanded=False
        ):
            for original, canonical in result.mapped_columns.items():
                st.markdown(
                    f"  `{original}` → `{canonical}`"
                )

    # ── Warnings ──────────────────────────────────────────────────────────────
    for w in result.warnings:
        # Skip the mapping warning (already shown above)
        if "auto-mapped" not in w:
            st.warning(f"⚠️ {w}")

    # ── Fuzzy suggestions for still-missing cols ──────────────────────────────
    unresolved_fuzzy = {
        col: sug
        for col, sug in result.fuzzy_suggestions.items()
        if col in result.missing_required
        and "below threshold" in sug
    }
    if unresolved_fuzzy:
        with st.expander("💡 Column Name Suggestions", expanded=True):
            st.markdown(
                "These columns are still missing. "
                "Did you mean one of these?"
            )
            for missing, suggestion in unresolved_fuzzy.items():
                st.markdown(f"  - **{missing}** → {suggestion}")

    # ── Full column report table ──────────────────────────────────────────────
    with st.expander("📋 Full Column Report", expanded=False):
        report_df = get_column_report(result)

        # Style the Status column
        st.dataframe(
            report_df,
            use_container_width = True,
            hide_index          = True,
            column_config       = {
                "Column"  : st.column_config.TextColumn("Column",    width=160),
                "Category": st.column_config.TextColumn("Category",  width=90),
                "Status"  : st.column_config.TextColumn("Status",    width=180),
                "Note"    : st.column_config.TextColumn("Note",      width=280),
            }
        )

    # ── Optional columns missing ──────────────────────────────────────────────
    if result.missing_optional:
        with st.expander(
            f"ℹ️ {len(result.missing_optional)} Optional Column(s) Not Found",
            expanded=False
        ):
            st.caption(
                "These columns are optional. "
                "Core features will still work."
            )
            for col in result.missing_optional:
                st.markdown(f"  - `{col}`")

# ─────────────────────────────────────────────────────────────────────────────
# STEP 8 ADDITIONS — ArticleType Filter & Data Cleaning
# ─────────────────────────────────────────────────────────────────────────────

import re
import numpy as np

# ─────────────────────────────────────────────────────────────────────────────
# ArticleType Keywords — conference paper detection
# ─────────────────────────────────────────────────────────────────────────────

CONFERENCE_ARTICLE_TYPES: list[str] = [
    "conference paper",
    "conference abstract",
    "conference abstract/paper",
    "conference review",
    "proceedings paper",
    "proceedings article",
    "proceedings",
    "conference",
    "abstract",
]

# Keywords for Journal/Publisher-based fallback detection
CONFERENCE_VENUE_KEYWORDS: list[str] = [
    "conference",
    "proceedings",
    "symposium",
    "workshop",
    "congress",
    "lecture notes",
    "springer lecture",
    "ieee ",
    "acm ",
]

# NaN replacement values per column
NAN_REPLACEMENTS: dict[str, str] = {
    "Reason"         : "Unknown",
    "Institution"    : "Not Specified",
    "Author"         : "Unknown Author",
    "Country"        : "Unknown Country",
    "Publisher"      : "Unknown Publisher",
    "Subject"        : "Unknown Subject",
    "Notes"          : "",
    "URLS"           : "",
}


# ─────────────────────────────────────────────────────────────────────────────
# FilterResult — structured return for filter_article_type()
# ─────────────────────────────────────────────────────────────────────────────

class FilterResult:
    """
    Holds the output of filter_article_type().

    Attributes
    ──────────
    df_filtered       : DataFrame — only conference papers
    df_excluded       : DataFrame — non-conference papers (for audit)
    total_input       : int — rows before filter
    total_conference  : int — rows after filter
    total_excluded    : int — rows removed
    filter_rate       : float — % that are conference papers
    article_types_found: list — unique ArticleType values detected
    summary_message   : str  — human-readable one-liner
    """
    def __init__(self):
        self.df_filtered          : Optional[pd.DataFrame] = None
        self.df_excluded          : Optional[pd.DataFrame] = None
        self.total_input          : int   = 0
        self.total_conference     : int   = 0
        self.total_excluded       : int   = 0
        self.filter_rate          : float = 0.0
        self.article_types_found  : list  = []
        self.summary_message      : str   = ""

    def to_dict(self) -> dict:
        return {
            "total_input"         : self.total_input,
            "total_conference"    : self.total_conference,
            "total_excluded"      : self.total_excluded,
            "filter_rate"         : round(self.filter_rate, 2),
            "article_types_found" : self.article_types_found,
            "summary_message"     : self.summary_message,
        }


# ─────────────────────────────────────────────────────────────────────────────
# filter_article_type()
# ─────────────────────────────────────────────────────────────────────────────

def filter_article_type(
    df               : pd.DataFrame,
    include_fallback : bool = True,
) -> FilterResult:
    """
    Filter DataFrame to keep only conference-type papers.

    Strategy
    ────────
    1. Primary   — check ArticleType column against CONFERENCE_ARTICLE_TYPES
    2. Fallback  — check Journal / Publisher columns for venue keywords
                   (only when include_fallback=True)
    3. Combine   — OR both masks

    Parameters
    ──────────
    df               : cleaned DataFrame (from clean_dataframe())
    include_fallback : also match conference keywords in Journal/Publisher

    Returns
    ───────
    FilterResult instance
    """
    result            = FilterResult()
    result.total_input = len(df)

    if df.empty:
        result.summary_message = "Input DataFrame is empty — nothing to filter"
        result.df_filtered     = df.copy()
        result.df_excluded     = df.copy()
        logger.warning("[Filter] Input DataFrame is empty")
        return result

    # ── Build conference mask ─────────────────────────────────────────────────
    conference_mask = pd.Series([False] * len(df), index=df.index)

    # Pass 1: ArticleType column
    if "ArticleType" in df.columns:
        type_pattern = "|".join(
            re.escape(kw) for kw in CONFERENCE_ARTICLE_TYPES
        )
        article_mask = (
            df["ArticleType"]
            .fillna("")
            .astype(str)
            .str.lower()
            .str.strip()
            .str.contains(type_pattern, na=False, regex=True)
        )
        conference_mask = conference_mask | article_mask
        logger.info(
            f"[Filter] ArticleType pass → "
            f"{article_mask.sum()} matches"
        )

    # Pass 2: Venue keyword fallback
    if include_fallback:
        venue_pattern = "|".join(
            re.escape(kw) for kw in CONFERENCE_VENUE_KEYWORDS
        )
        for col in ["Journal", "Publisher"]:
            if col in df.columns:
                venue_mask = (
                    df[col]
                    .fillna("")
                    .astype(str)
                    .str.lower()
                    .str.contains(venue_pattern, na=False, regex=True)
                )
                conference_mask = conference_mask | venue_mask
                logger.info(
                    f"[Filter] {col} venue pass → "
                    f"{venue_mask.sum()} additional matches"
                )

    # ── Apply mask ────────────────────────────────────────────────────────────
    result.df_filtered = df[conference_mask].copy().reset_index(drop=True)
    result.df_excluded = df[~conference_mask].copy().reset_index(drop=True)

    result.total_conference = len(result.df_filtered)
    result.total_excluded   = len(result.df_excluded)
    result.filter_rate      = (
        result.total_conference / result.total_input * 100
        if result.total_input > 0 else 0.0
    )

    # Unique ArticleType values found in conference papers
    if "ArticleType" in result.df_filtered.columns:
        result.article_types_found = (
            result.df_filtered["ArticleType"]
            .dropna()
            .unique()
            .tolist()
        )

    result.summary_message = (
        f"Total records: {result.total_input:,}  |  "
        f"After filter: {result.total_conference:,} conference papers  |  "
        f"Excluded: {result.total_excluded:,}  |  "
        f"Rate: {result.filter_rate:.1f}%"
    )

    logger.info(f"[Filter] ✓ {result.summary_message}")
    return result


# ─────────────────────────────────────────────────────────────────────────────
# clean_dataframe()
# ─────────────────────────────────────────────────────────────────────────────

def parse_rw_dates(series: pd.Series) -> pd.Series:
    """
    Parse Retraction Watch date columns without day/month swaps or format warnings.

    Handles ISO dates (YYYY-MM-DD[...]) strictly first, then infers dayfirst
    for slash-separated strings (defaulting to US M/D/YYYY as used by
    Retraction Watch exports unless first-position tokens > 12 prove D/M/YYYY).
    """
    if pd.api.types.is_datetime64_any_dtype(series):
        return series

    s = series.astype(str).str.strip()
    null_mask = series.isna() | s.str.lower().isin({"nan", "nat", "none", "na", "<na>", ""})
    s = s.mask(null_mask, pd.NA)

    out = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
    valid_vals = s.dropna()
    if valid_vals.empty:
        return out

    iso_mask = valid_vals.str.match(r"^\d{4}-\d{1,2}-\d{1,2}")
    if iso_mask.any():
        out.loc[iso_mask.index[iso_mask]] = pd.to_datetime(
            valid_vals[iso_mask], format="ISO8601", errors="coerce"
        )

    rest = valid_vals[~iso_mask]
    if not rest.empty:
        slash_parts = rest.str.extract(r"^(\d{1,2})/(\d{1,2})/\d{2,4}")
        p1 = pd.to_numeric(slash_parts[0], errors="coerce")
        p2 = pd.to_numeric(slash_parts[1], errors="coerce")
        # Retraction Watch exports use M/D/YYYY unless p1 > 12 proves D/M/YYYY.
        use_dayfirst = bool((p1 > 12).any() and not (p2 > 12).any())
        out.loc[rest.index] = pd.to_datetime(
            rest, dayfirst=use_dayfirst, format="mixed", errors="coerce"
        )

    return out


def clean_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """
    Apply full cleaning pipeline to a validated Retraction Watch DataFrame.

    Steps
    ─────
    a. Strip whitespace from all string columns
    b. Parse RetractionDate   → RetractionYear  (int, nullable)
    c. Parse OriginalPaperDate→ PublicationYear (int, nullable)
    d. Calculate TimeToRetraction = RetractionYear - PublicationYear
    e. Handle NaN per column  (see NAN_REPLACEMENTS)
    f. Normalise DOIs         → lowercase, strip whitespace
    g. Clean Reason field     → split multi-reasons, strip
    h. Add derived columns    → decade, retraction_lag_category

    Parameters
    ──────────
    df : validated DataFrame (output of validate_columns().df_mapped)

    Returns
    ───────
    pd.DataFrame — cleaned copy (original not mutated)
    """
    df = df.copy()

    # ── a. Strip whitespace from all string columns ───────────────────────────
    # a. Strip whitespace
    str_cols = df.select_dtypes(include="object").columns
    for col in str_cols:
        df[col] = df[col].astype(str).str.strip()
        df[col] = df[col].replace({
            "nan"  : pd.NA,
            "NaN"  : pd.NA,
            "None" : pd.NA,
            "none" : pd.NA,
            "<NA>" : pd.NA,
            "NA"   : pd.NA,
            ""     : pd.NA,
        })

    logger.info("[Cleaner] ✓ Step a: Whitespace stripped from string columns")

    # ── b. RetractionDate → RetractionYear ───────────────────────────────────
    if "RetractionDate" in df.columns:
        df["RetractionDate"] = parse_rw_dates(df["RetractionDate"])

        df["RetractionYear"] = (
            df["RetractionDate"]
            .dt.year
            .astype("Int64")        # nullable integer — handles NaT cleanly
        )
        logger.info(
            f"[Cleaner] ✓ Step b: RetractionYear extracted  "
            f"valid={df['RetractionYear'].notna().sum()}"
        )
    else:
        df["RetractionYear"] = pd.NA
        logger.warning("[Cleaner] RetractionDate column not found")

    # ── c. OriginalPaperDate → PublicationYear ────────────────────────────────
    if "OriginalPaperDate" in df.columns:
        df["OriginalPaperDate"] = parse_rw_dates(df["OriginalPaperDate"])

        df["PublicationYear"] = (
            df["OriginalPaperDate"]
            .dt.year
            .astype("Int64")
        )
        logger.info(
            f"[Cleaner] ✓ Step c: PublicationYear extracted  "
            f"valid={df['PublicationYear'].notna().sum()}"
        )
    else:
        # Fallback: try to extract year from OriginalPaperDOI or default
        df["PublicationYear"] = pd.NA
        logger.warning(
            "[Cleaner] OriginalPaperDate not found — "
            "PublicationYear set to NA"
        )

    # ── d. TimeToRetraction = RetractionYear - PublicationYear ───────────────
    if "RetractionYear" in df.columns and "PublicationYear" in df.columns:
        df["TimeToRetraction"] = (
            df["RetractionYear"] - df["PublicationYear"]
        ).astype("Int64")

        # Sanity: negative values (data errors) → NA
        df.loc[
            df["TimeToRetraction"] < 0,
            "TimeToRetraction"
        ] = pd.NA

        valid_ttr = df["TimeToRetraction"].notna().sum()
        logger.info(
            f"[Cleaner] ✓ Step d: TimeToRetraction computed  "
            f"valid={valid_ttr}  "
            f"mean={df['TimeToRetraction'].mean():.1f}yrs"
            if valid_ttr > 0 else
            f"[Cleaner] ✓ Step d: TimeToRetraction computed  valid=0"
        )
    else:
        df["TimeToRetraction"] = pd.NA

    # ── e. Handle NaN values per column ──────────────────────────────────────
    for col, replacement in NAN_REPLACEMENTS.items():
        if col in df.columns:
            before = df[col].isna().sum()
            df[col] = df[col].fillna(replacement)
            after  = df[col].isna().sum()
            if before > 0:
                logger.info(
                    f"[Cleaner] ✓ Step e: '{col}' — "
                    f"filled {before - after} NaN → '{replacement}'"
                )

    logger.info("[Cleaner] ✓ Step e: NaN replacements applied")

    # ── f. Normalise DOI columns ──────────────────────────────────────────────
    for doi_col in ["OriginalPaperDOI", "RetractionDOI"]:
        if doi_col in df.columns:
            df[doi_col] = (
                df[doi_col]
                .astype(str)
                .str.strip()
                .str.lower()
                .str.replace(r"^https?://doi\.org/", "", regex=True)
                .str.replace(r"^doi:", "", regex=True, flags=re.IGNORECASE)
                .replace({
                    "nan"  : pd.NA,
                    "none" : pd.NA,
                    "<na>" : pd.NA,
                    "na"   : pd.NA,
                    ""     : pd.NA,
                })
            )
    logger.info("[Cleaner] ✓ Step f: DOI columns normalised")

    # ── g. Clean Reason field ─────────────────────────────────────────────────
    if "Reason" in df.columns:
        # Standardise delimiters → "+" separated, stripped
        df["Reason"] = (
            df["Reason"]
            .astype(str)
            .str.replace(r"[;|,/]", "+", regex=True)
            .str.replace(r"\s*\+\s*", " + ", regex=True)
            .str.strip()
            .replace({
                "nan"  : "Unknown",
                "None" : "Unknown",
                "none" : "Unknown",
                "<na>" : "Unknown",
                "<NA>" : "Unknown",
                "NA"   : "Unknown",
                ""     : "Unknown",
            })
        )

        # Derive ReasonList column (Python list of individual reasons)
        df["ReasonList"] = (
            df["Reason"]
            .str.split(r"\s*\+\s*")
            .apply(lambda lst: [r.strip() for r in lst if r.strip()])
        )

    logger.info("[Cleaner] ✓ Step g: Reason field normalised + ReasonList added")

    # ── h. Derived columns ────────────────────────────────────────────────────

    # Decade of retraction
    if "RetractionYear" in df.columns:
        df["RetractionDecade"] = (
            (df["RetractionYear"] // 10 * 10)
            .astype("Int64")
        )

    # Retraction lag category
    if "TimeToRetraction" in df.columns:
        df["RetractionLagCategory"] = df["TimeToRetraction"].apply(
            _categorise_lag
        )

    # DOI available flag
    if "OriginalPaperDOI" in df.columns:
        df["has_doi"] = df["OriginalPaperDOI"].notna()

    logger.info("[Cleaner] ✓ Step h: Derived columns added")

    logger.info(
        f"[Cleaner] ✓ Clean complete  "
        f"rows={len(df)}  cols={len(df.columns)}"
    )

    return df


# ─────────────────────────────────────────────────────────────────────────────
# _categorise_lag() — Label TimeToRetraction as a string category
# ─────────────────────────────────────────────────────────────────────────────

def _categorise_lag(years) -> str:
    """
    Map TimeToRetraction (years) to a human-readable category.

    Categories
    ──────────
    < 1 year   → "< 1 Year"
    1–2 years  → "1–2 Years"
    3–5 years  → "3–5 Years"
    6–10 years → "6–10 Years"
    > 10 years → "> 10 Years"
    NaN        → "Unknown"
    """
    try:
        y = int(years)
        if y < 1:
            return "< 1 Year"
        elif y <= 2:
            return "1–2 Years"
        elif y <= 5:
            return "3–5 Years"
        elif y <= 10:
            return "6–10 Years"
        else:
            return "> 10 Years"
    except (TypeError, ValueError):
        return "Unknown"


# ─────────────────────────────────────────────────────────────────────────────
# get_cleaning_summary() — Stats after cleaning
# ─────────────────────────────────────────────────────────────────────────────

def get_cleaning_summary(df: pd.DataFrame) -> pd.DataFrame:
    """
    Return a summary DataFrame of derived column statistics.

    Includes
    ────────
    - RetractionYear range
    - PublicationYear range
    - TimeToRetraction stats
    - RetractionLagCategory distribution
    - DOI availability
    """
    rows = []

    # Year ranges
    for col in ["RetractionYear", "PublicationYear"]:
        if col in df.columns and df[col].notna().any():
            rows.append({
                "Metric"   : f"{col} Min",
                "Value"    : str(int(df[col].min())),
            })
            rows.append({
                "Metric"   : f"{col} Max",
                "Value"    : str(int(df[col].max())),
            })
            rows.append({
                "Metric"   : f"{col} Valid Count",
                "Value"    : f"{df[col].notna().sum():,}",
            })

    # TimeToRetraction
    if "TimeToRetraction" in df.columns and df["TimeToRetraction"].notna().any():
        ttr = df["TimeToRetraction"].dropna()
        rows += [
            {"Metric": "TimeToRetraction Mean",   "Value": f"{ttr.mean():.1f} years"},
            {"Metric": "TimeToRetraction Median", "Value": f"{ttr.median():.1f} years"},
            {"Metric": "TimeToRetraction Min",    "Value": f"{int(ttr.min())} years"},
            {"Metric": "TimeToRetraction Max",    "Value": f"{int(ttr.max())} years"},
            {"Metric": "TimeToRetraction Valid",  "Value": f"{len(ttr):,}"},
        ]

    # Lag categories
    if "RetractionLagCategory" in df.columns:
        counts = df["RetractionLagCategory"].value_counts()
        for cat, cnt in counts.items():
            rows.append({
                "Metric" : f"Lag: {cat}",
                "Value"  : f"{cnt:,} papers",
            })

    # DOI availability
    if "has_doi" in df.columns:
        doi_count = df["has_doi"].sum()
        rows.append({
            "Metric" : "Papers with DOI",
            "Value"  : f"{doi_count:,} / {len(df):,} "
                       f"({doi_count/len(df)*100:.1f}%)",
        })

    return pd.DataFrame(rows)


# ─────────────────────────────────────────────────────────────────────────────
# render_filter_ui() — Streamlit display for filter results
# ─────────────────────────────────────────────────────────────────────────────

def render_filter_ui(
    filter_result  : "FilterResult",
    cleaning_summary: pd.DataFrame = None,
) -> None:
    """
    Render Streamlit components showing filter + cleaning results.
    Call this from ui/upload_page.py.
    """
    import streamlit as st

    # ── Filter summary banner ─────────────────────────────────────────────────
    st.markdown("### 🎓 Conference Paper Filter")

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.metric("📄 Total Input",       f"{filter_result.total_input:,}")
    with c2:
        st.metric("🎓 Conference Papers", f"{filter_result.total_conference:,}")
    with c3:
        st.metric("🚫 Excluded",          f"{filter_result.total_excluded:,}")
    with c4:
        st.metric("📊 Filter Rate",       f"{filter_result.filter_rate:.1f}%")

    # Summary message
    if filter_result.total_conference > 0:
        st.success(f"✅ {filter_result.summary_message}")
    else:
        st.warning(
            f"⚠️ No conference papers detected.  \n"
            f"{filter_result.summary_message}  \n"
            f"Check that ArticleType column contains conference-related values."
        )

    # Article types found
    if filter_result.article_types_found:
        with st.expander("📋 Article Types Found in Conference Papers"):
            for at in sorted(filter_result.article_types_found):
                st.markdown(f"  - `{at}`")

    # ── Cleaning summary ──────────────────────────────────────────────────────
    if cleaning_summary is not None and not cleaning_summary.empty:
        st.markdown("### 🧹 Cleaning Summary")
        st.dataframe(
            cleaning_summary,
            use_container_width = True,
            hide_index          = True,
        )