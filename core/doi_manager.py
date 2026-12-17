# core/doi_manager.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — DOI Cleaner, Type Detector & Pair Validator
# Handles all DOI normalisation, classification, and quality checks
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import re
import logging
import pandas as pd

from typing import Optional, Tuple

logger = logging.getLogger("RetractVision.DOIManager")

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

# Prefixes to strip during cleaning
DOI_PREFIXES_TO_STRIP: list[str] = [
    "https://doi.org/",
    "http://doi.org/",
    "https://dx.doi.org/",
    "http://dx.doi.org/",
    "doi.org/",
    "doi:",
    "DOI:",
    "DOI: ",
    "doi: ",
]

# Title keywords that indicate this is a RETRACTION NOTE (not original paper)
RETRACTION_NOTE_KEYWORDS: list[str] = [
    "retraction note",
    "retraction notice",
    "notice of retraction",
    "retracted:",
    "retracted article",
    "retraction of",
    "withdrawal notice",
    "notice of withdrawal",
    "correction notice",
    "erratum",
    "expression of concern",
    "publisher's note",
    "editorial retraction",
    "author retraction",
]

# DOI format validation pattern (permissive — catches most real DOIs)
# Must start with "10." followed by 4+ digits, slash, then suffix
DOI_PATTERN = re.compile(
    r"^10\.\d{4,}[\w\.\-/:\(\)#%<>]+$",
    re.IGNORECASE,
)

# Null-like string values to treat as missing DOI
NULL_STRINGS: set[str] = {
    "nan", "none", "na", "<na>", "", "n/a",
    "not available", "unknown", "missing",
}


# ─────────────────────────────────────────────────────────────────────────────
# DOIResult — structured return for validate_doi_pair()
# ─────────────────────────────────────────────────────────────────────────────

class DOIResult:
    """
    Holds the output of validate_doi_pair().

    Attributes
    ──────────
    original_doi_clean   : str  — cleaned original paper DOI
    retraction_doi_clean : str  — cleaned retraction notice DOI
    original_type        : str  — 'original' | 'retraction_note' | 'unknown'
    retraction_type      : str  — 'original' | 'retraction_note' | 'unknown'
    has_warning          : bool — True if any flag is raised
    warning_reasons      : list[str] — list of all warning messages
    is_original_missing  : bool
    is_retraction_missing: bool
    are_dois_identical   : bool
    original_looks_like_retraction: bool
    original_format_valid: bool
    retraction_format_valid: bool
    """

    def __init__(self):
        self.original_doi_clean            : Optional[str] = None
        self.retraction_doi_clean          : Optional[str] = None
        self.original_type                 : str  = "unknown"
        self.retraction_type               : str  = "unknown"
        self.has_warning                   : bool = False
        self.warning_reasons               : list[str] = []
        self.is_original_missing           : bool = False
        self.is_retraction_missing         : bool = False
        self.are_dois_identical            : bool = False
        self.original_looks_like_retraction: bool = False
        self.original_format_valid         : bool = False
        self.retraction_format_valid       : bool = False

    def to_dict(self) -> dict:
        return {
            "original_doi_clean"             : self.original_doi_clean,
            "retraction_doi_clean"           : self.retraction_doi_clean,
            "original_type"                  : self.original_type,
            "retraction_type"                : self.retraction_type,
            "has_warning"                    : self.has_warning,
            "warning_reasons"                : self.warning_reasons,
            "is_original_missing"            : self.is_original_missing,
            "is_retraction_missing"          : self.is_retraction_missing,
            "are_dois_identical"             : self.are_dois_identical,
            "original_looks_like_retraction" : self.original_looks_like_retraction,
            "original_format_valid"          : self.original_format_valid,
            "retraction_format_valid"        : self.retraction_format_valid,
        }

    def add_warning(self, reason: str) -> None:
        """Add a warning reason and mark has_warning=True."""
        self.warning_reasons.append(reason)
        self.has_warning = True

    def __repr__(self) -> str:
        return (
            f"DOIResult("
            f"original={self.original_doi_clean!r}  "
            f"retraction={self.retraction_doi_clean!r}  "
            f"warning={self.has_warning}  "
            f"reasons={self.warning_reasons})"
        )


# ─────────────────────────────────────────────────────────────────────────────
# 1. clean_doi()
# ─────────────────────────────────────────────────────────────────────────────

def clean_doi(doi_string: Optional[str]) -> Optional[str]:
    """
    Clean and normalise a raw DOI string.

    Steps
    ─────
    1. Handle None / null-like values → return None
    2. Strip outer whitespace
    3. Remove known URL prefixes (https://doi.org/ etc.)
    4. Remove "doi:" prefix (case-insensitive)
    5. Lowercase
    6. Strip again after prefix removal

    Parameters
    ──────────
    doi_string : raw DOI string from CSV or API

    Returns
    ───────
    str  — cleaned DOI  e.g. "10.1109/test.2022.123456"
    None — if input was missing/null/empty

    Examples
    ────────
    "https://doi.org/10.1109/TEST" → "10.1109/test"
    "doi:10.1000/xyz"              → "10.1000/xyz"
    "  10.1234/abc  "              → "10.1234/abc"
    None                           → None
    """
    if doi_string is None:
        return None

    doi = str(doi_string).strip()

    # Check for null-like string values
    if doi.lower() in NULL_STRINGS or doi.lower() in {"unavailable", "null", "nil"}:
        return None

    # Remove known URL prefixes (longest first to avoid partial matches)
    prefixes_sorted = sorted(DOI_PREFIXES_TO_STRIP, key=len, reverse=True)
    for prefix in prefixes_sorted:
        if doi.lower().startswith(prefix.lower()):
            doi = doi[len(prefix):]
            break

    # Remove "doi:" prefix with regex (handles spacing variations)
    doi = re.sub(r"^doi\s*:\s*", "", doi, flags=re.IGNORECASE)

    # Lowercase and strip
    doi = doi.lower().strip()

    # Final null check after cleaning
    if not doi or doi in NULL_STRINGS or doi in {"unavailable", "null", "nil"}:
        return None

    return doi


# ─────────────────────────────────────────────────────────────────────────────
# 2. validate_doi_format()
# ─────────────────────────────────────────────────────────────────────────────

def validate_doi_format(doi: Optional[str]) -> bool:
    """
    Check if a cleaned DOI matches the standard DOI format.

    A valid DOI must:
    - Start with "10."
    - Followed by 4+ digits (registrant code)
    - Followed by "/"
    - Followed by at least one character (suffix)

    Parameters
    ──────────
    doi : already-cleaned DOI string (from clean_doi())

    Returns
    ───────
    True  — matches DOI pattern
    False — does not match or is None
    """
    if doi is None:
        return False
    return bool(DOI_PATTERN.match(doi.strip()))


# ─────────────────────────────────────────────────────────────────────────────
# 3. detect_doi_type()
# ─────────────────────────────────────────────────────────────────────────────

def detect_doi_type(
    doi  : Optional[str],
    title: Optional[str] = None,
) -> str:
    """
    Detect whether a DOI belongs to an original paper or a retraction note.

    Logic
    ─────
    1. If title contains retraction note keywords → 'retraction_note'
    2. If doi is None or invalid               → 'unknown'
    3. Otherwise                               → 'original'

    Parameters
    ──────────
    doi   : cleaned DOI string
    title : paper title string (optional — improves classification)

    Returns
    ───────
    'original'        — paper is an original research article
    'retraction_note' — paper is a retraction/withdrawal notice
    'unknown'         — cannot determine (missing DOI or title)
    """
    # Check title for retraction keywords
    if title and isinstance(title, str):
        title_lower = title.lower().strip()
        for keyword in RETRACTION_NOTE_KEYWORDS:
            if keyword in title_lower:
                logger.debug(
                    f"[detect_doi_type] retraction_note detected  "
                    f"keyword='{keyword}'  title='{title[:60]}'"
                )
                return "retraction_note"

    # No DOI → unknown
    if doi is None:
        return "unknown"

    # Valid DOI + no retraction keywords → original
    if validate_doi_format(doi):
        return "original"

    return "unknown"


# ─────────────────────────────────────────────────────────────────────────────
# 4. validate_doi_pair()
# ─────────────────────────────────────────────────────────────────────────────

def validate_doi_pair(
    original_doi  : Optional[str],
    retraction_doi: Optional[str],
    title         : Optional[str] = None,
) -> DOIResult:
    """
    Validate and quality-check an (original_doi, retraction_doi) pair.

    Flags Raised
    ────────────
    1. original_doi is missing
    2. retraction_doi is missing
    3. Both DOIs are identical (likely data entry error)
    4. original_doi looks like a retraction note (title keyword match)
    5. original_doi has invalid format
    6. retraction_doi has invalid format

    Parameters
    ──────────
    original_doi   : raw DOI of the original paper
    retraction_doi : raw DOI of the retraction notice
    title          : paper title (optional)

    Returns
    ───────
    DOIResult instance with all flags set
    """
    result = DOIResult()

    # ── Clean both DOIs ───────────────────────────────────────────────────────
    result.original_doi_clean   = clean_doi(original_doi)
    result.retraction_doi_clean = clean_doi(retraction_doi)

    # ── Flag: missing original ────────────────────────────────────────────────
    if result.original_doi_clean is None:
        result.is_original_missing = True
        result.add_warning("Original paper DOI is missing")

    # ── Flag: missing retraction ──────────────────────────────────────────────
    if result.retraction_doi_clean is None:
        result.is_retraction_missing = True
        result.add_warning("Retraction notice DOI is missing")

    # ── Flag: identical DOIs ──────────────────────────────────────────────────
    if (
        result.original_doi_clean is not None
        and result.retraction_doi_clean is not None
        and result.original_doi_clean == result.retraction_doi_clean
    ):
        result.are_dois_identical = True
        result.add_warning(
            f"Original and retraction DOIs are identical: "
            f"'{result.original_doi_clean}'"
        )

    # ── Detect types ──────────────────────────────────────────────────────────
    result.original_type   = detect_doi_type(result.original_doi_clean, title)
    result.retraction_type = detect_doi_type(result.retraction_doi_clean)

    # ── Flag: original looks like a retraction note ───────────────────────────
    if result.original_type == "retraction_note":
        result.original_looks_like_retraction = True
        result.add_warning(
            "Original paper DOI title suggests this IS a retraction note "
            "(may be swapped with retraction DOI)"
        )

    # ── Validate DOI formats ──────────────────────────────────────────────────
    result.original_format_valid   = validate_doi_format(
        result.original_doi_clean
    )
    result.retraction_format_valid = validate_doi_format(
        result.retraction_doi_clean
    )

    if (
        result.original_doi_clean is not None
        and not result.original_format_valid
    ):
        result.add_warning(
            f"Original DOI has invalid format: "
            f"'{result.original_doi_clean}'"
        )

    if (
        result.retraction_doi_clean is not None
        and not result.retraction_format_valid
    ):
        result.add_warning(
            f"Retraction DOI has invalid format: "
            f"'{result.retraction_doi_clean}'"
        )

    logger.debug(
        f"[validate_doi_pair] "
        f"original={result.original_doi_clean!r}  "
        f"retraction={result.retraction_doi_clean!r}  "
        f"warning={result.has_warning}  "
        f"reasons={result.warning_reasons}"
    )

    return result


# ─────────────────────────────────────────────────────────────────────────────
# 5. apply_doi_cleaning_to_df()
# ─────────────────────────────────────────────────────────────────────────────

def apply_doi_cleaning_to_df(df: pd.DataFrame) -> pd.DataFrame:
    """
    Apply full DOI cleaning and validation to an entire DataFrame.

    Columns Added / Updated
    ───────────────────────
    OriginalPaperDOI      — cleaned (overwrite)
    RetractionDOI         — cleaned (overwrite)
    original_doi_type     — 'original' | 'retraction_note' | 'unknown'
    retraction_doi_type   — 'original' | 'retraction_note' | 'unknown'
    doi_warning           — True if any flag raised for this row
    doi_warning_reason    — pipe-separated string of all warnings

    Parameters
    ──────────
    df : cleaned DataFrame (from clean_dataframe())

    Returns
    ───────
    pd.DataFrame — with new/updated DOI columns
    """
    df = df.copy()

    # ── Initialise new columns ────────────────────────────────────────────────
    df["original_doi_type"]   = "unknown"
    df["retraction_doi_type"] = "unknown"
    df["doi_warning"]         = False
    df["doi_warning_reason"]  = ""

    # ── Identify source columns ───────────────────────────────────────────────
    has_original   = "OriginalPaperDOI" in df.columns
    has_retraction = "RetractionDOI"    in df.columns
    has_title      = "Title"            in df.columns

    if not has_original and not has_retraction:
        logger.warning("[DOIManager] No DOI columns found in DataFrame")
        return df

    warn_count = 0

    for idx in df.index:
        # ── Get raw values ────────────────────────────────────────────────────
        raw_orig = (
            df.at[idx, "OriginalPaperDOI"] if has_original else None
        )
        raw_ret  = (
            df.at[idx, "RetractionDOI"]    if has_retraction else None
        )
        title    = (
            str(df.at[idx, "Title"])       if has_title else None
        )

        # ── Validate pair ─────────────────────────────────────────────────────
        pair_result = validate_doi_pair(
            original_doi   = raw_orig,
            retraction_doi = raw_ret,
            title          = title,
        )

        # ── Write cleaned DOIs back ───────────────────────────────────────────
        if has_original:
            df.at[idx, "OriginalPaperDOI"] = pair_result.original_doi_clean

        if has_retraction:
            df.at[idx, "RetractionDOI"] = pair_result.retraction_doi_clean

        # ── Write type classifications ────────────────────────────────────────
        df.at[idx, "original_doi_type"]   = pair_result.original_type
        df.at[idx, "retraction_doi_type"] = pair_result.retraction_type

        # ── Write warning flags ───────────────────────────────────────────────
        df.at[idx, "doi_warning"] = pair_result.has_warning

        if pair_result.warning_reasons:
            df.at[idx, "doi_warning_reason"] = " | ".join(
                pair_result.warning_reasons
            )
            warn_count += 1

    logger.info(
        f"[DOIManager] ✓ DOI cleaning complete  "
        f"rows={len(df)}  "
        f"warnings={warn_count}"
    )

    return df


# ─────────────────────────────────────────────────────────────────────────────
# 6. get_doi_summary()
# ─────────────────────────────────────────────────────────────────────────────

def get_doi_summary(df: pd.DataFrame) -> dict:
    """
    Return summary statistics about DOI quality in the DataFrame.

    Returns
    ───────
    dict with keys:
        total_rows
        original_doi_present
        original_doi_missing
        retraction_doi_present
        retraction_doi_missing
        pairs_with_warning
        identical_doi_pairs
        original_type_counts   {type: count}
        retraction_type_counts {type: count}
        warning_rate_pct
    """
    summary: dict = {"total_rows": len(df)}

    if "OriginalPaperDOI" in df.columns:
        summary["original_doi_present"] = int(df["OriginalPaperDOI"].notna().sum())
        summary["original_doi_missing"] = int(df["OriginalPaperDOI"].isna().sum())
    else:
        summary["original_doi_present"] = 0
        summary["original_doi_missing"] = len(df)

    if "RetractionDOI" in df.columns:
        summary["retraction_doi_present"] = int(df["RetractionDOI"].notna().sum())
        summary["retraction_doi_missing"] = int(df["RetractionDOI"].isna().sum())
    else:
        summary["retraction_doi_present"] = 0
        summary["retraction_doi_missing"] = len(df)

    if "doi_warning" in df.columns:
        warn_count = int(df["doi_warning"].sum())
        summary["pairs_with_warning"] = warn_count
        summary["warning_rate_pct"] = round(
            warn_count / len(df) * 100 if len(df) > 0 else 0, 1
        )
    else:
        summary["pairs_with_warning"] = 0
        summary["warning_rate_pct"]   = 0.0

    # Identical DOI pairs
    if "OriginalPaperDOI" in df.columns and "RetractionDOI" in df.columns:
        identical = (
            df["OriginalPaperDOI"].notna()
            & df["RetractionDOI"].notna()
            & (df["OriginalPaperDOI"] == df["RetractionDOI"])
        ).sum()
        summary["identical_doi_pairs"] = int(identical)
    else:
        summary["identical_doi_pairs"] = 0

    # Type distributions
    if "original_doi_type" in df.columns:
        summary["original_type_counts"] = (
            df["original_doi_type"].value_counts().to_dict()
        )
    if "retraction_doi_type" in df.columns:
        summary["retraction_type_counts"] = (
            df["retraction_doi_type"].value_counts().to_dict()
        )

    return summary