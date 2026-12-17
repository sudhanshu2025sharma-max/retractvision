# processing/pipeline_runner.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — Full Processing Pipeline Orchestrator
#
#   Stage 1 → core.batch_processor.process_batch()
#               CSV df  →  df with api_* columns
#   Stage 2 → core.enrichment_pipeline.run_enrichment_pipeline()
#               api_* columns  →  timeline_* / metric_* / trend_* columns
#   Stage 3 → Summary Building + Classification + Hypothesis + COPE + Review Queue
#               all flat columns  →  df_summaries (SUMMARY_KEYS schema)
#   Stage 4 → Save Results (optional)
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime    import datetime
from enum        import Enum
from pathlib     import Path
from typing      import Callable, Optional

import pandas as pd

logger = logging.getLogger("RetractVision.PipelineRunner")


# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

RESULTS_DIR  : Path = Path("data") / "processed"
RESULTS_FILE : Path = RESULTS_DIR  / "results.csv"
REVIEW_QUEUE_DIR : Path = Path("data") / "processed"


# ─────────────────────────────────────────────────────────────────────────────
# Enums & dataclasses
# ─────────────────────────────────────────────────────────────────────────────

class StageStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    DONE    = "DONE"
    FAILED  = "FAILED"
    SKIPPED = "SKIPPED"


@dataclass
class StageResult:
    """Stats for one pipeline stage."""
    name        : str
    status      : StageStatus = StageStatus.PENDING
    rows_in     : int         = 0
    rows_out    : int         = 0
    elapsed_sec : float       = 0.0
    error       : str         = ""
    detail      : str         = ""


@dataclass
class PipelineRunResult:
    """
    Complete output of run_full_pipeline().

    Attributes
    ──────────
    success          : True if every stage completed without fatal error.
    df_enriched      : Output of Stage 1 (api_* columns added).
    df_processed     : Output of Stage 2 (metric_*/timeline_*/trend_* added).
    df_summaries     : Output of Stage 3 (SUMMARY_KEYS schema + classification).
    df_review_queue  : Papers flagged for manual review (Stage 3 sub-step).
    stages           : List of StageResult, one per stage, in order.
    total_elapsed    : Wall-clock time for the whole run (seconds).
    results_path     : Path where results.csv was saved (None if save failed).
    """
    success          : bool                    = False
    df_enriched      : Optional[pd.DataFrame]  = None
    df_processed     : Optional[pd.DataFrame]  = None
    df_summaries     : Optional[pd.DataFrame]  = None
    df_review_queue  : Optional[pd.DataFrame]  = None
    stages           : list[StageResult]       = field(default_factory=list)
    total_elapsed    : float                   = 0.0
    results_path     : Optional[Path]          = None

    def stage(self, name: str) -> Optional[StageResult]:
        """Return the StageResult for *name*, or None."""
        return next((s for s in self.stages if s.name == name), None)

    def summary_lines(self) -> list[str]:
        """Human-readable bullet lines for Streamlit display."""
        icons = {
            StageStatus.DONE   : "✅",
            StageStatus.FAILED : "❌",
            StageStatus.SKIPPED: "⏭️",
            StageStatus.RUNNING: "⏳",
            StageStatus.PENDING: "⬜",
        }
        lines = []
        for s in self.stages:
            icon  = icons.get(s.status, "❓")
            extra = f" — {s.detail}" if s.detail else ""
            lines.append(
                f"{icon} **{s.name}**  "
                f"({s.rows_out:,} rows · {s.elapsed_sec:.1f}s)"
                f"{extra}"
            )
        return lines


# ─────────────────────────────────────────────────────────────────────────────
# Callbacks & options
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class PipelineCallbacks:
    """
    Optional hooks called during pipeline execution.

    on_stage_start(stage_name)            → UI can update header
    on_stage_done(StageResult)            → UI can update checkmark
    on_api_progress(current, total, doi)  → Drives API progress bar
    on_enrich_progress(current, total)    → Drives enrichment progress bar
    """
    on_stage_start    : Optional[Callable[[str], None]]           = None
    on_stage_done     : Optional[Callable[[StageResult], None]]   = None
    on_api_progress   : Optional[Callable[[int, int, str], None]] = None
    on_enrich_progress: Optional[Callable[[int, int], None]]      = None


@dataclass
class PipelineOptions:
    """
    Tunable parameters for run_full_pipeline().

    max_papers      : Cap API calls (0 = all papers).
    request_delay   : Seconds between successive API calls.
    skip_api        : If True, skip Stage 1 and use df_clean as df_enriched.
    save_results    : If True, write df_summaries to data/processed/results.csv.
    crossref_email  : Polite-pool email for Crossref.
    openalex_email  : Polite-pool email for OpenAlex.
    """
    max_papers     : int   = 0
    request_delay  : float = 0.1
    skip_api       : bool  = False
    save_results   : bool  = True
    crossref_email : str   = ""
    openalex_email : str   = ""


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _notify_start(cb: PipelineCallbacks, name: str) -> None:
    if cb.on_stage_start:
        try:
            cb.on_stage_start(name)
        except Exception:
            pass


def _notify_done(cb: PipelineCallbacks, sr: StageResult) -> None:
    if cb.on_stage_done:
        try:
            cb.on_stage_done(sr)
        except Exception:
            pass


def _api_columns_present(df: pd.DataFrame) -> bool:
    """Return True if the DataFrame already has api_* enrichment columns."""
    return any(c.startswith("api_") for c in df.columns)


def _pipeline_columns_present(df: pd.DataFrame) -> bool:
    """Return True if metric_*/timeline_*/trend_* columns already exist."""
    return any(
        c.startswith(("metric_", "timeline_", "trend_"))
        for c in df.columns
    )


def _save_results(df: pd.DataFrame) -> Optional[Path]:
    """
    Save df to data/processed/results.csv.
    Converts any dict/list columns to strings first.
    Returns the path on success, None on failure.
    """
    try:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)

        df_save = df.copy()
        for col in df_save.columns:
            if df_save[col].dtype == object:
                sample = df_save[col].dropna()
                if len(sample) > 0 and sample.map(lambda v: isinstance(v, (dict, list))).any():
                    df_save[col] = df_save[col].apply(
                        lambda v: str(v) if v is not None else ""
                    )

        df_save.to_csv(RESULTS_FILE, index=False, encoding="utf-8-sig")
        logger.info(
            "[PipelineRunner] Saved results  path=%s  rows=%d",
            RESULTS_FILE, len(df_save),
        )
        return RESULTS_FILE

    except PermissionError as exc:
        # e.g. Windows exclusive file lock while results.csv is open in Excel
        fallback_path = RESULTS_FILE.with_name(
            f"results_{datetime.now():%Y%m%d_%H%M%S}.csv"
        )
        try:
            df_save.to_csv(fallback_path, index=False, encoding="utf-8-sig")
            logger.warning(
                "[PipelineRunner] Primary results.csv locked (%s) — saved fallback %s",
                exc, fallback_path,
            )
            return fallback_path
        except Exception as fallback_exc:
            logger.error("[PipelineRunner] Fallback save failed: %s", fallback_exc)
            return None

    except Exception as exc:
        logger.error("[PipelineRunner] Save failed: %s", exc)
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Public function
# ─────────────────────────────────────────────────────────────────────────────

def run_full_pipeline(
    df_clean  : pd.DataFrame,
    callbacks : Optional[PipelineCallbacks] = None,
    options   : Optional[PipelineOptions]   = None,
) -> PipelineRunResult:
    """
    Run the complete RetractVision processing pipeline.

    Stage 1 — API Enrichment        (batch_processor)
    Stage 2 — Citation Processing   (enrichment_pipeline)
    Stage 3 — Summary + Classification + Hypothesis + COPE + Review Queue
    Stage 4 — Save Results          (optional CSV write)

    Never raises — all exceptions are caught and stored in StageResult.error.
    """
    cb  = callbacks or PipelineCallbacks()
    opt = options   or PipelineOptions()

    run         = PipelineRunResult()
    t_run_start = time.monotonic()

    logger.info(
        "[PipelineRunner] ▶ Starting full pipeline  "
        "rows=%d  skip_api=%s  max_papers=%d",
        len(df_clean) if df_clean is not None else 0,
        opt.skip_api,
        opt.max_papers,
    )

    # ── Guard: empty input ────────────────────────────────────────────────────
    if df_clean is None or df_clean.empty:
        run.stages.append(StageResult(
            name   = "Input Validation",
            status = StageStatus.FAILED,
            error  = "df_clean is empty or None.",
        ))
        logger.error("[PipelineRunner] Empty input — aborting.")
        return run

    # ─────────────────────────────────────────────────────────────────────────
    # STAGE 1 — API Enrichment
    # ─────────────────────────────────────────────────────────────────────────
    stage1 = StageResult(name="API Enrichment", rows_in=len(df_clean))
    run.stages.append(stage1)
    _notify_start(cb, stage1.name)

    already_enriched = _api_columns_present(df_clean)
    skip_stage1      = opt.skip_api or already_enriched

    if skip_stage1:
        stage1.status   = StageStatus.SKIPPED
        stage1.detail   = (
            "api_* columns already present — reusing existing data."
            if already_enriched else "skip_api=True"
        )
        stage1.rows_out = len(df_clean)
        run.df_enriched = df_clean
        logger.info("[PipelineRunner] Stage 1 SKIPPED  reason=%s", stage1.detail)
        _notify_done(cb, stage1)

    else:
        t1 = time.monotonic()
        try:
            from core.batch_processor import process_batch

            cap = opt.max_papers if opt.max_papers > 0 else None
            kwargs: dict = dict(
                df            = df_clean,
                progress_cb   = cb.on_api_progress,
                request_delay = opt.request_delay,
                max_papers    = cap,
            )
            if opt.crossref_email:
                kwargs["crossref_email"] = opt.crossref_email
            if opt.openalex_email:
                kwargs["openalex_email"] = opt.openalex_email

            batch_result    = process_batch(**kwargs)
            run.df_enriched = batch_result.df_enriched
            stage1.status   = StageStatus.DONE
            stage1.rows_out = len(run.df_enriched) if run.df_enriched is not None else 0
            stage1.detail   = (
                f"success={batch_result.success}  "
                f"cached={batch_result.cached}  "
                f"failed={batch_result.failed}  "
                f"skipped={batch_result.skipped}"
            )
            logger.info("[PipelineRunner] Stage 1 DONE  %s", stage1.detail)

        except Exception as exc:
            stage1.status = StageStatus.FAILED
            stage1.error  = str(exc)
            logger.error("[PipelineRunner] Stage 1 FAILED: %s", exc, exc_info=True)
            _notify_done(cb, stage1)
            run.total_elapsed = time.monotonic() - t_run_start
            return run

        stage1.elapsed_sec = time.monotonic() - t1
        _notify_done(cb, stage1)

    # ─────────────────────────────────────────────────────────────────────────
    # STAGE 2 — Citation Processing (Steps 16-18)
    # ─────────────────────────────────────────────────────────────────────────
    stage2 = StageResult(
        name    = "Citation Processing",
        rows_in = len(run.df_enriched),
    )
    run.stages.append(stage2)
    _notify_start(cb, stage2.name)

    already_processed = _pipeline_columns_present(run.df_enriched)

    if already_processed:
        stage2.status   = StageStatus.SKIPPED
        stage2.detail   = "metric_*/timeline_* columns already present."
        stage2.rows_out = len(run.df_enriched)
        run.df_processed = run.df_enriched
        logger.info("[PipelineRunner] Stage 2 SKIPPED")
        _notify_done(cb, stage2)

    else:
        t2 = time.monotonic()
        try:
            from core.enrichment_pipeline import run_enrichment_pipeline

            run.df_processed = run_enrichment_pipeline(
                df          = run.df_enriched,
                progress_cb = cb.on_enrich_progress,
            )
            stage2.status   = StageStatus.DONE
            stage2.rows_out = len(run.df_processed)
            stage2.detail   = (
                f"timelines + metrics + trends computed "
                f"for {stage2.rows_out:,} papers"
            )
            logger.info("[PipelineRunner] Stage 2 DONE  rows=%d", stage2.rows_out)

        except Exception as exc:
            stage2.status = StageStatus.FAILED
            stage2.error  = str(exc)
            logger.error("[PipelineRunner] Stage 2 FAILED: %s", exc, exc_info=True)
            _notify_done(cb, stage2)
            run.total_elapsed = time.monotonic() - t_run_start
            return run

        stage2.elapsed_sec = time.monotonic() - t2
        _notify_done(cb, stage2)

    # ─────────────────────────────────────────────────────────────────────────
    # STAGE 3 — Summary Building + Full Milestone 5 Classification Pipeline
    # ─────────────────────────────────────────────────────────────────────────
    stage3 = StageResult(
        name    = "Summary Building",
        rows_in = len(run.df_processed),
    )
    run.stages.append(stage3)
    _notify_start(cb, stage3.name)
    t3 = time.monotonic()

    try:
        # ── Step 19: Build summary DataFrame ─────────────────────────────────
        from processing.paper_summary_builder import build_summary_dataframe
        logger.info("[PipelineRunner] Stage 3 — building summaries…")
        run.df_summaries = build_summary_dataframe(run.df_processed)
        logger.info(
            "[PipelineRunner] Stage 3 — summaries built  rows=%d",
            len(run.df_summaries),
        )

        # ── Step 21/22: Classify retraction reason + abstract ─────────────────
        from processing.classifier import classify_dataframe
        logger.info("[PipelineRunner] Stage 3 — classifying retractions…")
        run.df_summaries = classify_dataframe(run.df_summaries)
        logger.info("[PipelineRunner] Stage 3 — classification done")

        # ── Step 23: Generate research hypotheses ─────────────────────────────
        try:
            from processing.hypothesis_generator import generate_hypothesis_dataframe
            logger.info("[PipelineRunner] Stage 3 — generating hypotheses…")
            run.df_summaries = generate_hypothesis_dataframe(run.df_summaries)
            logger.info("[PipelineRunner] Stage 3 — hypotheses done")
        except ImportError:
            logger.warning(
                "[PipelineRunner] hypothesis_generator not found — skipping."
            )
        except Exception as exc:
            # Non-fatal: log and continue
            logger.warning(
                "[PipelineRunner] hypothesis_generator failed (non-fatal): %s", exc
            )

        # ── Step 24: Map COPE flowcharts ──────────────────────────────────────
        try:
            from processing.cope_mapper import map_cope_dataframe
            logger.info("[PipelineRunner] Stage 3 — mapping COPE flowcharts…")
            run.df_summaries = map_cope_dataframe(run.df_summaries)
            logger.info("[PipelineRunner] Stage 3 — COPE mapping done")
        except ImportError:
            logger.warning(
                "[PipelineRunner] cope_mapper not found — skipping."
            )
        except Exception as exc:
            logger.warning(
                "[PipelineRunner] cope_mapper failed (non-fatal): %s", exc
            )

        # ── Step 25: Build + save review queue ───────────────────────────────
        try:
            from processing.review_queue_builder import (
                build_review_queue,
                save_review_queue,
            )
            logger.info("[PipelineRunner] Stage 3 — building review queue…")
            run.df_review_queue = build_review_queue(run.df_summaries)
            save_review_queue(run.df_review_queue)
            logger.info(
                "[PipelineRunner] Stage 3 — review queue built  rows=%d",
                len(run.df_review_queue),
            )
        except ImportError:
            logger.warning(
                "[PipelineRunner] review_queue_builder not found — skipping."
            )
        except Exception as exc:
            logger.warning(
                "[PipelineRunner] review_queue_builder failed (non-fatal): %s", exc
            )

        # ── Store in Streamlit session state (if running inside Streamlit) ────
        try:
            import streamlit as st
            st.session_state["df_summaries"]    = run.df_summaries
            st.session_state["df_review_queue"] = run.df_review_queue
        except Exception:
            pass  # Not running inside Streamlit — safe to ignore

        # ── Compute stage summary metrics ─────────────────────────────────────
        stage3.status   = StageStatus.DONE
        stage3.rows_out = len(run.df_summaries)

        concern_n = (
            int(run.df_summaries["concern_flag"].sum())
            if "concern_flag" in run.df_summaries.columns else 0
        )
        quality_n = (
            int(run.df_summaries["data_quality_flag"].sum())
            if "data_quality_flag" in run.df_summaries.columns else 0
        )
        bad_n = (
            int((run.df_summaries["classification"] == "Bad").sum())
            if "classification" in run.df_summaries.columns else 0
        )
        good_n = (
            int((run.df_summaries["classification"] == "Good").sum())
            if "classification" in run.df_summaries.columns else 0
        )
        neutral_n = (
            int((run.df_summaries["classification"] == "Neutral").sum())
            if "classification" in run.df_summaries.columns else 0
        )
        review_n = (
            len(run.df_review_queue)
            if run.df_review_queue is not None else 0
        )

        stage3.detail = (
            f"{stage3.rows_out:,} summaries · "
            f"bad={bad_n} · good={good_n} · neutral={neutral_n} · "
            f"concern={concern_n} · quality_flags={quality_n} · "
            f"review_queue={review_n}"
        )
        logger.info("[PipelineRunner] Stage 3 DONE  %s", stage3.detail)

    except Exception as exc:
        stage3.status = StageStatus.FAILED
        stage3.error  = str(exc)
        logger.error("[PipelineRunner] Stage 3 FAILED: %s", exc, exc_info=True)
        _notify_done(cb, stage3)
        run.total_elapsed = time.monotonic() - t_run_start
        return run

    stage3.elapsed_sec = time.monotonic() - t3
    _notify_done(cb, stage3)

    # ─────────────────────────────────────────────────────────────────────────
    # STAGE 4 — Save Results
    # ─────────────────────────────────────────────────────────────────────────
    stage4 = StageResult(
        name    = "Save Results",
        rows_in = len(run.df_summaries),
    )
    run.stages.append(stage4)
    _notify_start(cb, stage4.name)
    t4 = time.monotonic()

    if not opt.save_results:
        stage4.status   = StageStatus.SKIPPED
        stage4.detail   = "save_results=False"
        stage4.rows_out = len(run.df_summaries)
    else:
        saved_path = _save_results(run.df_summaries)
        if saved_path:
            run.results_path = saved_path
            stage4.status    = StageStatus.DONE
            stage4.rows_out  = len(run.df_summaries)
            if saved_path != RESULTS_FILE:
                stage4.detail = (
                    f"results.csv is locked (close Excel) — saved backup to {saved_path.name}"
                )
            else:
                stage4.detail = f"Saved to {saved_path}"
        else:
            stage4.status = StageStatus.FAILED
            stage4.error  = "CSV save failed — check logs."
            stage4.detail = "Non-fatal: pipeline data still available in memory."

    stage4.elapsed_sec = time.monotonic() - t4
    _notify_done(cb, stage4)

    # ─────────────────────────────────────────────────────────────────────────
    # Finalise
    # ─────────────────────────────────────────────────────────────────────────
    run.total_elapsed = time.monotonic() - t_run_start
    run.success       = all(
        s.status in (StageStatus.DONE, StageStatus.SKIPPED)
        for s in run.stages
    )

    logger.info(
        "[PipelineRunner] %s  elapsed=%.1fs  stages=%s",
        "✓ SUCCEEDED" if run.success else "✗ FAILED",
        run.total_elapsed,
        [f"{s.name}:{s.status.value}" for s in run.stages],
    )

    return run