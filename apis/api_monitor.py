# apis/api_monitor.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — API Health Monitor & Fallback Handler
# Real-time status checks + fallback strategy selection
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations
import time
import logging
import requests
from datetime import datetime, timezone
from typing   import Optional



logger = logging.getLogger("RetractVision.APIMonitor")

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

CHECK_TIMEOUT    : int   = 3      # seconds per health check
RECHECK_INTERVAL : int   = 300    # 5 minutes in seconds

# Known-good test DOI for health pings
TEST_DOI = "10.1126/science.1115220"

API_ENDPOINTS: dict[str, str] = {
    "crossref" : f"https://api.crossref.org/works/{TEST_DOI}",
    "openalex" : f"https://api.openalex.org/works/doi:{TEST_DOI}",
}

HEADERS = {
    "User-Agent": "RetractVision/1.0 (health-check; mailto:check@retractvision.com)"
}

# ─────────────────────────────────────────────────────────────────────────────
# Fallback modes
# ─────────────────────────────────────────────────────────────────────────────

FALLBACK_NONE        = "none"         # both APIs online
FALLBACK_NO_OPENALEX = "no_openalex"  # use Crossref only
FALLBACK_NO_CROSSREF = "no_crossref"  # use OpenAlex metadata only
FALLBACK_CACHE_ONLY  = "cache_only"   # both offline → cached data only


# ─────────────────────────────────────────────────────────────────────────────
# APIStatus — holds one API's health state
# ─────────────────────────────────────────────────────────────────────────────

class APIStatus:
    """Holds real-time health status for one API."""

    def __init__(self, name: str):
        self.name          : str            = name
        self.is_online     : bool           = False
        self.last_checked  : Optional[str]  = None
        self.response_ms   : Optional[float]= None
        self.error         : Optional[str]  = None
        self.check_count   : int            = 0

    def to_dict(self) -> dict:
        return {
            "name"        : self.name,
            "is_online"   : self.is_online,
            "last_checked": self.last_checked,
            "response_ms" : self.response_ms,
            "error"       : self.error,
            "check_count" : self.check_count,
        }

    @property
    def status_label(self) -> str:
        return "🟢 Online" if self.is_online else "🔴 Offline"

    @property
    def icon(self) -> str:
        return "🟢" if self.is_online else "🔴"


# ─────────────────────────────────────────────────────────────────────────────
# check_api_status()
# ─────────────────────────────────────────────────────────────────────────────

def check_api_status(api_name: str) -> APIStatus:
    """
    Perform a live health check against one API endpoint.

    Parameters
    ──────────
    api_name : "crossref" | "openalex"

    Returns
    ───────
    APIStatus with is_online, response_ms, error set
    """
    status = APIStatus(api_name)
    url    = API_ENDPOINTS.get(api_name.lower())

    if not url:
        status.error = f"Unknown API: {api_name}"
        logger.warning(f"[Monitor] Unknown API: {api_name}")
        return status

    t_start = time.perf_counter()
    try:
        response = requests.get(
            url,
            headers = HEADERS,
            timeout = CHECK_TIMEOUT,
        )
        elapsed_ms = (time.perf_counter() - t_start) * 1000

        status.is_online   = response.status_code in {200, 301, 302, 404}
        # 404 = API reachable but DOI not found (still "online")
        status.response_ms = round(elapsed_ms, 1)
        status.last_checked = datetime.now(timezone.utc).isoformat()
        status.check_count  += 1

        logger.info(
            f"[Monitor] {api_name.upper()}  "
            f"status={response.status_code}  "
            f"online={status.is_online}  "
            f"ms={status.response_ms}"
        )

    except requests.exceptions.Timeout:
        status.is_online   = False
        status.error       = f"Timeout after {CHECK_TIMEOUT}s"
        status.last_checked = datetime.now(timezone.utc).isoformat()
        logger.warning(f"[Monitor] {api_name.upper()} TIMEOUT")

    except requests.exceptions.ConnectionError as e:
        status.is_online   = False
        status.error       = f"Connection error: {str(e)[:60]}"
        status.last_checked = datetime.now(timezone.utc).isoformat()
        logger.warning(f"[Monitor] {api_name.upper()} CONNECTION ERROR")

    except Exception as e:
        status.is_online   = False
        status.error       = f"{type(e).__name__}: {str(e)[:60]}"
        status.last_checked = datetime.now(timezone.utc).isoformat()
        logger.error(f"[Monitor] {api_name.upper()} ERROR: {e}")

    return status


# ─────────────────────────────────────────────────────────────────────────────
# get_all_statuses()
# ─────────────────────────────────────────────────────────────────────────────

def get_all_statuses() -> dict[str, APIStatus]:
    """
    Check all registered APIs and return their statuses.

    Returns
    ───────
    dict {"crossref": APIStatus, "openalex": APIStatus}
    """
    statuses = {}
    for name in API_ENDPOINTS:
        statuses[name] = check_api_status(name)
    return statuses


# ─────────────────────────────────────────────────────────────────────────────
# determine_fallback()
# ─────────────────────────────────────────────────────────────────────────────

def determine_fallback(
    statuses: dict[str, APIStatus]
) -> str:
    """
    Determine which fallback mode to use based on API statuses.

    Returns
    ───────
    FALLBACK_NONE        — both online
    FALLBACK_NO_OPENALEX — only Crossref online
    FALLBACK_NO_CROSSREF — only OpenAlex online
    FALLBACK_CACHE_ONLY  — both offline
    """
    cr_ok = statuses.get("crossref",  APIStatus("crossref")).is_online
    oa_ok = statuses.get("openalex",  APIStatus("openalex")).is_online

    if cr_ok and oa_ok:
        return FALLBACK_NONE
    elif cr_ok and not oa_ok:
        return FALLBACK_NO_OPENALEX
    elif not cr_ok and oa_ok:
        return FALLBACK_NO_CROSSREF
    else:
        return FALLBACK_CACHE_ONLY


# ─────────────────────────────────────────────────────────────────────────────
# apply_fallback()
# ─────────────────────────────────────────────────────────────────────────────

# def apply_fallback(
#     doi           : str,
#     fallback_mode : str,
#     crossref_email: str = "",
#     openalex_email: str = "",
# ) -> dict:
#     """
#     Fetch paper data using the active fallback strategy.

#     Parameters
#     ──────────
#     doi           : paper DOI to fetch
#     fallback_mode : one of FALLBACK_* constants
#     crossref_email: polite pool email
#     openalex_email: polite pool email

#     Returns
#     ───────
#     dict — partial or full paper data depending on what's available
#     """
#     result: dict = {
#         "doi"          : doi,
#         "fallback_mode": fallback_mode,
#         "data_sources" : [],
#     }

#     if fallback_mode == FALLBACK_CACHE_ONLY:
#         # Try both caches
#         from core.cache_manager import cache_get
#         cr_cached = cache_get(doi, "crossref")
#         oa_cached = cache_get(doi, "openalex")

#         if cr_cached:
#             result["crossref_cached"] = cr_cached
#             result["data_sources"].append("crossref_cache")
#         if oa_cached:
#             result["openalex_cached"] = oa_cached
#             result["data_sources"].append("openalex_cache")

#         if not cr_cached and not oa_cached:
#             result["error"] = "No cached data available for this DOI"
#         logger.info(
#             f"[Fallback] CACHE_ONLY  doi={doi}  "
#             f"sources={result['data_sources']}"
#         )
#         return result

#     if fallback_mode in (FALLBACK_NONE, FALLBACK_NO_OPENALEX):
#         # Use Crossref
#         try:
#             from apis.crossref_api import CrossrefAPI
#             with CrossrefAPI(email=crossref_email) as cr:
#                 parsed = cr.fetch_parsed(doi)
#                 if parsed:
#                     result["crossref"] = parsed
#                     result["data_sources"].append("crossref")
#         except Exception as e:
#             result["crossref_error"] = str(e)[:80]
#             logger.warning(f"[Fallback] Crossref failed  doi={doi}  {e}")

#     if fallback_mode in (FALLBACK_NONE, FALLBACK_NO_CROSSREF):
#         # Use OpenAlex
#         try:
#             from apis.openalex_api import OpenAlexAPI
#             with OpenAlexAPI(email=openalex_email) as oa:
#                 cites = oa.get_citations(doi)
#                 if cites:
#                     result["openalex"] = cites
#                     result["data_sources"].append("openalex")
#         except Exception as e:
#             result["openalex_error"] = str(e)[:80]
#             logger.warning(f"[Fallback] OpenAlex failed  doi={doi}  {e}")

#     logger.info(
#         f"[Fallback] mode={fallback_mode}  doi={doi}  "
#         f"sources={result['data_sources']}"
#     )
#     return result


def apply_fallback(
    doi           : str,
    fallback_mode : str,
    crossref_email: str = "",
    openalex_email: str = "",
) -> dict:
    """
    Fetch paper data using the active fallback strategy.
    """
    result: dict = {
        "doi"          : doi,
        "fallback_mode": fallback_mode,
        "data_sources" : [],
    }

    # ── CACHE ONLY ────────────────────────────────────────────────────────────
    if fallback_mode == FALLBACK_CACHE_ONLY:
        from core.cache_manager import cache_get
        cr_cached = cache_get(doi, "crossref")
        oa_cached = cache_get(doi, "openalex")

        if cr_cached:
            result["crossref_cache"] = cr_cached
            result["data_sources"].append("crossref_cache")
        if oa_cached:
            result["openalex_cache"] = oa_cached
            result["data_sources"].append("openalex_cache")

        if not cr_cached and not oa_cached:
            result["error"] = "No cached data available for this DOI"

        logger.info(
            f"[Fallback] CACHE_ONLY  doi={doi}  "
            f"sources={result['data_sources']}"
        )
        return result

    # ── CROSSREF ──────────────────────────────────────────────────────────────
    if fallback_mode in (FALLBACK_NONE, FALLBACK_NO_OPENALEX):
        try:
            from apis.crossref_api import CrossrefAPI
            api    = CrossrefAPI(email=crossref_email)
            parsed = api.fetch_parsed(doi)
            api.close()
            if parsed:
                result["crossref"] = parsed
                result["data_sources"].append("crossref")
        except Exception as e:
            result["crossref_error"] = str(e)[:80]
            logger.warning(f"[Fallback] Crossref failed  doi={doi}  {e}")

    # ── OPENALEX ──────────────────────────────────────────────────────────────
    if fallback_mode in (FALLBACK_NONE, FALLBACK_NO_CROSSREF):
        try:
            from apis.openalex_api import OpenAlexAPI
            api   = OpenAlexAPI(email=openalex_email)
            cites = api.get_citations(doi)
            api.close()
            if cites:
                result["openalex"] = cites
                result["data_sources"].append("openalex")
        except Exception as e:
            result["openalex_error"] = str(e)[:80]
            logger.warning(f"[Fallback] OpenAlex failed  doi={doi}  {e}")

    logger.info(
        f"[Fallback] mode={fallback_mode}  doi={doi}  "
        f"sources={result['data_sources']}"
    )
    return result

# ─────────────────────────────────────────────────────────────────────────────
# should_recheck()
# ─────────────────────────────────────────────────────────────────────────────

def should_recheck(last_checked_iso: Optional[str]) -> bool:
    """
    Return True if enough time has passed to warrant a new health check.

    Parameters
    ──────────
    last_checked_iso : ISO datetime string of last check, or None

    Returns
    ───────
    True  — recheck needed (interval elapsed or never checked)
    False — too soon, use cached status
    """
    if last_checked_iso is None:
        return True
    try:
        last = datetime.fromisoformat(last_checked_iso)
        now  = datetime.now(timezone.utc)
        # Make last timezone-aware if naive
        if last.tzinfo is None:
            from datetime import timezone as tz
            last = last.replace(tzinfo=tz.utc)
        elapsed = (now - last).total_seconds()
        return elapsed >= RECHECK_INTERVAL
    except Exception:
        return True


# ─────────────────────────────────────────────────────────────────────────────
# render_api_status_sidebar()  — Streamlit sidebar component
# ─────────────────────────────────────────────────────────────────────────────

def render_api_status_sidebar() -> None:
    """
    Render API status indicators in the Streamlit sidebar.
    Auto-rechecks every RECHECK_INTERVAL seconds.
    """
    import streamlit as st
    from core.session_manager import set_api_status

    st.markdown("**🔌 API Status**")

    api_status = st.session_state.get("api_status", {})
    last_checked = api_status.get("last_checked")

    # ── Auto-recheck if interval elapsed ─────────────────────────────────────
    needs_check = should_recheck(last_checked)

    if needs_check:
        with st.spinner("Checking APIs..."):
            statuses = get_all_statuses()
        for name, s in statuses.items():
            set_api_status(name, "online" if s.is_online else "offline")
        # Store response times in session
        st.session_state["api_response_ms"] = {
            name: s.response_ms for name, s in statuses.items()
        }
    else:
        # Use cached session state values
        statuses = {
            name: _mock_status(
                name,
                api_status.get(name, "unknown") == "online"
            )
            for name in ["crossref", "openalex"]
        }

    # ── Render indicators ─────────────────────────────────────────────────────
    response_ms = st.session_state.get("api_response_ms", {})

    for name, status in statuses.items():
        icon      = "🟢" if status.is_online else "🔴"
        label     = "Online" if status.is_online else "Offline"
        ms        = response_ms.get(name)
        ms_str    = f" ({ms:.0f}ms)" if ms else ""
        st.caption(f"{icon} **{name.capitalize()}**: {label}{ms_str}")

    # ── Fallback banner ───────────────────────────────────────────────────────
    fallback = determine_fallback(statuses)

    if fallback == FALLBACK_CACHE_ONLY:
        st.error("⚠️ Both APIs offline — using cached data only")
    elif fallback == FALLBACK_NO_OPENALEX:
        st.warning("⚠️ OpenAlex offline — citation data from Crossref only")
    elif fallback == FALLBACK_NO_CROSSREF:
        st.warning("⚠️ Crossref offline — metadata from OpenAlex only")

    # ── Manual recheck button ─────────────────────────────────────────────────
    if st.button("🔄 Recheck APIs", use_container_width=True,
                 key="btn_recheck_apis"):
        st.session_state["api_status"]["last_checked"] = None
        st.rerun()

    # ── Last checked info ─────────────────────────────────────────────────────
    if last_checked:
        try:
            dt  = datetime.fromisoformat(last_checked)
            ago = int((datetime.now(timezone.utc) -
                      dt.replace(tzinfo=timezone.utc
                                 if dt.tzinfo is None else dt.tzinfo)
                       ).total_seconds())
            st.caption(f"Last checked: {ago}s ago")
        except Exception:
            pass


def _mock_status(name: str, is_online: bool) -> APIStatus:
    """Create an APIStatus from session state (no live check)."""
    s = APIStatus(name)
    s.is_online = is_online
    return s


# ─────────────────────────────────────────────────────────────────────────────
# render_fallback_banner()  — Main area warning when fallback active
# ─────────────────────────────────────────────────────────────────────────────

def render_fallback_banner(fallback_mode: str) -> None:
    """Render a prominent warning banner in the main area."""
    import streamlit as st

    messages = {
        FALLBACK_NO_OPENALEX: (
            "⚠️ **OpenAlex is currently offline.**  "
            "Citation timelines and FWCI data unavailable. "
            "Using Crossref citation counts only."
        ),
        FALLBACK_NO_CROSSREF: (
            "⚠️ **Crossref is currently offline.**  "
            "Author and affiliation metadata limited. "
            "Using OpenAlex data only."
        ),
        FALLBACK_CACHE_ONLY: (
            "🔴 **Both APIs are offline.**  "
            "Showing cached data only. "
            "New papers cannot be enriched until connectivity is restored."
        ),
    }

    if fallback_mode in messages:
        st.warning(messages[fallback_mode])