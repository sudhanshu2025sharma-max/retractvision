"""
processing/review_queue_builder.py
Step 25: Classification Review Queue Builder

Filters Neutral-classified papers from df_summaries,
assigns review priority, sorts by urgency, and saves
to data/processed/review_queue.csv.

Public API:
  build_review_queue(df_summaries)  → pd.DataFrame
  save_review_queue(df_queue)       → Path written
  load_review_queue()               → pd.DataFrame or None
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

import pandas as pd

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# SECTION 1 — Constants
# ---------------------------------------------------------------------------

REVIEW_QUEUE_PATH = Path("data/processed/review_queue.csv")

# Priority ordering for sort (lower number = higher urgency)
_PRIORITY_ORDER: dict[str, int] = {
    "High":   0,
    "Medium": 1,
    "Low":    2,
}

# Confidence ordering for sort (lower number = review more urgently)
_CONFIDENCE_ORDER: dict[str, int] = {
    "LOW":    0,
    "MEDIUM": 1,
    "HIGH":   2,
}

# Columns to carry into the review queue (subset of df_summaries)
QUEUE_COLUMNS: list[str] = [
    "record_id",
    "doi_original",
    "title",
    "authors_display",
    "pub_year",
    "retraction_year",
    "subject",
    "retraction_reason_raw",
    "classification",
    "confidence",
    "primary_cope",
    "cope_confidence",
    "trend_code",
    "trend_label",
    "concern_flag",
    "total_citations",
    "pre_total",
    "post_total",
    "fwci",
    "matched_keywords",
    "mixed_signal_flag",
    "classification_note",
    "abstract_available",
    "final_source",
    "hypothesis_text",
    "data_sources_used",
    "api_fetch_status",
    # Queue-specific columns added by this module
    "review_status",
    "review_priority",
    "review_priority_sort",
    "confidence_sort",
]


# ---------------------------------------------------------------------------
# SECTION 2 — Priority Assignment
# ---------------------------------------------------------------------------

def _assign_priority(row: pd.Series) -> str:
    """
    Assign review priority to a single row.

    Rules (checked in order):
      High   → concern_flag is True
      Medium → total_citations > 5
      Low    → all others
    """
    concern = bool(row.get("concern_flag", False))
    citations = _safe_int(row.get("total_citations", 0))

    if concern:
        return "High"
    if citations > 5:
        return "Medium"
    return "Low"


def _safe_int(value, fallback: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return fallback


def _confidence_sort_key(confidence: str) -> int:
    """Map confidence string to sort integer (LOW=0 first)."""
    return _CONFIDENCE_ORDER.get(str(confidence).upper(), 99)


# ---------------------------------------------------------------------------
# SECTION 3 — Core Queue Builder
# ---------------------------------------------------------------------------

def build_review_queue(df_summaries: pd.DataFrame) -> pd.DataFrame:
    """
    Build the human review queue from df_summaries.

    Filters:
      - classification == "Neutral"

    Adds columns:
      - review_status        : "Pending" (all start here)
      - review_priority      : "High" / "Medium" / "Low"
      - review_priority_sort : int for sorting (0=High, 1=Medium, 2=Low)
      - confidence_sort      : int for sorting (0=LOW confidence first)

    Sort order:
      1. review_priority_sort ASC  (High first)
      2. total_citations DESC      (most cited first within tier)
      3. confidence_sort ASC       (least confident first)

    Parameters
    ----------
    df_summaries : pd.DataFrame
        The full 45-field summary DataFrame from pipeline_runner.

    Returns
    -------
    pd.DataFrame : review queue (Neutral papers only, sorted)
                   Empty DataFrame if no Neutral papers found.
    """
    if df_summaries is None or df_summaries.empty:
        logger.warning("build_review_queue: empty or None df_summaries")
        return pd.DataFrame(columns=QUEUE_COLUMNS)

    # ── Filter Neutral papers ──
    if "classification" not in df_summaries.columns:
        logger.warning("build_review_queue: 'classification' column missing")
        return pd.DataFrame(columns=QUEUE_COLUMNS)

    df_neutral = df_summaries[
        df_summaries["classification"].str.upper() == "NEUTRAL"
    ].copy()

    if df_neutral.empty:
        logger.info("build_review_queue: no Neutral papers found")
        return pd.DataFrame(columns=QUEUE_COLUMNS)

    # ── Add review columns ──
    df_neutral["review_status"] = "Pending"

    df_neutral["review_priority"] = df_neutral.apply(
        _assign_priority, axis=1
    )

    df_neutral["review_priority_sort"] = df_neutral["review_priority"].map(
        _PRIORITY_ORDER
    ).fillna(2).astype(int)

    df_neutral["confidence_sort"] = df_neutral.get(
        "confidence", pd.Series(["LOW"] * len(df_neutral))
    ).apply(_confidence_sort_key)

    # Ensure total_citations is numeric for sort
    if "total_citations" in df_neutral.columns:
        df_neutral["total_citations"] = pd.to_numeric(
            df_neutral["total_citations"], errors="coerce"
        ).fillna(0)
    else:
        df_neutral["total_citations"] = 0

    # ── Sort: priority ASC, citations DESC, confidence ASC ──
    df_neutral = df_neutral.sort_values(
        by=["review_priority_sort", "total_citations", "confidence_sort"],
        ascending=[True, False, True],
    ).reset_index(drop=True)

    # ── Select only columns that exist ──
    available_cols = [c for c in QUEUE_COLUMNS if c in df_neutral.columns]
    df_queue = df_neutral[available_cols].copy()

    logger.info(
        "build_review_queue: %d papers queued for review "
        "(High=%d, Medium=%d, Low=%d)",
        len(df_queue),
        (df_queue["review_priority"] == "High").sum(),
        (df_queue["review_priority"] == "Medium").sum(),
        (df_queue["review_priority"] == "Low").sum(),
    )

    return df_queue


# ---------------------------------------------------------------------------
# SECTION 4 — Save / Load
# ---------------------------------------------------------------------------

def save_review_queue(df_queue: pd.DataFrame) -> Optional[Path]:
    """
    Save review queue to data/processed/review_queue.csv.

    Returns
    -------
    Path  : path written, or
    None  : if save failed or queue is empty
    """
    if df_queue is None or df_queue.empty:
        logger.info("save_review_queue: nothing to save (empty queue)")
        return None

    try:
        REVIEW_QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
        df_queue.to_csv(REVIEW_QUEUE_PATH, index=False, encoding="utf-8-sig")
        logger.info(
            "save_review_queue: saved %d rows to %s",
            len(df_queue), REVIEW_QUEUE_PATH
        )
        return REVIEW_QUEUE_PATH

    except Exception as exc:
        logger.error("save_review_queue: failed — %s", exc)
        return None


def load_review_queue() -> Optional[pd.DataFrame]:
    """
    Load review queue from data/processed/review_queue.csv.

    Returns
    -------
    pd.DataFrame : loaded queue, or
    None         : if file does not exist or load failed
    """
    if not REVIEW_QUEUE_PATH.exists():
        logger.info("load_review_queue: file not found at %s", REVIEW_QUEUE_PATH)
        return None

    try:
        df = pd.read_csv(REVIEW_QUEUE_PATH, encoding="utf-8-sig")
        logger.info(
            "load_review_queue: loaded %d rows from %s",
            len(df), REVIEW_QUEUE_PATH
        )
        return df

    except Exception as exc:
        logger.error("load_review_queue: failed — %s", exc)
        return None


# ---------------------------------------------------------------------------
# SECTION 5 — Queue Summary Stats
# ---------------------------------------------------------------------------

def queue_summary(df_queue: pd.DataFrame) -> dict:
    """
    Return summary statistics for the review queue.

    Parameters
    ----------
    df_queue : pd.DataFrame  (output of build_review_queue)

    Returns
    -------
    dict:
        total          : int
        high_priority  : int
        medium_priority: int
        low_priority   : int
        pending        : int
        completed      : int  (review_status == "Reviewed")
    """
    if df_queue is None or df_queue.empty:
        return {
            "total": 0, "high_priority": 0,
            "medium_priority": 0, "low_priority": 0,
            "pending": 0, "completed": 0,
        }

    priority_col = df_queue.get("review_priority", pd.Series(dtype=str))
    status_col   = df_queue.get("review_status",   pd.Series(dtype=str))

    return {
        "total":           len(df_queue),
        "high_priority":   int((priority_col == "High").sum()),
        "medium_priority": int((priority_col == "Medium").sum()),
        "low_priority":    int((priority_col == "Low").sum()),
        "pending":         int((status_col == "Pending").sum()),
        "completed":       int((status_col == "Reviewed").sum()),
    }