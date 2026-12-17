# processing/pipeline.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — Full Ingestion Pipeline
# CSV → validate → filter → clean → DOI clean → session state
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations
import logging
import pandas as pd
import streamlit as st

from processing.csv_loader  import load_csv, save_processed_csv
from core.data_ingestion    import (
    validate_columns, clean_dataframe,
    filter_article_type,
)
from core.doi_manager       import apply_doi_cleaning_to_df, get_doi_summary
from core.session_manager   import log_event

logger = logging.getLogger("RetractVision.Pipeline")

# ─────────────────────────────────────────────────────────────────────────────
# PipelineResult
# ─────────────────────────────────────────────────────────────────────────────

class PipelineResult:
    """Holds full output of run_ingestion_pipeline()."""

    def __init__(self):
        self.success          : bool             = False
        self.df_clean         : pd.DataFrame     = None
        self.error            : str              = None
        self.total_rows       : int              = 0
        self.conference_rows  : int              = 0
        self.doi_warnings     : int              = 0
        self.institutions     : int              = 0
        self.countries        : int              = 0
        self.encoding         : str              = "unknown"
        self.missing_cols     : list             = []
        self.stage_log        : list[str]        = []

    def log(self, msg: str) -> None:
        self.stage_log.append(msg)
        logger.info(msg)

    def summary_dict(self) -> dict:
        return {
            "success"        : self.success,
            "total_rows"     : self.total_rows,
            "conference_rows": self.conference_rows,
            "doi_warnings"   : self.doi_warnings,
            "institutions"   : self.institutions,
            "countries"      : self.countries,
            "encoding"       : self.encoding,
            "missing_cols"   : self.missing_cols,
        }


# ─────────────────────────────────────────────────────────────────────────────
# run_ingestion_pipeline()
# ─────────────────────────────────────────────────────────────────────────────

def run_ingestion_pipeline(
    uploaded_file,
    filter_conference : bool = True,
    show_progress     : bool = True,
) -> PipelineResult:
    """
    Full ingestion pipeline with Streamlit progress feedback.

    Steps
    ─────
    a. Read CSV           (csv_loader)
    b. Validate columns   (data_ingestion)
    c. Clean dataframe    (data_ingestion)
    d. Filter ArticleType (data_ingestion)
    e. Clean DOIs         (doi_manager)
    f. Store session state

    Parameters
    ──────────
    uploaded_file     : Streamlit UploadedFile
    filter_conference : keep only conference papers
    show_progress     : render st.progress() bar

    Returns
    ───────
    PipelineResult
    """
    result   = PipelineResult()
    filename = getattr(uploaded_file, "name", "upload.csv")

    STAGES = [
        "📖 Reading CSV",
        "🔍 Validating columns",
        "🧹 Cleaning data",
        "🎓 Filtering conference papers",
        "🔗 Cleaning DOIs",
        "💾 Storing results",
    ]
    n_stages = len(STAGES)

    # ── Progress bar setup ────────────────────────────────────────────────────
    progress_bar  = st.progress(0, text=STAGES[0]) if show_progress else None
    status_box    = st.empty()

    def _advance(step: int, label: str) -> None:
        pct = int((step / n_stages) * 100)
        if progress_bar:
            progress_bar.progress(pct, text=label)
        status_box.info(f"⏳ {label}")

    def _done() -> None:
        if progress_bar:
            progress_bar.progress(100, text="✅ Pipeline complete")
        status_box.empty()

    def _fail(msg: str) -> None:
        if progress_bar:
            progress_bar.empty()
        status_box.error(f"❌ {msg}")

    # ── Stage a: Read CSV ─────────────────────────────────────────────────────
    _advance(1, STAGES[0])
    try:
        load_result = load_csv(uploaded_file, filename)
        if not load_result["success"]:
            result.error = load_result["error"]
            _fail(result.error)
            return result

        df               = load_result["df"]
        result.encoding  = load_result["encoding"]
        result.log(f"[a] CSV loaded  rows={len(df)}  enc={result.encoding}")
    except Exception as e:
        result.error = f"CSV read error: {e}"
        _fail(result.error)
        return result

    # ── Stage b: Validate columns ─────────────────────────────────────────────
    _advance(2, STAGES[1])
    try:
        val = validate_columns(df)
        result.missing_cols = val.missing_required

        if not val.is_valid:
            result.error = (
                f"Missing required columns: {val.missing_required}. "
                f"Upload a valid Retraction Watch CSV."
            )
            _fail(result.error)
            return result

        df = val.df_mapped
        result.log(
            f"[b] Validated  mapped={len(val.mapped_columns)}  "
            f"missing_opt={len(val.missing_optional)}"
        )
    except Exception as e:
        result.error = f"Validation error: {e}"
        _fail(result.error)
        return result

    # ── Stage c: Clean dataframe ──────────────────────────────────────────────
    _advance(3, STAGES[2])
    try:
        df = clean_dataframe(df)
        result.log(f"[c] Cleaned  cols={len(df.columns)}")
    except Exception as e:
        result.error = f"Cleaning error: {e}"
        _fail(result.error)
        return result

    # ── Stage d: Filter conference papers ─────────────────────────────────────
    _advance(4, STAGES[3])
    try:
        if filter_conference:
            fr = filter_article_type(df, include_fallback=True)
            df = fr.df_filtered
            result.conference_rows = fr.total_conference
            result.log(f"[d] Filter  conf={fr.total_conference}  excl={fr.total_excluded}")
        else:
            result.conference_rows = len(df)
            result.log("[d] Filter skipped (all papers kept)")
    except Exception as e:
        result.error = f"Filter error: {e}"
        _fail(result.error)
        return result

    # ── Stage e: Clean DOIs ───────────────────────────────────────────────────
    _advance(5, STAGES[4])
    try:
        df            = apply_doi_cleaning_to_df(df)
        doi_summary   = get_doi_summary(df)
        result.doi_warnings = doi_summary.get("pairs_with_warning", 0)
        result.log(f"[e] DOIs cleaned  warnings={result.doi_warnings}")
    except Exception as e:
        result.error = f"DOI cleaning error: {e}"
        _fail(result.error)
        return result

    # ── Stage f: Store in session state ───────────────────────────────────────
    _advance(6, STAGES[5])
    try:
        result.total_rows  = len(df)
        result.institutions = (
            df["Institution"].nunique()
            if "Institution" in df.columns else 0
        )
        result.countries = (
            df["Country"].nunique()
            if "Country" in df.columns else 0
        )

        st.session_state.df_raw            = df
        st.session_state.df_processed      = df
        st.session_state.df_filtered       = df.copy()
        st.session_state.uploaded_filename = filename
        st.session_state.upload_row_count  = result.total_rows
        st.session_state.upload_timestamp  = (
            pd.Timestamp.utcnow().isoformat()
        )

        log_event(
            "SUCCESS",
            f"Pipeline complete: {filename}  "
            f"rows={result.total_rows}  "
            f"doi_warnings={result.doi_warnings}"
        )
        result.success = True
        result.log(f"[f] Stored in session state  rows={result.total_rows}")
    except Exception as e:
        result.error = f"Session state error: {e}"
        _fail(result.error)
        return result

    # ── Save processed CSV to disk ────────────────────────────────────────────
    try:
        save_processed_csv(df, filename)
    except Exception:
        pass    # non-fatal

    _done()
    return result


# ─────────────────────────────────────────────────────────────────────────────
# render_pipeline_summary()
# ─────────────────────────────────────────────────────────────────────────────

def render_pipeline_summary(result: PipelineResult) -> None:
    """Render the final summary card after pipeline completes."""

    if not result.success:
        st.error(f"❌ Pipeline failed: {result.error}")
        return

    st.success(
        f"✅ **{result.total_rows:,} papers loaded** · "
        f"⚠️ **{result.doi_warnings} DOI warnings** · "
        f"🏛️ **{result.institutions} institutions** · "
        f"🌍 **{result.countries} countries** · "
        f"📦 encoding: `{result.encoding}`"
    )

    # ── Metric row ────────────────────────────────────────────────────────────
    c1, c2, c3, c4, c5 = st.columns(5)
    with c1: st.metric("📄 Papers",       f"{result.total_rows:,}")
    with c2: st.metric("🎓 Conference",   f"{result.conference_rows:,}")
    with c3: st.metric("⚠️ DOI Warnings", f"{result.doi_warnings}")
    with c4: st.metric("🏛️ Institutions", f"{result.institutions}")
    with c5: st.metric("🌍 Countries",    f"{result.countries}")

    # ── Stage log expander ────────────────────────────────────────────────────
    with st.expander("🔧 Pipeline Stage Log", expanded=False):
        for entry in result.stage_log:
            st.code(entry)

    # ── Missing optional columns ──────────────────────────────────────────────
    if result.missing_cols:
        with st.expander(f"⚠️ {len(result.missing_cols)} Missing Columns"):
            for col in result.missing_cols:
                st.markdown(f"  - `{col}`")