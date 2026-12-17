# ui/upload_page.py — Streamlined Start & Upload Experience
from __future__ import annotations

import ast
import pandas as pd
import streamlit as st

from core.data_ingestion import (
    REQUIRED_COLUMNS,
    clean_dataframe,
    filter_article_type,
    validate_columns,
)
from core.session_manager import clear_data, log_event
from processing.csv_loader import load_csv
from processing.pipeline_runner import (
    PipelineCallbacks,
    PipelineOptions,
    RESULTS_FILE,
    run_full_pipeline,
)
from processing.review_queue_builder import load_review_queue
from processing.review_engine import apply_all_saved_decisions, load_decisions

_DICT_COLS = ("full_timeline", "pre_retraction", "post_retraction")
_LIST_COLS = (
    "matched_keywords", "bad_keywords", "good_keywords", "neutral_keywords",
    "reason_list", "all_cope_categories", "data_sources_used",
)


def _deserialize_summary_df(df: pd.DataFrame) -> pd.DataFrame:
    """Restore dict/list columns and blank strings after reading results.csv."""
    df = df.copy()
    for col in _DICT_COLS:
        if col in df.columns:
            def _to_dict(v):
                if isinstance(v, dict):
                    return v
                if isinstance(v, str) and v.strip().startswith("{"):
                    try:
                        parsed = ast.literal_eval(v)
                        return parsed if isinstance(parsed, dict) else {}
                    except Exception:
                        return {}
                return {}
            df[col] = df[col].apply(_to_dict)

    for col in _LIST_COLS:
        if col in df.columns:
            def _to_list(v):
                if isinstance(v, list):
                    return v
                if isinstance(v, str) and v.strip().startswith("["):
                    try:
                        parsed = ast.literal_eval(v)
                        return parsed if isinstance(parsed, list) else []
                    except Exception:
                        return []
                return []
            df[col] = df[col].apply(_to_list)

    if "abstract_text" in df.columns:
        df["abstract_text"] = df["abstract_text"].fillna("").astype(str)
    return df


def load_saved_results() -> bool:
    """Load previously saved results.csv (and review_queue.csv) into session state."""
    if not RESULTS_FILE.exists():
        return False

    df_sum = pd.read_csv(RESULTS_FILE)
    df_sum = _deserialize_summary_df(df_sum)

    decisions = load_decisions()
    if decisions:
        df_sum = apply_all_saved_decisions(df_sum)
        st.session_state["review_decisions"] = decisions

    st.session_state["df_summaries"] = df_sum
    st.session_state["df_processed"] = df_sum
    st.session_state["df_raw"] = df_sum
    st.session_state["uploaded_filename"] = RESULTS_FILE.name
    st.session_state["upload_row_count"] = len(df_sum)
    st.session_state["pipeline_ran"] = True

    df_q = load_review_queue()
    if df_q is not None:
        if decisions and "record_id" in df_q.columns:
            for rid, entry in decisions.items():
                mask = df_q["record_id"].astype(str).str.strip() == str(rid).strip()
                if mask.any():
                    df_q.loc[mask, "review_status"] = "Reviewed"
                    if entry.get("decision") and entry["decision"] != "SKIP":
                        df_q.loc[mask, "classification"] = entry["decision"]
        st.session_state["df_review_queue"] = df_q

    return True


def _handle_csv_upload(uploaded_file) -> None:
    """Load, validate, and store an uploaded Retraction Watch CSV."""
    if uploaded_file is None:
        return
    if uploaded_file.name == st.session_state.get("uploaded_filename"):
        return

    clear_data()
    with st.spinner(f"Reading `{uploaded_file.name}`…"):
        res = load_csv(uploaded_file, filename=uploaded_file.name)

    df = res.get("df") if isinstance(res, dict) else None
    err = res.get("error") if isinstance(res, dict) else "Invalid loader response"

    if not res.get("success") or df is None:
        st.error(f"Could not read CSV file: {err}", icon=":material/error:")
        return

    val = validate_columns(df)
    if not val.is_valid:
        st.error(
            "This CSV is missing required Retraction Watch columns: "
            + ", ".join(f"`{c}`" for c in val.missing_required),
            icon=":material/warning:",
        )
        return

    mapped_df = val.df_mapped if val.df_mapped is not None else df
    st.session_state["df_raw"] = mapped_df
    st.session_state["df_filtered"] = mapped_df.copy()
    st.session_state["uploaded_filename"] = uploaded_file.name
    st.session_state["upload_row_count"] = len(mapped_df)
    log_event("INFO", f"Uploaded {uploaded_file.name} ({len(mapped_df):,} rows)")
    st.rerun()


def render_upload_page() -> None:
    """Main Start & Upload page."""
    st.title(":material/analytics: RetractVision")
    st.markdown(
        "Check whether retracted scientific papers stop being cited — "
        "upload a **Retraction Watch CSV** and run the analysis in one click."
    )
    st.divider()

    has_raw = st.session_state.get("df_raw") is not None
    has_summaries = st.session_state.get("df_summaries") is not None

    # ── State 1: Nothing loaded yet ───────────────────────────────────────────
    if not has_raw and not has_summaries:
        _render_onboarding()
        return

    # ── Clean 3-step progress bar ─────────────────────────────────────────────
    _render_step_bar(has_raw=has_raw, has_summaries=has_summaries)
    st.divider()

    # ── State 2: Results ready ────────────────────────────────────────────────
    if has_summaries:
        _render_completed_summary(st.session_state["df_summaries"])
        st.divider()
        _render_data_preview(st.session_state["df_summaries"])
        return

    # ── State 3: CSV loaded, ready for one-click analysis ─────────────────────
    _render_run_panel(st.session_state["df_raw"])
    st.divider()
    _render_data_preview(st.session_state["df_raw"])


def _render_onboarding() -> None:
    """Clean entry screen with direct upload and optional saved-results loader."""
    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown("#### :material/looks_one: Upload CSV")
        st.caption("Drop a Retraction Watch CSV export below.")
    with c2:
        st.markdown("#### :material/looks_two: Run Analysis")
        st.caption("Fetches citations from Crossref & OpenAlex automatically.")
    with c3:
        st.markdown("#### :material/looks_3: Explore Results")
        st.caption("View trends, misconduct vs. honest error, and flagged papers.")

    st.divider()

    has_saved = RESULTS_FILE.exists()
    if has_saved:
        col_up, col_saved = st.columns([1.4, 1])
    else:
        col_up = st.container()
        col_saved = None

    with col_up:
        with st.container(border=True):
            st.subheader(":material/upload_file: Upload Retraction Watch CSV")
            uploaded = st.file_uploader(
                label="Choose a CSV file",
                type=["csv"],
                key="main_csv_uploader",
                help="Supports UTF-8, Latin-1, and Windows-1252 CSV files.",
            )
            if uploaded is not None:
                _handle_csv_upload(uploaded)

    if col_saved is not None:
        with col_saved:
            with st.container(border=True):
                st.subheader(":material/history: Resume Previous Work")
                st.caption(
                    f"Found saved analysis results (`{RESULTS_FILE.name}`). "
                    "Load them immediately without re-running API lookups."
                )
                if st.button(
                    "Load Saved Results",
                    icon=":material/folder_open:",
                    use_container_width=True,
                    type="secondary",
                    key="btn_load_saved",
                ):
                    if load_saved_results():
                        st.session_state["_nav_override"] = ":material/analytics: Results Dashboard"
                        st.rerun()

    with st.expander("What CSV format is needed?", icon=":material/help:", expanded=False):
        st.markdown(
            "Download a database export from [Retraction Watch](https://retractionwatch.com/). "
            "Required columns: " + ", ".join(f"`{c}`" for c in REQUIRED_COLUMNS)
        )


def _render_step_bar(has_raw: bool, has_summaries: bool) -> None:
    """Simple 3-step visual progress bar."""
    s1, s2, s3 = st.columns(3)
    s1.markdown(
        ":material/check_circle: **1. Data Loaded**" if has_raw else ":material/radio_button_unchecked: **1. Load Data**"
    )
    s2.markdown(
        ":material/check_circle: **2. Analysis Complete**" if has_summaries else ":material/pending: **2. Run Analysis**"
    )
    s3.markdown(
        ":material/check_circle: **3. Ready to Explore**" if has_summaries else ":material/radio_button_unchecked: **3. Explore Results**"
    )


def _render_run_panel(df_raw: pd.DataFrame) -> None:
    """Single-click analysis runner with optional simple settings."""
    n_rows = len(df_raw)
    n_dois = int(df_raw["OriginalPaperDOI"].notna().sum()) if "OriginalPaperDOI" in df_raw.columns else 0

    with st.container(border=True):
        st.subheader(":material/play_circle: Ready to Analyse")
        st.markdown(
            f"Loaded **{n_rows:,} rows** (**{n_dois:,}** with DOIs). "
            "Click below to clean the data, fetch citation histories from Crossref & OpenAlex, "
            "and classify each retraction."
        )

        filter_conf = st.checkbox(
            "Keep only conference / proceedings papers",
            value=True,
            key="opt_filter_conf",
            help="Recommended for conference-focused analysis. Untick to analyse all paper types.",
        )

        with st.expander("Advanced options (optional)", icon=":material/tune:", expanded=False):
            max_papers = st.number_input(
                "Limit number of papers (0 = analyse all)",
                min_value=0,
                max_value=50000,
                value=0,
                step=25,
                help="Useful for testing quickly on a small subset.",
                key="opt_max_papers",
            )
            skip_api = st.checkbox(
                "Skip online API lookup (use cached/CSV data only)",
                value=False,
                key="opt_skip_api",
            )

        if st.button(
            "Run Full Analysis",
            icon=":material/play_arrow:",
            type="primary",
            use_container_width=True,
            key="btn_one_click_run",
        ):
            _execute_one_click_pipeline(
                df_raw=df_raw,
                filter_conf=filter_conf,
                max_papers=int(max_papers) if max_papers > 0 else None,
                skip_api=skip_api,
            )


def _execute_one_click_pipeline(
    df_raw: pd.DataFrame,
    filter_conf: bool,
    max_papers: int | None,
    skip_api: bool,
) -> None:
    """Clean, filter, enrich, and classify in one seamless run."""
    progress_bar = st.progress(0, text="Preparing dataset…")
    status_box = st.empty()

    status_box.info("Cleaning data and normalizing DOIs…", icon=":material/cleaning_services:")
    working_df = clean_dataframe(df_raw.copy())
    if filter_conf:
        working_df = filter_article_type(working_df).df_filtered
    st.session_state["df_processed"] = working_df
    st.session_state["df_filtered"] = working_df.copy()

    if working_df.empty:
        progress_bar.empty()
        status_box.error(
            "No papers remained after filtering. Try unticking "
            "'Keep only conference / proceedings papers' and run again.",
            icon=":material/warning:",
        )
        return

    progress_bar.progress(15, text=f"Analysing {len(working_df):,} papers…")

    def _on_stage_start(name: str) -> None:
        friendly = {
            "API Enrichment": "Looking up citations on Crossref & OpenAlex…",
            "Citation Processing": "Calculating pre/post-retraction citation trends…",
            "Summary Building": "Classifying retractions & building review queue…",
            "Save Results": "Saving results to disk…",
        }.get(name, f"Running {name}…")
        status_box.info(friendly, icon=":material/sync:")

    def _on_api_progress(done: int, total: int, doi: str) -> None:
        if total > 0:
            pct = 15 + int(45 * (done / total))
            progress_bar.progress(min(pct, 60), text=f"Fetching citations: {done:,}/{total:,}")

    def _on_enrich_progress(done: int, total: int) -> None:
        if total > 0:
            pct = 60 + int(35 * (done / total))
            progress_bar.progress(min(pct, 95), text=f"Analysing trends: {done:,}/{total:,}")

    opts = PipelineOptions(
        skip_api=skip_api,
        max_papers=int(max_papers) if max_papers else 0,
        save_results=True,
    )
    callbacks = PipelineCallbacks(
        on_stage_start=_on_stage_start,
        on_api_progress=_on_api_progress,
        on_enrich_progress=_on_enrich_progress,
    )

    result = run_full_pipeline(working_df, options=opts, callbacks=callbacks)

    if not result.success or result.df_summaries is None:
        progress_bar.empty()
        errs = [f"{s.name}: {s.error}" for s in result.stages if s.error]
        status_box.error(
            "Analysis failed: " + ("; ".join(errs) if errs else "Unknown error"),
            icon=":material/error:",
        )
        return

    st.session_state["df_enriched"] = result.df_enriched
    st.session_state["df_processed"] = result.df_processed
    st.session_state["df_summaries"] = result.df_summaries
    st.session_state["df_review_queue"] = result.df_review_queue
    st.session_state["pipeline_result"] = result
    st.session_state["pipeline_ran"] = True

    progress_bar.progress(100, text="Done!")
    status_box.empty()
    st.rerun()


def _render_completed_summary(df_sum: pd.DataFrame) -> None:
    """Clear summary and next-step buttons after analysis finishes."""
    bad_n = int((df_sum["classification"] == "Bad").sum()) if "classification" in df_sum.columns else 0
    good_n = int((df_sum["classification"] == "Good").sum()) if "classification" in df_sum.columns else 0
    neutral_n = int((df_sum["classification"] == "Neutral").sum()) if "classification" in df_sum.columns else 0
    concern_n = int(df_sum["concern_flag"].sum()) if "concern_flag" in df_sum.columns else 0

    st.success(f"Analysis complete for **{len(df_sum):,} papers**.", icon=":material/check_circle:")

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Papers", f"{len(df_sum):,}")
    c2.metric("Misconduct", f"{bad_n:,}", help="Fraud, plagiarism, fabrication, etc.")
    c3.metric("Honest Error", f"{good_n:,}", help="Genuine mistake without misconduct.")
    c4.metric("Unclear", f"{neutral_n:,}")
    c5.metric("Still Cited", f"{concern_n:,}", help="Still gaining citations after retraction.")

    st.markdown("")
    b1, b2, b3, b4 = st.columns([1.4, 1.2, 1, 1])
    with b1:
        if st.button(
            "Open Results Dashboard",
            icon=":material/analytics:",
            type="primary",
            use_container_width=True,
            key="go_dash",
        ):
            st.session_state["_nav_override"] = ":material/analytics: Results Dashboard"
            st.rerun()
    with b2:
        if st.button(
            "Explore Papers",
            icon=":material/search:",
            use_container_width=True,
            key="go_detail",
        ):
            st.session_state["_nav_override"] = ":material/search: Paper Explorer"
            st.rerun()
    with b3:
        csv_bytes = df_sum.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")
        st.download_button(
            "Download CSV",
            icon=":material/download:",
            data=csv_bytes,
            file_name="retractvision_results.csv",
            mime="text/csv",
            use_container_width=True,
            key="dl_main_results",
        )
    with b4:
        if st.button(
            "Re-run",
            icon=":material/replay:",
            use_container_width=True,
            key="btn_rerun_main",
        ):
            st.session_state["df_summaries"] = None
            st.session_state["pipeline_ran"] = False
            st.session_state["pipeline_result"] = None
            st.rerun()


def _render_data_preview(df: pd.DataFrame) -> None:
    """Compact browsable preview of the loaded dataset."""
    with st.expander(f"Browse Dataset ({len(df):,} rows)", icon=":material/table_view:", expanded=False):
        cols = [
            c for c in [
                "record_id", "title", "Title", "Journal",
                "pub_year", "retraction_year", "RetractionDate",
                "classification", "trend_label", "concern_flag",
                "OriginalPaperDOI", "doi_original",
            ] if c in df.columns
        ]
        st.dataframe(df[cols].head(100), use_container_width=True, hide_index=True)
