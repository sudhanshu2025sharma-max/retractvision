# ui/pipeline_page.py — Clean, user-friendly rewrite
from __future__ import annotations

import logging
from typing import Optional

import pandas    as pd
import streamlit as st

from processing.pipeline_runner import (
    PipelineCallbacks,
    PipelineOptions,
    PipelineRunResult,
    StageResult,
    StageStatus,
    run_full_pipeline,
)

logger = logging.getLogger("RetractVision.UI.PipelinePage")

# Session-state keys
_SK_ENRICHED        = "df_enriched"
_SK_PROCESSED       = "df_processed"
_SK_SUMMARIES       = "df_summaries"
_SK_PIPELINE_RESULT = "pipeline_result"
_SK_PIPELINE_RAN    = "pipeline_ran"


def _init_keys() -> None:
    for key, default in [
        (_SK_ENRICHED,        None),
        (_SK_PROCESSED,       None),
        (_SK_SUMMARIES,       None),
        (_SK_PIPELINE_RESULT, None),
        (_SK_PIPELINE_RAN,    False),
    ]:
        if key not in st.session_state:
            st.session_state[key] = default


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _stage_icon(status: StageStatus) -> str:
    return {
        StageStatus.DONE   : "✅",
        StageStatus.FAILED : "❌",
        StageStatus.SKIPPED: "⏭️",
        StageStatus.RUNNING: "⏳",
        StageStatus.PENDING: "⬜",
    }.get(status, "❓")


def _friendly_stage_name(raw_name: str) -> str:
    """Convert internal stage names into plain English."""
    mapping = {
        "API Enrichment"      : "Looking up papers online",
        "Citation Processing" : "Calculating citation trends",
        "Summary Building"    : "Building summary report",
        "Save Results"        : "Saving results to file",
    }
    return mapping.get(raw_name, raw_name)


def _render_result_summary(result: PipelineRunResult) -> None:
    """Metrics + per-stage breakdown shown after the pipeline finishes."""

    st.divider()
    st.subheader("📊 What was found")

    if result.df_summaries is not None:
        df = result.df_summaries

        bad_n     = int((df["classification"] == "Bad").sum())     if "classification" in df.columns else 0
        good_n    = int((df["classification"] == "Good").sum())    if "classification" in df.columns else 0
        neutral_n = int((df["classification"] == "Neutral").sum()) if "classification" in df.columns else 0
        concern_n = int(df["concern_flag"].sum())                  if "concern_flag"   in df.columns else 0

        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("📄 Papers analysed",   f"{len(df):,}")
        c2.metric("🔴 Misconduct",        f"{bad_n:,}",
                  help="Retracted due to fraud, plagiarism, fabrication, etc.")
        c3.metric("🟢 Honest Error",      f"{good_n:,}",
                  help="Retracted due to a genuine mistake.")
        c4.metric("⚪ Unclear / Mixed",   f"{neutral_n:,}")
        c5.metric("🚨 Still Being Cited", f"{concern_n:,}",
                  help="Papers that kept gaining citations after retraction.")

    with st.expander("🔧 Technical details (step-by-step breakdown)", expanded=False):
        st.caption(
            "Each row below shows one processing step, "
            "how many papers came out of it, and how long it took."
        )
        for s in result.stages:
            icon = _stage_icon(s.status)
            cols = st.columns([2, 3, 1, 1])
            cols[0].markdown(
                f"{icon} **{_friendly_stage_name(s.name)}**"
            )
            cols[1].caption(s.detail or "—")
            cols[2].metric("Papers", f"{s.rows_out:,}")
            cols[3].metric("Time",   f"{s.elapsed_sec:.1f}s")
            if s.error:
                st.error(f"Error in {s.name}: {s.error[:120]}")

        st.caption(f"Total time: **{result.total_elapsed:.1f} seconds**")

    if result.results_path:
        st.success(f"💾 Results automatically saved to `{result.results_path}`")
        try:
            csv_bytes = (
                result.df_summaries
                .to_csv(index=False, encoding="utf-8-sig")
                .encode("utf-8-sig")
            )
            st.download_button(
                "⬇️ Download results as CSV",
                data      = csv_bytes,
                file_name = "retractvision_results.csv",
                mime      = "text/csv",
                key       = "dl_results",
            )
        except Exception:
            pass


def _render_summaries_preview(df: pd.DataFrame) -> None:
    """Quick browsable table of the summary results."""
    with st.expander("🔍 Preview the results table", expanded=False):
        st.caption(
            f"Showing up to 50 of {len(df):,} rows. "
            "Download the full CSV using the button above."
        )
        preview_cols = [c for c in [
            "record_id", "title", "pub_year", "retraction_year",
            "total_citations", "pre_total", "post_total",
            "pre_velocity", "post_velocity", "velocity_change_pct",
            "trend_code", "trend_label", "concern_flag",
            "timeline_completeness", "data_quality_flag",
        ] if c in df.columns]

        st.dataframe(
            df[preview_cols].head(50),
            use_container_width=True,
            hide_index=True,
        )


# ─────────────────────────────────────────────────────────────────────────────
# Public entry point
# ───────────────────────────────────────────────────────────────────────────── 

def render_pipeline_panel(df_clean: Optional[pd.DataFrame]) -> None:
    """
    Render the full analysis pipeline panel.

    Parameters
    ──────────
    df_clean : pd.DataFrame | None
        The cleaned / filtered DataFrame from the upload page.
        If None, a friendly warning is shown.
    """
    _init_keys()

    # ── Guard: no data ────────────────────────────────────────────────────────
    if df_clean is None or (isinstance(df_clean, pd.DataFrame) and df_clean.empty):
        st.warning(
            "⚠️ No data to analyse yet. "
            "Upload a CSV file and complete Steps 1–2 on the Upload page first.",
            icon="📂",
        )
        return

    n_papers = len(df_clean)
    has_doi  = (
        int(df_clean["OriginalPaperDOI"].notna().sum())
        if "OriginalPaperDOI" in df_clean.columns else 0
    )
    already_api  = any(c.startswith("api_")    for c in df_clean.columns)
    already_proc = any(
        c.startswith(("metric_", "timeline_", "trend_"))
        for c in df_clean.columns
    )

    # ── Status banner ─────────────────────────────────────────────────────────
    st.info(
        f"**{n_papers:,} papers** ready · "
        f"**{has_doi:,}** have a DOI · "
        f"Online lookup: {'✅ already done' if already_api  else '⏳ will run now'} · "
        f"Trend analysis: {'✅ already done' if already_proc else '⏳ will run now'}",
        icon="ℹ️",
    )

    # ── Already ran — show previous results ───────────────────────────────────
    if st.session_state[_SK_PIPELINE_RAN] and \
       st.session_state[_SK_SUMMARIES] is not None:

        st.success("✅ The analysis has already run for this dataset.")
        _render_result_summary(st.session_state[_SK_PIPELINE_RESULT])
        _render_summaries_preview(st.session_state[_SK_SUMMARIES])

        st.divider()
        if st.button(
            "🔁 Run the analysis again",
            use_container_width=True,
            help="Clears previous results and runs everything fresh.",
        ):
            st.session_state[_SK_PIPELINE_RAN]    = False
            st.session_state[_SK_SUMMARIES]       = None
            st.session_state[_SK_PIPELINE_RESULT] = None
            st.rerun()
        return

    # ── Options ───────────────────────────────────────────────────────────────
    with st.expander("⚙️ Advanced options (most users can ignore these)", expanded=False):
        st.caption(
            "These settings let you test with a smaller number of papers "
            "or slow down the requests if you're hitting rate limits."
        )
        max_papers = st.slider(
            "Maximum papers to look up online (0 = all)",
            min_value=0, max_value=n_papers,
            value=min(50, n_papers), step=10,
            key="pl_max_papers",
            help=(
                "Set a small number (e.g. 10) for a quick test. "
                "Set 0 to process the full dataset."
            ),
        )
        request_delay = st.slider(
            "Pause between online requests (seconds)",
            min_value=0.0, max_value=2.0,
            value=0.1, step=0.05,
            key="pl_delay",
            help=(
                "A small pause is polite to the servers. "
                "Increase this if you see connection errors."
            ),
        )
        skip_api = st.checkbox(
            "Skip the online lookup — use existing downloaded data",
            value=already_api,
            key="pl_skip_api",
            help="Useful if you already fetched citation data and just want to re-run the analysis.",
        )
        save_results = st.checkbox(
            "Save results to file when done",
            value=True,
            key="pl_save",
            help="Saves a CSV to the data/processed/ folder.",
        )

    # ── Run button ────────────────────────────────────────────────────────────
    if not st.button(
        "▶️ Run Full Analysis",
        type="primary",
        use_container_width=True,
        key="btn_run_pipeline",
    ):
        return  # Nothing else to do until user clicks

    # ── Live progress display ─────────────────────────────────────────────────
    st.markdown("#### ⏳ Running — please wait…")
    st.caption(
        "This may take a few minutes depending on how many papers you have. "
        "Do not close or refresh the page."
    )

    stage_names = [
        "API Enrichment",
        "Citation Processing",
        "Summary Building",
        "Save Results",
    ]

    # One placeholder per stage for live updates
    placeholders = [st.empty() for _ in stage_names]

    # Initialise all stages as "waiting"
    for ph, name in zip(placeholders, stage_names):
        ph.markdown(f"⬜ {_friendly_stage_name(name)}…")

    # Progress bars for slow stages
    api_progress_bar  = st.empty()
    proc_progress_bar = st.empty()
    status_caption    = st.empty()

    # ── Build callbacks ───────────────────────────────────────────────────────
    def on_stage_start(name: str) -> None:
        idx = stage_names.index(name) if name in stage_names else -1
        if 0 <= idx < len(placeholders):
            placeholders[idx].markdown(
                f"⏳ **{_friendly_stage_name(name)}** — running…"
            )

    def on_stage_done(sr: StageResult) -> None:
        idx = stage_names.index(sr.name) if sr.name in stage_names else -1
        if 0 <= idx < len(placeholders):
            icon    = _stage_icon(sr.status)
            detail  = f" — {sr.detail}" if sr.detail else ""
            err_txt = f" ⚠️ {sr.error}"  if sr.error  else ""
            placeholders[idx].markdown(
                f"{icon} **{_friendly_stage_name(sr.name)}** "
                f"({sr.rows_out:,} papers · {sr.elapsed_sec:.1f}s)"
                f"{detail}{err_txt}"
            )

    def on_api_progress(current: int, total: int, doi: str) -> None:
        frac = current / total if total else 0
        api_progress_bar.progress(
            frac,
            text=f"Looking up paper {current} of {total}…",
        )
        status_caption.caption(f"Current DOI: `{doi}`")

    def on_enrich_progress(current: int, total: int) -> None:
        frac = current / total if total else 0
        proc_progress_bar.progress(
            frac,
            text=f"Analysing paper {current} of {total}…",
        )

    cb = PipelineCallbacks(
        on_stage_start     = on_stage_start,
        on_stage_done      = on_stage_done,
        on_api_progress    = on_api_progress,
        on_enrich_progress = on_enrich_progress,
    )

    opt = PipelineOptions(
        max_papers    = max_papers,
        request_delay = request_delay,
        skip_api      = skip_api,
        save_results  = save_results,
    )

    # ── Execute pipeline ──────────────────────────────────────────────────────
    with st.spinner("Analysis running…"):
        result = run_full_pipeline(df_clean, callbacks=cb, options=opt)

    # Clean up progress indicators
    api_progress_bar.empty()
    proc_progress_bar.empty()
    status_caption.empty()

    # ── Store results in session state ────────────────────────────────────────
    if result.df_enriched  is not None:
        st.session_state[_SK_ENRICHED]  = result.df_enriched
    if result.df_processed  is not None:
        st.session_state[_SK_PROCESSED] = result.df_processed
        st.session_state["df_processed"] = result.df_processed  # also for Citation Analysis page
    if result.df_summaries  is not None:
        st.session_state[_SK_SUMMARIES] = result.df_summaries
        st.session_state["df_summaries"] = result.df_summaries

    st.session_state[_SK_PIPELINE_RESULT] = result
    st.session_state[_SK_PIPELINE_RAN]    = True

    # ── Final status message ──────────────────────────────────────────────────
    if result.success:
        st.success(
            f"🎉 **Analysis complete** in {result.total_elapsed:.1f} seconds!  \n"
            f"**{len(result.df_summaries):,} papers** analysed and ready to explore.  \n"
            "Head to **📊 Citation Analysis** in the sidebar to see your results."
        )
    else:
        failed = [s for s in result.stages if s.status == StageStatus.FAILED]
        if failed:
            st.error(
                f"❌ **Something went wrong** during '{_friendly_stage_name(failed[0].name)}'.  \n"
                f"Error: {failed[0].error[:120] if failed[0].error else 'Unknown error'}  \n"
                "Try re-running, or check the data and options above."
            )
        else:
            st.error(
                "❌ The analysis did not complete successfully. "
                "Try re-running or contact support."
            )

    st.rerun()