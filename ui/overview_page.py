"""
ui/overview_page.py
Step 27: Main overview dashboard page
"""

import streamlit as st
from visualisation.summary_charts import (
    render_metric_cards,
    render_retractions_by_year_chart,
    render_institution_chart,
    render_classification_donut,
    render_cope_breakdown,
    render_trend_distribution,
)


def render_overview_page():
    st.title(":material/analytics: RetractVision — Overview")
    st.caption(
        "Summary statistics and charts for the full retracted paper dataset."
    )

    df_summaries = st.session_state.get("df_summaries")
    df_raw       = st.session_state.get("df_raw")

    if df_summaries is None or df_summaries.empty:
        st.info(
            "No analysis results found. "
            "Upload a CSV or load the 50-record demo on Start & Upload.",
            icon=":material/info:",
        )
        return

    # ── Metric cards ─────────────────────────────────────────────
    render_metric_cards(df_summaries, df_raw)
    st.divider()

    # ── Row 1: Year chart + Classification donut ──────────────────
    col1, col2 = st.columns([2, 1])
    with col1:
        render_retractions_by_year_chart(df_summaries)
    with col2:
        render_classification_donut(df_summaries)

    st.divider()

    # ── Row 2: Institution + COPE breakdown ───────────────────────
    col3, col4 = st.columns(2)
    with col3:
        render_institution_chart(df_summaries, top_n=15)
    with col4:
        render_cope_breakdown(df_summaries)

    st.divider()

    # ── Row 3: Trend distribution (full width) ────────────────────
    render_trend_distribution(df_summaries)