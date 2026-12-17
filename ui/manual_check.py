# ui/manual_check.py — Reusable Manual Reason Check Layer
from __future__ import annotations

from datetime import datetime
import pandas as pd
import streamlit as st

from processing.review_engine import (
    apply_override,
    load_decisions,
    save_decisions,
    save_results,
)
from processing.review_queue_builder import build_review_queue

LABEL_MAP = {
    "Bad":     "Misconduct (Bad)",
    "Good":    "Honest Error (Good)",
    "Neutral": "Unclear / Mixed (Neutral)",
}
OPTIONS = ["Bad", "Good", "Neutral"]


def _persist_manual_check(record_id: str, decision: str, note: str) -> bool:
    """Apply manual verification/override to session state and disk."""
    df = st.session_state.get("df_summaries")
    if df is None or df.empty:
        return False

    updated_df = apply_override(df.copy(), record_id, decision, note)
    st.session_state["df_summaries"] = updated_df
    if st.session_state.get("df_processed") is not None:
        st.session_state["df_processed"] = updated_df

    st.session_state["df_review_queue"] = build_review_queue(updated_df)

    if "review_decisions" not in st.session_state:
        st.session_state["review_decisions"] = load_decisions()
    st.session_state["review_decisions"][record_id] = {
        "decision":  decision,
        "note":      note,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    save_decisions(st.session_state["review_decisions"])
    save_results(updated_df)
    return True


def render_manual_reason_check(row: pd.Series, key_prefix: str = "mc") -> None:
    """
    Render a clean Manual Reason Check card for a single paper so users
    can verify whether the auto-classified retraction reason is correct
    or change it.
    """
    record_id = str(row.get("record_id", ""))
    if not record_id or record_id in ("None", "nan"):
        return

    current_cls = str(row.get("classification", "Neutral"))
    if current_cls not in OPTIONS:
        current_cls = "Neutral"

    review_status = str(row.get("human_review_status", "Pending"))
    raw_reason = str(row.get("retraction_reason_raw", "—"))
    if raw_reason in ("None", "nan", ""):
        raw_reason = "No retraction reason text provided."

    with st.container(border=True):
        st.markdown("#### :material/fact_check: Manual Reason Check")
        st.caption(
            "Verify whether the automated classification matches the original retraction reason, "
            "or update it if needed."
        )

        if review_status == "Reviewed":
            st.success(
                f"Manually verified as **{LABEL_MAP.get(current_cls, current_cls)}**.",
                icon=":material/check_circle:",
            )
        else:
            st.info(
                f"Auto-classified as **{LABEL_MAP.get(current_cls, current_cls)}** "
                f"(Confidence: `{row.get('confidence', '—')}`).",
                icon=":material/info:",
            )

        st.markdown("**Original Retraction Reason:**")
        st.text(raw_reason)

        col_sel, col_note = st.columns([1, 1.4])
        with col_sel:
            selected = st.radio(
                "Select correct classification",
                options=OPTIONS,
                index=OPTIONS.index(current_cls),
                format_func=lambda x: LABEL_MAP[x],
                key=f"{key_prefix}_cls_{record_id}",
            )
        with col_note:
            note = st.text_input(
                "Reviewer note (optional)",
                placeholder="e.g. Confirmed fraud from notice text",
                key=f"{key_prefix}_note_{record_id}",
            )

        is_changed = selected != current_cls
        btn_label = "Save Updated Reason" if is_changed else "Confirm as Correct"
        btn_icon = ":material/save:" if is_changed else ":material/check:"

        if st.button(
            btn_label,
            icon=btn_icon,
            type="primary" if is_changed else "secondary",
            use_container_width=True,
            key=f"{key_prefix}_save_{record_id}",
        ):
            if _persist_manual_check(record_id, selected, note):
                st.toast(f"Saved: {record_id} → {LABEL_MAP[selected]}")
                st.rerun()
            else:
                st.error("Could not save decision: no active summary dataset found.")
