"""
processing/review_engine.py
Step 26: Human Review Decision Engine

Manages human override decisions for Neutral-classified papers.
Applies decisions back to df_summaries and persists to CSV.

Public API:
  apply_override(df_summaries, record_id, decision, note)  → df_summaries
  save_decisions(decisions_dict)                           → Path
  load_decisions()                                         → dict
  get_review_stats(df_summaries)                           → dict
  apply_all_saved_decisions(df_summaries)                  → df_summaries
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# SECTION 1 — Constants
# ---------------------------------------------------------------------------

DECISIONS_PATH   = Path("data/processed/review_decisions.json")
RESULTS_PATH     = Path("data/processed/results.csv")
REVIEW_QUEUE_PATH = Path("data/processed/review_queue.csv")

VALID_DECISIONS = {"Bad", "Good", "Neutral"}

HUMAN_REVIEW_STATUSES = {
    "Pending":   "Not yet reviewed",
    "Reviewed":  "Human decision applied",
    "Skipped":   "Reviewer chose to skip",
    "Flagged":   "Needs second opinion",
}


# ---------------------------------------------------------------------------
# SECTION 2 — Decision Application
# ---------------------------------------------------------------------------

def apply_override(
    df_summaries: pd.DataFrame,
    record_id: str,
    decision: str,
    reviewer_note: str = "",
) -> pd.DataFrame:
    """
    Apply a human review decision to a single paper in df_summaries.

    Updates columns:
      - classification        → decision ("Bad"/"Good"/"Neutral")
      - human_review_status   → "Reviewed"
      - classification_note   → appended with reviewer note + timestamp
      - final_source          → "human_review"

    Parameters
    ----------
    df_summaries : pd.DataFrame
    record_id    : str   — must match a value in df_summaries["record_id"]
    decision     : str   — "Bad" / "Good" / "Neutral"
    reviewer_note: str   — optional free-text note from reviewer

    Returns
    -------
    pd.DataFrame : updated df_summaries
    """
    if decision not in VALID_DECISIONS:
        raise ValueError(
            f"Invalid decision '{decision}'. "
            f"Must be one of: {VALID_DECISIONS}"
        )

    if "record_id" not in df_summaries.columns:
        raise KeyError("df_summaries must have a 'record_id' column")

    mask = df_summaries["record_id"].astype(str).str.strip() == str(record_id).strip()
    if not mask.any():
        logger.warning("apply_override: record_id '%s' not found", record_id)
        return df_summaries

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    note_suffix = (
        f" [Human review {timestamp}: {decision}"
        + (f" — {reviewer_note}" if reviewer_note.strip() else "")
        + "]"
    )

    # Ensure columns exist
    for col, default in [
        ("human_review_status", "Pending"),
        ("final_source",        "keyword_match"),
        ("classification_note", ""),
    ]:
        if col not in df_summaries.columns:
            df_summaries[col] = default

    df_summaries.loc[mask, "classification"]      = decision
    df_summaries.loc[mask, "human_review_status"] = "Reviewed"
    df_summaries.loc[mask, "final_source"]        = "human_review"
    df_summaries.loc[mask, "classification_note"] = (
        df_summaries.loc[mask, "classification_note"].fillna("").astype(str)
        + note_suffix
    )

    logger.info(
        "apply_override: record_id='%s' → '%s' (%s)",
        record_id, decision, timestamp
    )
    return df_summaries


def apply_skip(
    df_summaries: pd.DataFrame,
    record_id: str,
) -> pd.DataFrame:
    """Mark a paper as Skipped without changing its classification."""
    if "record_id" not in df_summaries.columns:
        return df_summaries

    mask = df_summaries["record_id"].astype(str).str.strip() == str(record_id).strip()
    if not mask.any():
        return df_summaries

    if "human_review_status" not in df_summaries.columns:
        df_summaries["human_review_status"] = "Pending"

    df_summaries.loc[mask, "human_review_status"] = "Skipped"
    return df_summaries


def apply_flag(
    df_summaries: pd.DataFrame,
    record_id: str,
    note: str = "",
) -> pd.DataFrame:
    """Mark a paper as needing a second opinion."""
    if "record_id" not in df_summaries.columns:
        return df_summaries

    mask = df_summaries["record_id"].astype(str).str.strip() == str(record_id).strip()
    if not mask.any():
        return df_summaries

    for col, default in [
        ("human_review_status", "Pending"),
        ("classification_note", ""),
    ]:
        if col not in df_summaries.columns:
            df_summaries[col] = default

    df_summaries.loc[mask, "human_review_status"] = "Flagged"
    if note:
        df_summaries.loc[mask, "classification_note"] = (
            df_summaries.loc[mask, "classification_note"].fillna("").astype(str)
            + f" [Flagged for second opinion: {note}]"
        )
    return df_summaries


# ---------------------------------------------------------------------------
# SECTION 3 — Persistence
# ---------------------------------------------------------------------------

def save_decisions(decisions: dict) -> Optional[Path]:
    """
    Save review decisions dict to JSON.

    Format:
    {
      "R001": {
        "decision": "Bad",
        "note": "Clear fabrication",
        "timestamp": "2024-01-15 14:32"
      },
      ...
    }
    """
    try:
        DECISIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(DECISIONS_PATH, "w", encoding="utf-8") as f:
            json.dump(decisions, f, indent=2, ensure_ascii=False)
        logger.info(
            "save_decisions: saved %d decisions to %s",
            len(decisions), DECISIONS_PATH
        )
        return DECISIONS_PATH
    except Exception as exc:
        logger.error("save_decisions: failed — %s", exc)
        return None


def load_decisions() -> dict:
    """
    Load review decisions from JSON.
    Returns empty dict if file missing or corrupt.
    """
    if not DECISIONS_PATH.exists():
        return {}
    try:
        with open(DECISIONS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        logger.info(
            "load_decisions: loaded %d decisions from %s",
            len(data), DECISIONS_PATH
        )
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logger.error("load_decisions: failed — %s", exc)
        return {}


def save_results(df_summaries: pd.DataFrame) -> Optional[Path]:
    """Persist updated df_summaries back to results.csv."""
    try:
        RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        df_summaries.to_csv(RESULTS_PATH, index=False, encoding="utf-8-sig")
        logger.info("save_results: saved %d rows", len(df_summaries))
        return RESULTS_PATH
    except Exception as exc:
        logger.error("save_results: failed — %s", exc)
        return None


# ---------------------------------------------------------------------------
# SECTION 4 — Bulk Decision Restore
# ---------------------------------------------------------------------------

def apply_all_saved_decisions(df_summaries: pd.DataFrame) -> pd.DataFrame:
    """
    Re-apply all saved decisions from JSON to df_summaries.
    Called on app startup to restore previous session decisions.
    """
    decisions = load_decisions()
    if not decisions:
        return df_summaries

    for record_id, entry in decisions.items():
        decision = entry.get("decision", "")
        note     = entry.get("note", "")
        if decision in VALID_DECISIONS:
            df_summaries = apply_override(
                df_summaries, record_id, decision, note
            )

    logger.info(
        "apply_all_saved_decisions: applied %d decisions", len(decisions)
    )
    return df_summaries


# ---------------------------------------------------------------------------
# SECTION 5 — Stats
# ---------------------------------------------------------------------------

def get_review_stats(df_summaries: pd.DataFrame) -> dict:
    """
    Return review progress statistics.

    Returns
    -------
    dict:
        total_papers       : int
        total_neutral      : int
        reviewed           : int
        skipped            : int
        flagged            : int
        pending            : int
        pct_complete       : float  (0-100)
    """
# processing/review_engine.py — replace get_review_stats() only
    if df_summaries is None or df_summaries.empty:
        return {
            "total_papers": 0, "total_neutral": 0,
            "reviewed": 0, "skipped": 0,
            "flagged": 0, "pending": 0, "pct_complete": 0.0,
        }

    total = len(df_summaries)

    if "human_review_status" in df_summaries.columns:
        status_col = df_summaries["human_review_status"].fillna("Pending")
    else:
        status_col = pd.Series(["Pending"] * total, index=df_summaries.index)

    if "classification" in df_summaries.columns:
        class_col = df_summaries["classification"].fillna("Neutral")
    else:
        class_col = pd.Series(["Neutral"] * total, index=df_summaries.index)

    reviewed = int((status_col == "Reviewed").sum())
    skipped  = int((status_col == "Skipped").sum())
    flagged  = int((status_col == "Flagged").sum())

    # Pending = classification is Neutral AND not yet actioned
    is_neutral = class_col == "Neutral"
    is_pending = status_col == "Pending"
    pending    = int((is_neutral & is_pending).sum())   # ← fixed: both Series, & is correct

    # Total neutral = currently Neutral + already reviewed ones
    total_neutral = int((is_neutral | status_col.isin(["Reviewed","Skipped","Flagged"])).sum())

    pct = (reviewed + skipped) / total_neutral * 100 if total_neutral > 0 else 0.0

    return {
        "total_papers":  total,
        "total_neutral": total_neutral,
        "reviewed":      reviewed,
        "skipped":       skipped,
        "flagged":       flagged,
        "pending":       pending,
        "pct_complete":  round(pct, 1),
    }