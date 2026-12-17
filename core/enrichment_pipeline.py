# core/enrichment_pipeline.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — Post-API Enrichment Pipeline
#
# Takes df_processed (which has raw api_* columns from batch_processor)
# and runs Steps 16 → 17 → 18 on every row:
#
#   api_counts_by_year + api_publication_year + api_retraction_year
#       → reconstruct_timeline()  → TimelineResult
#       → calculate_metrics()     → MetricsResult
#       → classify_trend()        → TrendResult
#
# Adds these columns to the DataFrame:
#   timeline_full          : dict {year: count}
#   timeline_pre           : dict {year: count}
#   timeline_post          : dict {year: count}
#   timeline_completeness  : str  FULL/PARTIAL/SPARSE
#   metric_pre_total       : int
#   metric_post_total      : int
#   metric_total_citations : int
#   metric_pre_velocity    : float | None
#   metric_post_velocity   : float | None
#   metric_velocity_change : float | None
#   metric_peak_year       : int | None
#   metric_peak_count      : int
#   metric_years_to_peak   : int | None
#   metric_is_burst        : bool
#   metric_is_stagnated    : bool
#   metric_gap_years       : int | None
#   metric_active_years    : list[int]
#   trend_code             : str  (TrendCode value)
#   trend_label            : str
#   trend_colour           : str  (#hex)
#   concern_flag           : bool
#
# Public API
# ──────────
#   run_enrichment_pipeline(df, progress_cb=None) → df_enriched
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import logging
from datetime import datetime
from typing   import Callable, Optional

import pandas as pd

from processing.timeline_builder   import reconstruct_timeline
from processing.metrics_calculator import calculate_metrics, classify_trend

logger = logging.getLogger("RetractVision.EnrichmentPipeline")

# ─────────────────────────────────────────────────────────────────────────────
# Column names written by this pipeline
# ─────────────────────────────────────────────────────────────────────────────

PIPELINE_COLUMNS: list[str] = [
    # Timeline
    "timeline_full",
    "timeline_pre",
    "timeline_post",
    "timeline_completeness",
    "timeline_note",
    # Metrics
    "metric_pre_total",
    "metric_post_total",
    "metric_total_citations",
    "metric_pre_velocity",
    "metric_post_velocity",
    "metric_velocity_change",
    "metric_peak_year",
    "metric_peak_count",
    "metric_years_to_peak",
    "metric_is_burst",
    "metric_is_stagnated",
    "metric_gap_years",
    "metric_active_years",
    # Trend
    "trend_code",
    "trend_label",
    "trend_colour",
    "concern_flag",
    "trend_note",
]

_CURRENT_YEAR: int = datetime.now().year


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _safe_int(val) -> Optional[int]:
    """Convert a value to int, returning None for NaN/None/invalid."""
    if val is None:
        return None
    try:
        import math
        if isinstance(val, float) and math.isnan(val):
            return None
        return int(val)
    except (ValueError, TypeError):
        return None


def _safe_list(val) -> list:
    """
    Ensure counts_by_year is a list.
    Handles: None, [], list-of-dicts (real OpenAlex shape).
    """
    if val is None:
        return []
    if isinstance(val, list):
        return val
    return []


def _process_row(row: pd.Series) -> dict:
    """
    Run the full Steps 16→17→18 pipeline for one DataFrame row.

    Prioritizes human-curated Retraction Watch CSV years (`PublicationYear`,
    `RetractionYear`) over external API years so proceedings container-volume
    dates do not overwrite true retraction dates.

    Reads:  PublicationYear, RetractionYear, api_counts_by_year,
            api_publication_year, api_retraction_year, api_fwci
    Returns: dict of PIPELINE_COLUMNS values
    """
    out: dict = {col: None for col in PIPELINE_COLUMNS}

    # ── Extract inputs ────────────────────────────────────────────────────────
    counts_by_year  = _safe_list(row.get("api_counts_by_year"))
    pub_year        = _safe_int(row.get("PublicationYear")) or _safe_int(row.get("api_publication_year"))
    retraction_year = _safe_int(row.get("RetractionYear"))  or _safe_int(row.get("api_retraction_year"))
    fwci_raw        = row.get("api_fwci")
    fwci            = float(fwci_raw) if fwci_raw is not None else None

    # ── Step 16: reconstruct_timeline() ──────────────────────────────────────
    try:
        timeline = reconstruct_timeline(
            counts_by_year  = counts_by_year,
            pub_year        = pub_year,
            retraction_year = retraction_year,
            current_year    = _CURRENT_YEAR,
        )
    except ValueError as exc:
        # retraction_year > current_year or similar — log and use empty
        logger.warning(
            "[EnrichmentPipeline] Timeline error: %s  "
            "pub=%s  ret=%s",
            exc, pub_year, retraction_year,
        )
        from processing.timeline_builder import TimelineResult
        timeline = TimelineResult(
            reconstruction_note=f"Error: {exc}",
            pub_year=pub_year,
            retraction_year=retraction_year,
            current_year=_CURRENT_YEAR,
        )

    out["timeline_full"]         = timeline.full_timeline
    out["timeline_pre"]          = timeline.pre_retraction
    out["timeline_post"]         = timeline.post_retraction
    out["timeline_completeness"] = timeline.data_completeness.value
    out["timeline_note"]         = timeline.reconstruction_note

    # ── Step 17: calculate_metrics() ─────────────────────────────────────────
    try:
        metrics = calculate_metrics(timeline, fwci=fwci)
    except Exception as exc:
        logger.error("[EnrichmentPipeline] Metrics error: %s", exc)
        from processing.metrics_calculator import MetricsResult
        metrics = MetricsResult()

    out["metric_pre_total"]       = metrics.pre_total
    out["metric_post_total"]      = metrics.post_total
    out["metric_total_citations"] = metrics.total_citations
    out["metric_pre_velocity"]    = metrics.pre_velocity
    out["metric_post_velocity"]   = metrics.post_velocity
    out["metric_velocity_change"] = metrics.velocity_change_pct
    out["metric_peak_year"]       = metrics.peak_year
    out["metric_peak_count"]      = metrics.peak_count
    out["metric_years_to_peak"]   = metrics.years_to_peak
    out["metric_is_burst"]        = metrics.is_burst_pattern
    out["metric_is_stagnated"]    = metrics.is_stagnated_post
    out["metric_gap_years"]       = metrics.gap_years
    out["metric_active_years"]    = metrics.active_citation_years

    # ── Step 18: classify_trend() ─────────────────────────────────────────────
    try:
        trend = classify_trend(metrics)
    except Exception as exc:
        logger.error("[EnrichmentPipeline] Trend error: %s", exc)
        from processing.metrics_calculator import TrendResult, TrendCode
        trend = TrendResult()

    out["trend_code"]    = trend.trend_code.value
    out["trend_label"]   = trend.trend_label
    out["trend_colour"]  = trend.trend_colour
    out["concern_flag"]  = trend.concern_flag
    out["trend_note"]    = trend.classification_note

    return out


# ─────────────────────────────────────────────────────────────────────────────
# Public function
# ─────────────────────────────────────────────────────────────────────────────

def run_enrichment_pipeline(
    df          : pd.DataFrame,
    progress_cb : Optional[Callable[[int, int], None]] = None,
) -> pd.DataFrame:
    """
    Run the full Steps 16→17→18 pipeline on every row of df.

    Parameters
    ──────────
    df          : DataFrame that already has api_* columns
                  (output of core.batch_processor.process_batch)
    progress_cb : optional callable(current, total) for progress bar

    Returns
    ───────
    pd.DataFrame — original df with PIPELINE_COLUMNS appended.
    Existing PIPELINE_COLUMNS are overwritten (safe to re-run).
    """
    if df is None or df.empty:
        logger.warning("[EnrichmentPipeline] Empty DataFrame — nothing to do.")
        return df

    # Check that the required api_* columns exist
    required = ["api_counts_by_year", "api_publication_year"]
    missing  = [c for c in required if c not in df.columns]
    if missing:
        logger.error(
            "[EnrichmentPipeline] Missing required columns: %s  "
            "Run batch_processor first.",
            missing,
        )
        raise ValueError(
            f"DataFrame is missing API columns: {missing}. "
            "Run core.batch_processor.process_batch() first."
        )

    total        = len(df)
    pipeline_rows: list[dict] = []

    logger.info("[EnrichmentPipeline] Starting  total=%d", total)

    for i, (_, row) in enumerate(df.iterrows(), start=1):
        row_result = _process_row(row)
        pipeline_rows.append(row_result)

        if progress_cb:
            progress_cb(i, total)

    # ── Drop any existing pipeline columns before concat ──────────────────────
    existing_pipeline_cols = [
        c for c in PIPELINE_COLUMNS if c in df.columns
    ]
    df_base    = df.drop(columns=existing_pipeline_cols)
    df_pipeline = pd.DataFrame(pipeline_rows, index=df_base.index)

    df_out = pd.concat(
        [df_base.reset_index(drop=True),
         df_pipeline.reset_index(drop=True)],
        axis=1,
    )

    logger.info(
        "[EnrichmentPipeline] ✓ Complete  "
        "rows=%d  new_cols=%d",
        len(df_out), len(PIPELINE_COLUMNS),
    )

    return df_out