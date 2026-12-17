# core/session_manager.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — Streamlit Session State Manager
# Centralises all session_state keys so no KeyError ever occurs
# Call init_session_state() once at the top of app.py
# ─────────────────────────────────────────────────────────────────────────────

import streamlit as st
from datetime import datetime
from core.config import APP_NAME, APP_VERSION


# ─────────────────────────────────────────────────────────────────────────────
# Default Values
# ─────────────────────────────────────────────────────────────────────────────

SESSION_DEFAULTS: dict = {

    # ── Data frames ───────────────────────────────────────────────────────────
    "df_raw"           : None,   # pd.DataFrame  — raw Retraction Watch CSV
    "df_processed"     : None,   # pd.DataFrame  — after API enrichment
    "df_filtered"      : None,   # pd.DataFrame  — user-filtered view

    # ── Paper selection ───────────────────────────────────────────────────────
    "selected_paper"   : None,   # dict          — currently viewed paper record

    # ── Upload tracking ───────────────────────────────────────────────────────
    "uploaded_filename": None,   # str           — name of uploaded file
    "upload_row_count" : 0,      # int           — total rows in raw CSV
    "upload_timestamp" : None,   # str ISO       — when file was uploaded

    # ── API status ────────────────────────────────────────────────────────────
    "api_status": {
        "crossref" : "unknown",  # "online" | "offline" | "unknown"
        "openalex" : "unknown",
        "last_checked" : None,   # ISO datetime string
    },

    # ── Processing state ──────────────────────────────────────────────────────
    "processing_active"  : False,   # bool  — is a batch job running?
    "processing_progress": 0,       # int   — 0–100 percent
    "processing_total"   : 0,       # int   — total DOIs to process
    "processing_done"    : 0,       # int   — DOIs completed so far

    # ── Processing log (in-memory event list) ─────────────────────────────────
    "processing_log"     : [],      # list[dict]  — runtime events

    # ── Filters (sidebar state) ───────────────────────────────────────────────
    "filter_date_range"  : None,    # tuple(date, date)
    "filter_subject"     : [],      # list[str]
    "filter_country"     : [],      # list[str]
    "filter_publisher"   : [],      # list[str]
    "filter_article_type": [],      # list[str]
    "filter_reason"      : [],      # list[str]

    # ── Navigation ────────────────────────────────────────────────────────────
    "current_page"       : ":material/upload_file: Start & Upload",

    # ── App metadata ──────────────────────────────────────────────────────────
    "app_name"           : APP_NAME,
    "app_version"        : APP_VERSION,
    "session_started"    : datetime.utcnow().isoformat(),
}


# ─────────────────────────────────────────────────────────────────────────────
# Core Function: init_session_state()
# ─────────────────────────────────────────────────────────────────────────────

def init_session_state() -> None:
    """
    Initialise all session_state keys with defaults.

    - Safe to call on every Streamlit rerun
    - Only sets a key if it does NOT already exist
    - Prevents KeyError anywhere in the app
    """
    for key, default_value in SESSION_DEFAULTS.items():
        if key not in st.session_state:
            st.session_state[key] = default_value


# ─────────────────────────────────────────────────────────────────────────────
# Helper: log_event()
# ─────────────────────────────────────────────────────────────────────────────

def log_event(level: str, message: str, doi: str = None) -> None:
    """
    Append a runtime event to st.session_state.processing_log.

    Parameters
    ──────────
    level   : "INFO" | "WARNING" | "ERROR" | "SUCCESS"
    message : human-readable description
    doi     : optional DOI related to this event
    """
    event = {
        "timestamp" : datetime.utcnow().isoformat(),
        "level"     : level.upper(),
        "message"   : message,
        "doi"       : doi,
    }
    st.session_state.processing_log.append(event)


# ─────────────────────────────────────────────────────────────────────────────
# Helper: reset_processing_state()
# ─────────────────────────────────────────────────────────────────────────────

def reset_processing_state() -> None:
    """
    Reset all processing counters and log.
    Call before starting a new batch enrichment job.
    """
    st.session_state.processing_active   = False
    st.session_state.processing_progress = 0
    st.session_state.processing_total    = 0
    st.session_state.processing_done     = 0
    st.session_state.processing_log      = []


# ─────────────────────────────────────────────────────────────────────────────
# Helper: set_api_status()
# ─────────────────────────────────────────────────────────────────────────────

def set_api_status(source: str, status: str) -> None:
    """
    Update API online/offline status.

    Parameters
    ──────────
    source : "crossref" | "openalex"
    status : "online"  | "offline" | "unknown"
    """
    st.session_state.api_status[source]        = status
    st.session_state.api_status["last_checked"] = datetime.utcnow().isoformat()


# ─────────────────────────────────────────────────────────────────────────────
# Helper: clear_data()
# ─────────────────────────────────────────────────────────────────────────────

def clear_data() -> None:
    """
    Reset all data-related session state.
    Called when user uploads a new CSV file.
    """
    st.session_state.df_raw            = None
    st.session_state.df_processed      = None
    st.session_state.df_filtered       = None
    st.session_state.selected_paper    = None
    st.session_state.uploaded_filename = None
    st.session_state.upload_row_count  = 0
    st.session_state.upload_timestamp  = None
    reset_processing_state()


# ─────────────────────────────────────────────────────────────────────────────
# Helper: get_session_summary()
# ─────────────────────────────────────────────────────────────────────────────

def get_session_summary() -> dict:
    """
    Return a readable summary of current session state.
    Useful for debug panel in app.
    """
    return {
        "app_name"           : st.session_state.app_name,
        "app_version"        : st.session_state.app_version,
        "session_started"    : st.session_state.session_started,
        "file_loaded"        : st.session_state.uploaded_filename or "None",
        "raw_rows"           : st.session_state.upload_row_count,
        "df_processed_ready" : st.session_state.df_processed is not None,
        "df_filtered_ready"  : st.session_state.df_filtered  is not None,
        "processing_active"  : st.session_state.processing_active,
        "processing_progress": st.session_state.processing_progress,
        "log_events"         : len(st.session_state.processing_log),
        "api_crossref"       : st.session_state.api_status["crossref"],
        "api_openalex"       : st.session_state.api_status["openalex"],
    }