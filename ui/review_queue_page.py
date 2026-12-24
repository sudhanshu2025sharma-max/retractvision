"""
ui/review_queue_page.py
Step 26: Human Review Queue UI

Full review workflow:
  - Paper cards with context
  - Bad / Good / Neutral (confirmed) / Skip / Flag buttons
  - Progress tracker
  - Reviewer notes
  - Export reviewed results
"""

from __future__ import annotations

import streamlit as st
import pandas as pd
from datetime import datetime
from ui.theme import render_hero, render_pill

from processing.review_queue_builder import (
    queue_summary,
    load_review_queue,
    build_review_queue,
    REVIEW_QUEUE_PATH,
)
from processing.review_engine import (
    apply_override,
    apply_skip,
    apply_flag,
    save_decisions,
    load_decisions,
    save_results,
    get_review_stats,
    apply_all_saved_decisions,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_queue() -> pd.DataFrame | None:
    """Get review queue from session state or disk."""
    df_queue = st.session_state.get("df_review_queue")
    if df_queue is None or (hasattr(df_queue, "empty") and df_queue.empty):
        df_queue = load_review_queue()
    return df_queue


def _get_summaries() -> pd.DataFrame | None:
    """Get df_summaries from session state."""
    return st.session_state.get("df_summaries")


def _save_decision_to_state(record_id: str, decision: str, note: str):
    """Persist a single decision to session state decisions dict."""
    if "review_decisions" not in st.session_state:
        st.session_state.review_decisions = load_decisions()

    st.session_state.review_decisions[record_id] = {
        "decision":  decision,
        "note":      note,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    save_decisions(st.session_state.review_decisions)


def _apply_and_save(record_id: str, decision: str, note: str):
    """Apply decision → update df_summaries → save results.csv."""
    df = _get_summaries()
    if df is None:
        st.error("df_summaries not found in session state.")
        return

    df = apply_override(df, record_id, decision, note)
    st.session_state.df_summaries = df

    # Rebuild review queue from updated df_summaries
    st.session_state.df_review_queue = build_review_queue(df)

    # Persist decision
    _save_decision_to_state(record_id, decision, note)

    # Save results.csv
    save_results(df)


def _apply_skip_and_save(record_id: str):
    df = _get_summaries()
    if df is None:
        return
    df = apply_skip(df, record_id)
    st.session_state.df_summaries = df
    _save_decision_to_state(record_id, "Skipped", "")


def _apply_flag_and_save(record_id: str, note: str):
    df = _get_summaries()
    if df is None:
        return
    df = apply_flag(df, record_id, note)
    st.session_state.df_summaries = df
    _save_decision_to_state(record_id, "Flagged", note)


# ---------------------------------------------------------------------------
# Priority colour helpers
# ---------------------------------------------------------------------------

PRIORITY_COLOURS = {
    "High":   "[HIGH]",
    "Medium": "[MED]",
    "Low":    "[LOW]",
}

DECISION_COLOURS = {
    "Bad":     "Bad",
    "Good":    "Good",
    "Neutral": "Neutral",
    "Skipped": "Skipped",
    "Flagged": "Flagged",
}

COPE_BADGE_COLOURS = {
    "Research Misconduct (Systemic)":   "red",
    "Research Misconduct":              "red",
    "Publisher/Editorial Error":        "orange",
    "Unreliable Findings (Honest)":     "green",
    "Authorship Issues":                "blue",
    "Redundant Publication":            "violet",
    "Undisclosed Conflict of Interest": "orange",
    "Legal/Ethical Issue":              "red",
    "Unclassified":                     "gray",
}


# ---------------------------------------------------------------------------
# Main render
# ---------------------------------------------------------------------------

def render_review_queue_page():
    render_hero(
        kicker="Human-in-the-Loop Verification",
        title="Review Queue",
        subtitle="Audit unclear (Neutral) retraction notices, inspect automated reasoning, and persist manual classification overrides.",
        icon_name="clipboard-check",
    )

    # ── Load data ────────────────────────────────────────────────
    df_queue    = _get_queue()
    df_summaries = _get_summaries()

    if df_queue is None or df_queue.empty:
        st.info(
            "No papers currently in the review queue. "
            "Run **Full Analysis** on Start & Upload first.",
            icon=":material/info:",
        )
        return

    if df_summaries is None or df_summaries.empty:
        st.warning(
            "Active summaries not found in session state. Please re-run the analysis.",
            icon=":material/warning:",
        )
        return

    # Restore any previously saved decisions on load
    if "review_decisions_loaded" not in st.session_state:
        saved = load_decisions()
        if saved:
            st.session_state.df_summaries = apply_all_saved_decisions(
                df_summaries
            )
            st.session_state.review_decisions = saved
            st.session_state.review_decisions_loaded = True

    decisions = st.session_state.get("review_decisions", {})

    # ── Progress bar ─────────────────────────────────────────────
    stats = get_review_stats(df_summaries)
    total_q = len(df_queue)
    done    = len(decisions)
    pct     = min(done / total_q * 100, 100) if total_q > 0 else 0

    st.markdown("### :material/analytics: Review Progress")
    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Total",     total_q)
    col2.metric("Reviewed",  sum(1 for d in decisions.values()
                                    if d.get("decision") in {"Bad","Good","Neutral"}))
    col3.metric("Skipped",   sum(1 for d in decisions.values()
                                    if d.get("decision") == "Skipped"))
    col4.metric("Flagged",   sum(1 for d in decisions.values()
                                    if d.get("decision") == "Flagged"))
    col5.metric("Remaining", max(total_q - done, 0))

    st.progress(pct / 100, text=f"{pct:.0f}% complete")
    st.divider()

    # ── Filters ──────────────────────────────────────────────────
    col_f1, col_f2, col_f3 = st.columns(3)

    with col_f1:
        priority_filter = st.selectbox(
            "Priority", ["All", "High", "Medium", "Low"]
        )
    with col_f2:
        status_filter = st.selectbox(
            "Review status",
            ["All", "Pending", "Reviewed", "Skipped", "Flagged"]
        )
    with col_f3:
        search_term = st.text_input("Search title / reason", "")

    # ── Apply filters ─────────────────────────────────────────────
    df_display = df_queue.copy()

    # Enrich queue with current decision status
    df_display["current_decision"] = df_display["record_id"].apply(
        lambda rid: decisions.get(str(rid).strip(), {}).get("decision", "Pending")
    )

    if priority_filter != "All":
        df_display = df_display[
            df_display["review_priority"] == priority_filter
        ]

    if status_filter != "All":
        df_display = df_display[
            df_display["current_decision"] == status_filter
        ]

    if search_term:
        term_lower = search_term.lower()
        title_match  = df_display.get("title", pd.Series(dtype=str))\
                                  .fillna("").str.lower().str.contains(term_lower)
        reason_match = df_display.get("retraction_reason_raw",
                                      pd.Series(dtype=str))\
                                  .fillna("").str.lower().str.contains(term_lower)
        df_display = df_display[title_match | reason_match]

    st.caption(f"Showing **{len(df_display)}** of **{total_q}** papers")

    if df_display.empty:
        st.info("No papers match the current filters.")
        st.divider()

    # ── Paper cards ───────────────────────────────────────────────
    for _, row in df_display.iterrows():
        record_id = str(row.get("record_id", ""))
        existing  = decisions.get(record_id, {})
        current_decision = existing.get("decision", "Pending")

        # Card header colour based on priority
        priority = row.get("review_priority", "Low")
        icon     = PRIORITY_COLOURS.get(priority, "[LOW]")
        dec_icon = DECISION_COLOURS.get(current_decision, "Pending")

        title = str(row.get("title", "Untitled"))[:120]
        label = f"{icon} [{dec_icon}] **{record_id}** — {title}"

        with st.expander(label, expanded=(current_decision == "Pending")):

            # ── Paper metadata ────────────────────────────────
            meta_col1, meta_col2, meta_col3 = st.columns(3)
            with meta_col1:
                st.markdown(f"**Published:** {row.get('pub_year','—')}")
                st.markdown(f"**Retracted:** {row.get('retraction_year','—')}")
                st.markdown(f"**Subject:** {row.get('subject','—')}")
            with meta_col2:
                st.markdown(f"**Total citations:** {row.get('total_citations','—')}")
                st.markdown(f"**Concern flag:** {'Yes (Rising)' if row.get('concern_flag') else 'No'}")
                st.markdown(f"**Citation trend:** {row.get('trend_label','—')}")
            with meta_col3:
                cope_cat = str(row.get("primary_cope", "Unclassified"))
                cope_col = COPE_BADGE_COLOURS.get(cope_cat, "gray")
                st.markdown("**COPE category:**")
                st.markdown(f":{cope_col}[{cope_cat}]")
                st.markdown(f"**Confidence:** {row.get('confidence','—')}")

            st.divider()

            # ── Retraction reason ─────────────────────────────
            st.markdown("**:material/gavel: Retraction Reason:**")
            reason = str(row.get("retraction_reason_raw", "Not recorded"))
            # Format semicolon-separated reasons as bullets
            parts = [p.strip() for p in reason.replace("+", ";").split(";")
                     if p.strip()]
            if parts:
                for part in parts:
                    st.markdown(f"  - {part}")
            else:
                st.markdown(f"  {reason}")

            # ── Hypothesis ────────────────────────────────────
            hyp = str(row.get("hypothesis_text", ""))
            if hyp and hyp != "nan":
                st.markdown("**:material/science: Auto-generated Hypothesis:**")
                st.info(hyp, icon=":material/info:")

            # ── Matched keywords ──────────────────────────────
            kw = row.get("matched_keywords", [])
            if isinstance(kw, list) and kw:
                st.markdown(
                    "**Keywords matched:** "
                    + " · ".join(f"`{k}`" for k in kw)
                )
            elif isinstance(kw, str) and kw not in ("", "[]", "nan"):
                st.markdown(f"**Keywords matched:** `{kw}`")

            st.divider()

            # ── Current decision status ───────────────────────
            if current_decision not in ("Pending",):
                st.success(
                    f"**Current decision:** {current_decision}"
                    + (f" — *{existing.get('note','')}*"
                       if existing.get("note") else ""),
                    icon=":material/check_circle:",
                )

            # ── Reviewer note ─────────────────────────────────
            note_key = f"note_{record_id}"
            reviewer_note = st.text_area(
                "Reviewer note (optional)",
                value=existing.get("note", ""),
                key=note_key,
                height=80,
                placeholder="Add context for this decision...",
            )

            # ── Action buttons ────────────────────────────────
            btn_col1, btn_col2, btn_col3, btn_col4, btn_col5 = st.columns(5)

            with btn_col1:
                if st.button(
                    "Bad",
                    icon=":material/report:",
                    key=f"bad_{record_id}",
                    use_container_width=True,
                    type="primary" if current_decision == "Bad" else "secondary",
                ):
                    _apply_and_save(record_id, "Bad", reviewer_note)
                    st.toast(f"Marked {record_id} as Misconduct (Bad)")
                    st.rerun()

            with btn_col2:
                if st.button(
                    "Good",
                    icon=":material/verified:",
                    key=f"good_{record_id}",
                    use_container_width=True,
                    type="primary" if current_decision == "Good" else "secondary",
                ):
                    _apply_and_save(record_id, "Good", reviewer_note)
                    st.toast(f"Marked {record_id} as Honest Error (Good)")
                    st.rerun()

            with btn_col3:
                if st.button(
                    "Neutral",
                    icon=":material/help_outline:",
                    key=f"neutral_{record_id}",
                    use_container_width=True,
                    type="primary" if current_decision == "Neutral" else "secondary",
                ):
                    _apply_and_save(record_id, "Neutral", reviewer_note)
                    st.toast(f"Confirmed {record_id} as Neutral")
                    st.rerun()

            with btn_col4:
                if st.button(
                    "Skip",
                    icon=":material/skip_next:",
                    key=f"skip_{record_id}",
                    use_container_width=True,
                ):
                    _apply_skip_and_save(record_id)
                    st.toast(f"Skipped {record_id}")
                    st.rerun()

            with btn_col5:
                if st.button(
                    "Flag",
                    icon=":material/flag:",
                    key=f"flag_{record_id}",
                    use_container_width=True,
                ):
                    _apply_flag_and_save(record_id, reviewer_note)
                    st.toast(f"Flagged {record_id} for second opinion")
                    st.rerun()

    # ── Export section ────────────────────────────────────────────
    st.divider()
    st.markdown("### :material/download: Export")

    exp_col1, exp_col2 = st.columns(2)

    with exp_col1:
        # Export full reviewed results
        df_final = _get_summaries()
        if df_final is not None and not df_final.empty:
            csv_results = df_final.to_csv(index=False, encoding="utf-8-sig")
            st.download_button(
                label="Download Full Results CSV",
                icon=":material/download:",
                data=csv_results,
                file_name="results_reviewed.csv",
                mime="text/csv",
                use_container_width=True,
            )

    with exp_col2:
        # Export review queue only
        if df_queue is not None and not df_queue.empty:
            csv_queue = df_queue.to_csv(index=False, encoding="utf-8-sig")
            st.download_button(
                label="Download Review Queue CSV",
                icon=":material/download:",
                data=csv_queue,
                file_name="review_queue.csv",
                mime="text/csv",
                use_container_width=True,
            )

    # ── Decision log ──────────────────────────────────────────────
    if decisions:
        with st.expander(f"Decision log ({len(decisions)} entries)", icon=":material/history:"):
            log_rows = [
                {
                    "record_id": rid,
                    "decision":  d.get("decision", ""),
                    "note":      d.get("note", ""),
                    "timestamp": d.get("timestamp", ""),
                }
                for rid, d in decisions.items()
            ]
            st.dataframe(
                pd.DataFrame(log_rows),
                use_container_width=True,
                hide_index=True,
            )