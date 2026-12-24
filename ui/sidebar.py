# ui/sidebar.py
from __future__ import annotations

import streamlit as st

from core.session_manager import clear_data, set_api_status
from core.config          import APP_VERSION
from ui.theme             import icon_svg

# ── Page definitions ──────────────────────────────────────────────────────────
# These must exactly match the page keys used in app.py routing.
PAGES: list[str] = [
    ":material/upload_file: Start & Upload",
    ":material/analytics: Results Dashboard",
    ":material/search: Paper Explorer",
    ":material/fact_check: Review Queue",
    ":material/settings: Settings & Help",
]

STATUS_DOT: dict[str, str] = {
    "online" : '<span class="rv-dot rv-dot-online"></span>',
    "offline": '<span class="rv-dot rv-dot-offline"></span>',
    "unknown": '<span class="rv-dot rv-dot-unknown"></span>',
}


# ─────────────────────────────────────────────────────────────────────────────
# Public entry point
# ─────────────────────────────────────────────────────────────────────────────

def render_sidebar() -> str:
    """Render a clean, compact sidebar. Returns the selected page name."""

    with st.sidebar:
        _render_header()
        st.divider()

        _apply_nav_override()
        selected = _render_navigation()
        st.divider()

        _render_data_status()
        _render_review_queue_badge(selected)
        st.divider()
        _render_api_status()

    return selected


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _apply_nav_override() -> None:
    """Apply one-shot programmatic navigation overrides."""
    override = st.session_state.pop("_nav_override", None)
    if override and override in PAGES:
        st.session_state["current_page"] = override
        st.session_state["nav_radio"] = override


def _render_header() -> None:
    """Compact editorial app branding."""
    svg = icon_svg("shield-check", size=22, color="#1D4ED8")
    st.markdown(
        f"""
        <div style="display:flex;align-items:center;gap:0.55rem;padding:0.2rem 0 0.1rem 0;">
            {svg}
            <div>
                <div style="font-size:1.18rem;font-weight:700;color:#0F172A;line-height:1.15;">RetractVision</div>
                <div style="font-size:0.76rem;color:#64748B;">Citation Persistence Audit · v{APP_VERSION}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_navigation() -> str:
    """Clean 5-page navigation radio."""
    if st.session_state.get("nav_radio") not in PAGES:
        st.session_state["nav_radio"] = PAGES[0]

    current = st.session_state.get("current_page")
    current_idx = PAGES.index(current) if current in PAGES else 0

    selected = st.radio(
        label            = "Navigation",
        options          = PAGES,
        index            = current_idx,
        label_visibility = "collapsed",
        key              = "nav_radio",
    )

    if selected not in PAGES:
        selected = PAGES[0]

    st.session_state["current_page"] = selected
    return selected


def _render_data_status() -> None:
    """Compact dataset status summary."""
    df_raw       = st.session_state.get("df_raw")
    df_summaries = st.session_state.get("df_summaries")

    st.markdown("**:material/folder: Current Dataset**")

    if df_summaries is not None and not df_summaries.empty:
        fname = st.session_state.get("uploaded_filename") or "Saved results"
        st.success(f"**{len(df_summaries):,}** papers analysed\n\n`{fname}`", icon=":material/check_circle:")
    elif df_raw is not None:
        fname = st.session_state.get("uploaded_filename") or "Uploaded CSV"
        st.info(f"**{len(df_raw):,}** rows loaded (not analysed yet)\n\n`{fname}`", icon=":material/description:")
    else:
        st.caption("No dataset loaded yet.")

    if df_raw is not None or df_summaries is not None:
        if st.button(
            "Clear Dataset",
            icon=":material/delete:",
            use_container_width=True,
            key="clear_btn",
            help="Remove loaded data from this session to start fresh.",
        ):
            clear_data()
            st.rerun()


def _render_review_queue_badge(current_page: str) -> None:
    """Compact review queue indicator when a queue exists."""
    df_queue = st.session_state.get("df_review_queue")
    if df_queue is None:
        return

    st.divider()
    if df_queue.empty:
        st.caption(":material/fact_check: Review Queue: **0** pending")
        return

    total     = len(df_queue)
    decisions = st.session_state.get("review_decisions", {})
    done      = len(decisions)
    remaining = max(total - done, 0)

    if remaining == 0:
        st.success("All flagged papers reviewed", icon=":material/check_circle:")
    else:
        st.warning(
            f"**{remaining}** paper{'s' if remaining != 1 else ''} need review",
            icon=":material/pending_actions:",
        )
        if current_page != ":material/fact_check: Review Queue":
            if st.button(
                "Open Review Queue",
                icon=":material/arrow_forward:",
                use_container_width=True,
                key="sb_go_review",
            ):
                st.session_state["_nav_override"] = ":material/fact_check: Review Queue"
                st.rerun()


def _render_api_status() -> None:
    """Compact live API connection indicator."""
    try:
        from apis.api_monitor import (
            check_api_status, should_recheck, determine_fallback,
            APIStatus,
            FALLBACK_NO_OPENALEX, FALLBACK_NO_CROSSREF, FALLBACK_CACHE_ONLY,
        )
    except ImportError:
        st.caption(":material/cloud_off: API status unavailable")
        return

    api_status   = st.session_state.get("api_status", {})
    last_checked = api_status.get("last_checked")

    if should_recheck(last_checked):
        with st.spinner("Checking databases…"):
            cr = check_api_status("crossref")
            oa = check_api_status("openalex")

        set_api_status("crossref", "online" if cr.is_online else "offline")
        set_api_status("openalex", "online" if oa.is_online else "offline")
        st.session_state["api_response_ms"] = {
            "crossref": cr.response_ms,
            "openalex": oa.response_ms,
        }

    cr_s = st.session_state.get("api_status", {}).get("crossref", "unknown")
    oa_s = st.session_state.get("api_status", {}).get("openalex", "unknown")

    col1, col2 = st.columns([3, 1])
    dot_cr = STATUS_DOT.get(cr_s, STATUS_DOT["unknown"])
    dot_oa = STATUS_DOT.get(oa_s, STATUS_DOT["unknown"])
    col1.markdown(
        f"<div style='font-size:0.86rem;color:#334155;padding-top:0.35rem;'>"
        f"{dot_cr} Crossref &nbsp;&middot;&nbsp; {dot_oa} OpenAlex"
        f"</div>",
        unsafe_allow_html=True,
    )
    if col2.button("", icon=":material/refresh:", key="btn_recheck", help="Re-check database connections"):
        st.session_state.setdefault("api_status", {})["last_checked"] = None
        st.rerun()

    def _make_status(nm: str) -> "APIStatus":
        s = APIStatus(nm)
        s.is_online = st.session_state.get("api_status", {}).get(nm) == "online"
        return s

    fallback = determine_fallback({
        "crossref": _make_status("crossref"),
        "openalex": _make_status("openalex"),
    })
    if fallback == FALLBACK_CACHE_ONLY:
        st.caption(":material/cloud_off: Offline — using saved cache only.")
    elif fallback == FALLBACK_NO_OPENALEX:
        st.caption(":material/warning: OpenAlex offline — Crossref only.")
    elif fallback == FALLBACK_NO_CROSSREF:
        st.caption(":material/warning: Crossref offline — OpenAlex only.")
