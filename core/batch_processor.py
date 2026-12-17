# core/batch_processor.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — Batch Enrichment Engine
# Processes entire DataFrame through Crossref + OpenAlex APIs
# ─────────────────────────────────────────────────────────────────────────────

# core/batch_processor.py — fix imports at top
# Replace the existing import block with:

from __future__ import annotations
import time
import logging
import pandas as pd
from datetime import datetime, timezone
from typing   import Optional, Callable

# Direct imports — NOT via package __init__ to avoid circular
from apis.query_orchestrator import query_paper, UNIFIED_RECORD_KEYS
from core.cache_manager      import log_processing, cache_stats
from core.config             import CROSSREF_EMAIL, OPENALEX_EMAIL, BATCH_SIZE

logger = logging.getLogger("RetractVision.BatchProcessor")

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

REQUEST_DELAY   : float = 0.2    # seconds between papers
FETCH_FAILED    : str   = "FETCH_FAILED"
FETCH_SKIPPED   : str   = "FETCH_SKIPPED"
FETCH_SUCCESS   : str   = "FETCH_SUCCESS"
FETCH_CACHED    : str   = "FETCH_CACHED"

# Columns added to DataFrame after enrichment
ENRICHED_COLUMNS: list[str] = [
    "api_title",
    "api_authors",
    "api_institutions",
    "api_publication_year",
    "api_retraction_year",
    "api_publisher",
    "api_conference_name",
    "api_is_retracted_crossref",
    "api_is_retracted_openalex",
    "api_total_citations",
    "api_counts_by_year",
    "api_fwci",
    "api_primary_topic",
    "api_reference_count",
    "api_abstract_inverted",
    "api_data_sources",
    "api_missing_fields",
    "api_doi_warnings",
    "api_fetch_status",
    "api_query_timestamp",
]


# ─────────────────────────────────────────────────────────────────────────────
# BatchResult
# ─────────────────────────────────────────────────────────────────────────────

class BatchResult:
    """Holds summary statistics of a completed batch run."""

    def __init__(self, total: int):
        self.total     : int       = total
        self.success   : int       = 0
        self.failed    : int       = 0
        self.skipped   : int       = 0
        self.cached    : int       = 0
        self.started_at: str       = datetime.now(timezone.utc).isoformat()
        self.ended_at  : str       = ""
        self.df_enriched: Optional[pd.DataFrame] = None
        self.errors    : list[str] = []

    def finish(self) -> None:
        self.ended_at = datetime.now(timezone.utc).isoformat()

    def summary(self) -> dict:
        return {
            "total"   : self.total,
            "success" : self.success,
            "failed"  : self.failed,
            "skipped" : self.skipped,
            "cached"  : self.cached,
            "started" : self.started_at,
            "ended"   : self.ended_at,
        }


# ─────────────────────────────────────────────────────────────────────────────
# process_batch()
# ─────────────────────────────────────────────────────────────────────────────

def process_batch(
    df              : pd.DataFrame,
    progress_cb     : Optional[Callable[[int, int, str], None]] = None,
    request_delay   : float = REQUEST_DELAY,
    max_papers      : Optional[int] = None,
    crossref_email  : str   = CROSSREF_EMAIL,
    openalex_email  : str   = OPENALEX_EMAIL,
) -> BatchResult:
    """
    Enrich every row in df with Crossref + OpenAlex API data.

    Parameters
    ──────────
    df            : cleaned DataFrame from ingestion pipeline
    progress_cb   : callable(current, total, current_doi)
    request_delay : seconds to sleep between each paper
    max_papers    : cap number of papers (for testing/demo)
    crossref_email: polite pool email
    openalex_email: polite pool email

    Returns
    ───────
    BatchResult with .df_enriched set
    """
    # ── Slice if capped ───────────────────────────────────────────────────────
    working_df = df.head(max_papers) if max_papers else df.copy()
    total      = len(working_df)
    result     = BatchResult(total)

    logger.info(f"[Batch] Starting  total={total}  delay={request_delay}s")

    # ── Per-row enrichment storage ────────────────────────────────────────────
    enriched_rows: list[dict] = []

    for i, (idx, row) in enumerate(working_df.iterrows(), start=1):

        orig_doi = _safe_doi(row, "OriginalPaperDOI")
        ret_doi  = _safe_doi(row, "RetractionDOI")
        label    = orig_doi or f"row-{i}"

        # ── Skip rows with no DOI ─────────────────────────────────────────────
        if not orig_doi:
            enriched_rows.append(_make_failed_row(FETCH_SKIPPED))
            result.skipped += 1
            log_processing(label, "skipped", "No OriginalPaperDOI")
            logger.debug(f"[Batch] Skipped row {i}/{total} — no DOI")
            _call_progress(progress_cb, i, total, "skipped")
            continue

        # ── Progress callback ─────────────────────────────────────────────────
        _call_progress(progress_cb, i, total, orig_doi)

        # ── Query both APIs ───────────────────────────────────────────────────
        try:
            was_cached = _was_cached(orig_doi)
            paper = query_paper(
                original_doi   = orig_doi,
                retraction_doi = ret_doi,
                crossref_email = crossref_email,
                openalex_email = openalex_email,
            )

            enriched_row              = _map_paper_to_row(paper)
            enriched_row["api_fetch_status"] = (
                FETCH_CACHED
                if was_cached
                else FETCH_SUCCESS
            )

            enriched_rows.append(enriched_row)

            if enriched_row["api_fetch_status"] == FETCH_CACHED:
                result.cached  += 1
            else:
                result.success += 1

            log_processing(orig_doi, "success")
            logger.info(f"[Batch] {i}/{total}  doi={orig_doi}  "
                        f"status={enriched_row['api_fetch_status']}")

        except Exception as e:
            error_msg = f"{type(e).__name__}: {str(e)[:80]}"
            enriched_rows.append(_make_failed_row(FETCH_FAILED))
            result.failed += 1
            result.errors.append(f"doi={orig_doi}  {error_msg}")
            log_processing(orig_doi, "error", error_msg)
            logger.error(f"[Batch] FAILED {i}/{total}  doi={orig_doi}  {error_msg}")

        # ── Rate limit delay ──────────────────────────────────────────────────
        if request_delay > 0:
            time.sleep(request_delay)

    # ── Merge enriched columns into DataFrame ─────────────────────────────────
    enriched_df = pd.DataFrame(enriched_rows, index=working_df.index)
    result.df_enriched = pd.concat(
        [working_df.reset_index(drop=True),
         enriched_df.reset_index(drop=True)],
        axis=1,
    )

    result.finish()
    logger.info(
        f"[Batch] ✓ Complete  "
        f"success={result.success}  "
        f"failed={result.failed}  "
        f"skipped={result.skipped}  "
        f"cached={result.cached}"
    )

    return result


# ─────────────────────────────────────────────────────────────────────────────
# Helper functions
# ─────────────────────────────────────────────────────────────────────────────

def _safe_doi(row: pd.Series, col: str) -> Optional[str]:
    """Safely extract DOI from a row, returning None if missing."""
    val = row.get(col)
    if val is None or pd.isna(val):
        return None
    s = str(val).strip().lower()
    return s if s and s not in {"nan", "none", "na", ""} else None


def _call_progress(
    cb      : Optional[Callable],
    current : int,
    total   : int,
    doi     : str,
) -> None:
    """Safely call the progress callback."""
    if cb and callable(cb):
        try:
            cb(current, total, doi)
        except Exception:
            pass


def _was_cached(doi: str) -> bool:
    """Check if this DOI result came from cache."""
    from core.cache_manager import cache_get
    return cache_get(doi, "crossref") is not None or \
           cache_get(doi, "openalex") is not None


def _map_paper_to_row(paper: dict) -> dict:
    """Map a unified paper record to enriched DataFrame columns."""
    return {
        "api_title"               : paper.get("title"),
        "api_authors"             : paper.get("authors", []),
        "api_institutions"        : paper.get("institutions", []),
        "api_publication_year"    : paper.get("publication_year"),
        "api_retraction_year"     : paper.get("retraction_year"),
        "api_publisher"           : paper.get("publisher"),
        "api_conference_name"     : paper.get("conference_name"),
        "api_is_retracted_crossref": paper.get("is_retracted_crossref", False),
        "api_is_retracted_openalex": paper.get("is_retracted_openalex", False),
        "api_total_citations"     : paper.get("total_citations", 0),
        "api_counts_by_year"      : paper.get("counts_by_year", []),
        "api_fwci"                : paper.get("fwci"),
        "api_primary_topic"       : paper.get("primary_topic"),
        "api_reference_count"     : paper.get("reference_count", 0),
        "api_abstract_inverted"   : paper.get("abstract_inverted"),
        "api_data_sources"        : paper.get("data_sources_used", []),
        "api_missing_fields"      : paper.get("missing_fields", []),
        "api_doi_warnings"        : paper.get("doi_warnings", []),
        "api_fetch_status"        : FETCH_SUCCESS,
        "api_query_timestamp"     : paper.get("query_timestamp"),
    }


def _make_failed_row(status: str) -> dict:
    """Return an enriched row with all API columns set to None/defaults."""
    row = {col: None for col in ENRICHED_COLUMNS}
    row["api_fetch_status"]   = status
    row["api_authors"]        = []
    row["api_institutions"]   = []
    row["api_counts_by_year"] = []
    row["api_data_sources"]   = []
    row["api_missing_fields"] = []
    row["api_doi_warnings"]   = []
    row["api_total_citations"]= 0
    row["api_query_timestamp"]= datetime.now(timezone.utc).isoformat()
    return row


# ─────────────────────────────────────────────────────────────────────────────
# render_batch_ui()  — Streamlit UI for batch processing
# ─────────────────────────────────────────────────────────────────────────────

def render_batch_ui(df: pd.DataFrame) -> Optional[BatchResult]:
    """
    Render Streamlit batch processing panel.

    Returns
    ───────
    BatchResult if processing ran, None otherwise.
    """
    import streamlit as st
    from core.session_manager import log_event

    st.markdown("### 🔬 API Enrichment")

    if df is None or df.empty:
        st.warning("No data loaded. Upload a CSV first.")
        return None

    total = len(df)
    has_doi = df["OriginalPaperDOI"].notna().sum() \
              if "OriginalPaperDOI" in df.columns else 0

    # Pre-run info
    c1, c2, c3 = st.columns(3)
    with c1: st.metric("📄 Papers to process", f"{total:,}")
    with c2: st.metric("🔗 With DOI",          f"{has_doi:,}")
    with c3:
        stats = cache_stats()
        st.metric("📦 Already cached",
                  f"{stats.get('crossref_count', 0):,}")

    max_papers = st.slider(
        "Max papers to fetch (0 = all)",
        min_value = 0,
        max_value = total,
        value     = min(50, total),
        step      = 10,
        help      = "Limit for testing. Set to 0 for full dataset.",
    )

    if not st.button(
        "▶️ Start API Enrichment",
        type="primary",
        use_container_width=True,
        key="btn_start_batch",
    ):
        return None

    # ── Run batch with live Streamlit updates ─────────────────────────────────
    progress_bar  = st.progress(0, text="Starting...")
    status_text   = st.empty()
    metric_col1, metric_col2, metric_col3 = st.columns(3)
    m_done   = metric_col1.empty()
    m_failed = metric_col2.empty()
    m_cached = metric_col3.empty()

    counters = {"done": 0, "failed": 0, "cached": 0}

    def progress_cb(current: int, total_n: int, doi: str) -> None:
        pct = int(current / total_n * 100)
        progress_bar.progress(pct, text=f"Processing {current}/{total_n}: {doi}")
        status_text.info(f"⏳ `{doi}`")
        counters["done"] = current
        m_done.metric("✅ Done",    f"{current}/{total_n}")
        m_failed.metric("❌ Failed", str(counters["failed"]))
        m_cached.metric("📦 Cached", str(counters["cached"]))

    cap = max_papers if max_papers > 0 else None

    with st.spinner("Enriching papers..."):
        batch_result = process_batch(
            df           = df,
            progress_cb  = progress_cb,
            request_delay= 0.1,
            max_papers   = cap,
        )

    progress_bar.progress(100, text="✅ Enrichment complete")
    status_text.empty()

    # ── Store in session state ────────────────────────────────────────────────
    if batch_result.df_enriched is not None:
        import streamlit as st
        st.session_state.df_processed = batch_result.df_enriched
        log_event(
            "SUCCESS",
            f"Batch complete: "
            f"success={batch_result.success}  "
            f"failed={batch_result.failed}  "
            f"cached={batch_result.cached}"
        )

    # ── Summary card ──────────────────────────────────────────────────────────
    st.success(
        f"✅ **Enrichment complete** · "
        f"Success: **{batch_result.success}** · "
        f"Cached: **{batch_result.cached}** · "
        f"Failed: **{batch_result.failed}** · "
        f"Skipped: **{batch_result.skipped}**"
    )

    if batch_result.errors:
        with st.expander(f"⚠️ {len(batch_result.errors)} Errors"):
            for err in batch_result.errors[:20]:
                st.code(err)

    return batch_result