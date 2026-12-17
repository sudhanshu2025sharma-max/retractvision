"""
processing/cope_mapper.py
Step 24: COPE Retraction Guidelines Alignment Mapper

Maps retraction keywords and classification data to official
COPE (Committee on Publication Ethics) retraction categories.

References:
  COPE Retraction Guidelines (2019)
  https://publicationethics.org/retraction-guidelines

Public API:
  map_to_cope(matched_keywords, classification)
      → dict with primary_cope, all_cope_categories, cope_confidence

  map_cope_dataframe(df)
      → df with cope columns added
"""

from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# SECTION 1 — COPE Category Definitions
# ---------------------------------------------------------------------------
# Official COPE retraction reason categories (2019 guidelines)
# We extend slightly to cover paper-mill / systemic fraud

COPE_CATEGORIES = [
    "Research Misconduct (Systemic)",   # paper mills, citation rings
    "Research Misconduct",              # fabrication, falsification, plagiarism
    "Publisher/Editorial Error",        # publisher error, rogue editor
    "Unreliable Findings (Honest)",     # honest error, calculation error, etc.
    "Authorship Issues",                # authorship dispute, ghostwriting
    "Redundant Publication",            # duplicate, salami slicing
    "Undisclosed Conflict of Interest", # undisclosed conflict
    "Legal/Ethical Issue",              # copyright, court, legal
    "Unclassified",                     # fallback
]

# Priority index: lower index = higher priority when multiple match
_PRIORITY: dict[str, int] = {cat: i for i, cat in enumerate(COPE_CATEGORIES)}

# ---------------------------------------------------------------------------
# SECTION 2 — Keyword → COPE Category Mapping
# ---------------------------------------------------------------------------
# Each entry: keyword_substring → COPE category
# Keywords are matched as substrings of lowercased matched_keyword strings
# Order within each category does not matter (priority handled separately)

KEYWORD_TO_COPE: list[tuple[str, str]] = [

    # ── Research Misconduct (Systemic) ──────────────────────────────────────
    ("paper mill",              "Research Misconduct (Systemic)"),
    ("citation ring",           "Research Misconduct (Systemic)"),
    ("citation manipulat",      "Research Misconduct (Systemic)"),
    ("peer review manipulat",   "Research Misconduct (Systemic)"),
    ("compromised peer review", "Research Misconduct (Systemic)"),
    ("fake peer review",        "Research Misconduct (Systemic)"),
    ("fake review",             "Research Misconduct (Systemic)"),
    ("tortured phrase",         "Research Misconduct (Systemic)"),
    ("contract cheat",          "Research Misconduct (Systemic)"),

    # ── Research Misconduct ──────────────────────────────────────────────────
    ("fabricat",                "Research Misconduct"),
    ("falsif",                  "Research Misconduct"),
    ("plagiar",                 "Research Misconduct"),
    ("fraud",                   "Research Misconduct"),
    ("misconduct",              "Research Misconduct"),
    ("forged",                  "Research Misconduct"),
    ("invented",                "Research Misconduct"),
    ("stolen",                  "Research Misconduct"),
    ("image manipulat",         "Research Misconduct"),
    ("data fabricat",           "Research Misconduct"),
    ("data falsif",             "Research Misconduct"),
    ("data manipulat",          "Research Misconduct"),
    ("research misconduct",     "Research Misconduct"),
    ("authorship fraud",        "Research Misconduct"),
    ("self-plagiar",            "Research Misconduct"),
    ("ethical violation",       "Research Misconduct"),

    # ── Publisher/Editorial Error ────────────────────────────────────────────
    ("publisher error",         "Publisher/Editorial Error"),
    ("rogue editor",            "Publisher/Editorial Error"),
    ("editorial error",         "Publisher/Editorial Error"),
    ("administrative error",    "Publisher/Editorial Error"),

    # ── Unreliable Findings (Honest) ─────────────────────────────────────────
    ("honest error",            "Unreliable Findings (Honest)"),
    ("honest mistake",          "Unreliable Findings (Honest)"),
    ("unintentional",           "Unreliable Findings (Honest)"),
    ("calculation error",       "Unreliable Findings (Honest)"),
    ("methodological error",    "Unreliable Findings (Honest)"),
    ("data entry error",        "Unreliable Findings (Honest)"),
    ("coding error",            "Unreliable Findings (Honest)"),
    ("transcription error",     "Unreliable Findings (Honest)"),
    ("statistical error",       "Unreliable Findings (Honest)"),
    ("software error",          "Unreliable Findings (Honest)"),
    ("typograph",               "Unreliable Findings (Honest)"),
    ("mislabel",                "Unreliable Findings (Honest)"),
    ("inadvertent",             "Unreliable Findings (Honest)"),
    ("oversight",               "Unreliable Findings (Honest)"),
    ("accidental",              "Unreliable Findings (Honest)"),
    ("erroneous",               "Unreliable Findings (Honest)"),
    ("incorrect analysis",      "Unreliable Findings (Honest)"),
    ("no longer supported",     "Unreliable Findings (Honest)"),
    ("reproducib",              "Unreliable Findings (Honest)"),

    # ── Authorship Issues ────────────────────────────────────────────────────
    ("authorship dispute",      "Authorship Issues"),
    ("ghostwrit",               "Authorship Issues"),
    ("undisclosed author",      "Authorship Issues"),

    # ── Redundant Publication ────────────────────────────────────────────────
    ("duplicate publicat",      "Redundant Publication"),
    ("duplicate submission",    "Redundant Publication"),
    ("salami",                  "Redundant Publication"),
    ("duplicate",               "Redundant Publication"),
    ("redundant",               "Redundant Publication"),
    ("copyright infring",       "Redundant Publication"),

    # ── Undisclosed Conflict of Interest ─────────────────────────────────────
    ("undisclosed conflict",    "Undisclosed Conflict of Interest"),
    ("conflict of interest",    "Undisclosed Conflict of Interest"),

    # ── Legal/Ethical Issue ──────────────────────────────────────────────────
    ("legal",                   "Legal/Ethical Issue"),
    ("court",                   "Legal/Ethical Issue"),
    ("copyright",               "Legal/Ethical Issue"),
    ("ethical",                 "Legal/Ethical Issue"),
]


# ---------------------------------------------------------------------------
# SECTION 3 — Classification → COPE fallback
# ---------------------------------------------------------------------------
# When no keywords match, use the Step 21/22 classification as a coarse guide

_CLASSIFICATION_FALLBACK: dict[str, str] = {
    "BAD":     "Research Misconduct",
    "GOOD":    "Unreliable Findings (Honest)",
    "NEUTRAL": "Unclassified",
}

# ---------------------------------------------------------------------------
# SECTION 4 — Core Mapping Function
# ---------------------------------------------------------------------------

def map_to_cope(
    matched_keywords: list[str],
    classification: str = "Neutral",
    reason_text: str = "",
) -> dict:
    """
    Map matched keywords (from classifier) to COPE retraction categories.

    Parameters
    ----------
    matched_keywords : list[str]
        From ClassificationResult["matched_keywords"].
        May be empty.
    classification : str
        "Bad" / "Good" / "Neutral" — used as fallback when no keywords match.
    reason_text : str
        Raw retraction reason — used as secondary scan if keywords list empty.

    Returns
    -------
    dict:
        primary_cope        : str   — highest-priority COPE category
        all_cope_categories : list  — all matched categories (deduplicated)
        cope_confidence     : str   — "HIGH" / "MEDIUM" / "LOW"
        cope_keyword_hits   : list  — which keywords triggered COPE mapping
        cope_note           : str   — human-readable explanation
    """
    # Normalise inputs
    if not isinstance(matched_keywords, list):
        matched_keywords = []

    classification_upper = str(classification).upper()

    # Build search corpus: matched keywords + optional raw reason scan
    search_terms: list[str] = [kw.lower() for kw in matched_keywords if kw]

    # If no matched keywords, try scanning raw reason text directly
    if not search_terms and reason_text:
        # Tokenise reason into phrases for secondary scan
        search_terms = [reason_text.lower()]

    # ── Scan each search term against KEYWORD_TO_COPE ──
    matched_categories: list[str] = []
    cope_keyword_hits:  list[str] = []

    for term in search_terms:
        for keyword, category in KEYWORD_TO_COPE:
            if keyword in term:
                if category not in matched_categories:
                    matched_categories.append(category)
                cope_keyword_hits.append(f"{term!r} → {category}")

    # Deduplicate keyword hits
    seen_hits: set[str] = set()
    unique_hits: list[str] = []
    for hit in cope_keyword_hits:
        if hit not in seen_hits:
            unique_hits.append(hit)
            seen_hits.add(hit)
    cope_keyword_hits = unique_hits

    # ── Determine primary COPE category ──
    if matched_categories:
        # Sort by priority (lowest index = highest priority)
        sorted_cats = sorted(
            set(matched_categories),
            key=lambda c: _PRIORITY.get(c, 99),
        )
        primary_cope        = sorted_cats[0]
        all_cope_categories = sorted_cats
        cope_confidence     = "HIGH" if len(matched_categories) == 1 else "MEDIUM"
        cope_note = (
            f"Mapped via keyword match to: "
            f"{', '.join(all_cope_categories)}. "
            f"Primary: {primary_cope}."
        )

    else:
        # No keyword match — fall back to classification
        primary_cope = _CLASSIFICATION_FALLBACK.get(
            classification_upper, "Unclassified"
        )
        all_cope_categories = [primary_cope]
        cope_confidence     = "LOW"
        cope_note = (
            f"No keyword-to-COPE match found. "
            f"Fallback from classification='{classification}' "
            f"→ '{primary_cope}'."
        )

    return {
        "primary_cope":        primary_cope,
        "all_cope_categories": all_cope_categories,
        "cope_confidence":     cope_confidence,
        "cope_keyword_hits":   cope_keyword_hits,
        "cope_note":           cope_note,
    }


# ---------------------------------------------------------------------------
# SECTION 5 — Single Record Entry Point
# ---------------------------------------------------------------------------

def map_cope_record(record: dict) -> dict:
    """
    Apply COPE mapping to a single summary record dict.

    Reads from record:
      - matched_keywords   (list, from classifier)
      - classification     (str)
      - retraction_reason_raw (str, fallback scan)

    Returns
    -------
    dict : COPE mapping result (5 fields)
    """
    keywords       = record.get("matched_keywords") or []
    classification = record.get("classification") or "Neutral"
    reason         = record.get("retraction_reason_raw") or ""

    return map_to_cope(keywords, classification, reason)


# ---------------------------------------------------------------------------
# SECTION 6 — DataFrame Entry Point
# ---------------------------------------------------------------------------

def map_cope_dataframe(df):
    """
    Apply COPE mapping to every row of df_summaries.

    Expects columns (at minimum):
      - matched_keywords     (list stored per cell)
      - classification
      - retraction_reason_raw

    Adds / overwrites columns:
      - primary_cope
      - all_cope_categories
      - cope_confidence
      - cope_keyword_hits
      - cope_note

    Parameters
    ----------
    df : pd.DataFrame

    Returns
    -------
    pd.DataFrame : same df with COPE columns filled
    """
    import pandas as pd

    results = []
    for _, row in df.iterrows():
        record = row.to_dict()
        result = map_cope_record(record)
        results.append(result)

    result_df = pd.DataFrame(results)

    output_cols = [
        "primary_cope",
        "all_cope_categories",
        "cope_confidence",
        "cope_keyword_hits",
        "cope_note",
    ]

    for col in output_cols:
        if col in result_df.columns:
            df[col] = result_df[col].values

    return df