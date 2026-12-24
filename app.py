# app.py — Streamlined, user-friendly RetractVision entry point
from __future__ import annotations

import pandas as pd
import streamlit as st

from core.config          import PAGE_ICON, PAGE_LAYOUT, PAGE_TITLE, SIDEBAR_STATE
from core.cache_manager   import cache_clear, cache_stats, init_db
from core.session_manager import get_session_summary, init_session_state
from processing.pipeline_runner import RESULTS_FILE
from ui.review_queue_page import render_review_queue_page
from ui.sidebar           import render_sidebar
from ui.theme             import CLASSIFICATION_COLORS, TREND_COLORS, inject_theme, render_hero, style_plotly
from ui.upload_page       import SAMPLE_RW_PATH, load_sample_demo, load_saved_results, render_upload_page

# ── 1. Page config — MUST be first ───────────────────────────────────────────
st.set_page_config(
    page_title            = PAGE_TITLE,
    page_icon             = PAGE_ICON,
    layout                = PAGE_LAYOUT,
    initial_sidebar_state = SIDEBAR_STATE,
)

# ── 2. Init DB + session + editorial theme ───────────────────────────────────
init_db()
init_session_state()
inject_theme()

# ── 3. Sidebar navigation ─────────────────────────────────────────────────────
current_page = render_sidebar()


def _render_no_results_guard(page_title: str) -> None:
    """Friendly empty state with 1-click navigation, 50-record demo, or saved-results loading."""
    st.title(page_title)
    st.info(
        "No analysis results are loaded yet. Upload a Retraction Watch CSV or load the "
        "50-record Retraction Watch demo on **Start & Upload**.",
        icon=":material/info:",
    )
    has_demo = SAMPLE_RW_PATH.exists()
    has_saved = RESULTS_FILE.exists()
    col_specs = 1 + int(has_demo) + int(has_saved)
    cols = st.columns(col_specs)
    idx = 0
    with cols[idx]:
        if st.button(
            "Go to Start & Upload",
            icon=":material/upload_file:",
            type="primary",
            use_container_width=True,
        ):
            st.session_state["_nav_override"] = ":material/upload_file: Start & Upload"
            st.rerun()
    if has_demo:
        idx += 1
        with cols[idx]:
            if st.button(
                "Load 50-Record Demo",
                icon=":material/dataset:",
                use_container_width=True,
            ):
                if load_sample_demo():
                    st.session_state["_nav_override"] = ":material/upload_file: Start & Upload"
                    st.rerun()
    if has_saved:
        idx += 1
        with cols[idx]:
            if st.button(
                "Load Saved Results",
                icon=":material/folder_open:",
                use_container_width=True,
            ):
                if load_saved_results():
                    st.rerun()
    st.stop()


# ── PAGE 1: START & UPLOAD ────────────────────────────────────────────────────
if current_page == ":material/upload_file: Start & Upload":
    render_upload_page()


# ── PAGE 2: RESULTS DASHBOARD ─────────────────────────────────────────────────
elif current_page == ":material/analytics: Results Dashboard":
    df_sum = st.session_state.get("df_summaries")
    if df_sum is None or df_sum.empty:
        _render_no_results_guard(":material/analytics: Results Dashboard")

    df = df_sum
    if "classification" not in df.columns or df["classification"].isna().all():
        from processing.classifier import classify_dataframe
        df = classify_dataframe(df)
        st.session_state["df_summaries"] = df

    render_hero(
        kicker="Interactive Analytics",
        title="Results Dashboard",
        subtitle=f"Showing verified post-retraction timelines, velocity shifts, and COPE classifications for {len(df):,} retracted papers.",
        icon_name="graph-up",
    )

    # ── Top-level KPIs ────────────────────────────────────────────────────────
    bad_n     = int((df["classification"] == "Bad").sum())     if "classification" in df.columns else 0
    good_n    = int((df["classification"] == "Good").sum())    if "classification" in df.columns else 0
    neutral_n = int((df["classification"] == "Neutral").sum()) if "classification" in df.columns else 0
    concern_n = int(df["concern_flag"].sum())                  if "concern_flag"   in df.columns else 0

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Papers",        f"{len(df):,}")
    c2.metric("Misconduct",    f"{bad_n:,}",     help="Fraud, plagiarism, fabrication, etc.")
    c3.metric("Honest Error",  f"{good_n:,}",    help="Genuine mistake without misconduct.")
    c4.metric("Unclear",       f"{neutral_n:,}", help="Mixed or unclear retraction reason.")
    c5.metric("Still Cited",   f"{concern_n:,}", help="Still gaining citations after retraction.")

    st.divider()

    tab_trends, tab_reasons, tab_concern, tab_data = st.tabs([
        ":material/trending_up: Overview & Citation Trends",
        ":material/label: Retraction Reasons",
        ":material/warning: Papers of Concern",
        ":material/table_chart: All Data & Export",
    ])

    colour_map = CLASSIFICATION_COLORS
    trend_colour_map = TREND_COLORS

    # ── TAB 1: Overview & Citation Trends ─────────────────────────────────────
    with tab_trends:
        col_left, col_right = st.columns(2)

        with col_left:
            st.subheader("Why were papers retracted?")
            if "classification" in df.columns:
                cls_counts = df["classification"].replace({
                    "Bad": "Misconduct (Bad)",
                    "Good": "Honest Error (Good)",
                    "Neutral": "Unclear (Neutral)",
                }).value_counts().reset_index()
                cls_counts.columns = ["Reason", "Count"]
                try:
                    import plotly.express as px
                    fig = px.pie(
                        cls_counts, names="Reason", values="Count",
                        color="Reason",
                        color_discrete_map={
                            "Misconduct (Bad)": CLASSIFICATION_COLORS["Bad"],
                            "Honest Error (Good)": CLASSIFICATION_COLORS["Good"],
                            "Unclear (Neutral)": CLASSIFICATION_COLORS["Neutral"],
                        },
                        hole=0.58,
                    )
                    fig.update_traces(
                        textinfo="percent+value",
                        marker=dict(line=dict(color="#FFFFFF", width=2)),
                    )
                    fig.add_annotation(
                        text=f"<b>{len(df):,}</b><br><span style='font-size:11px;color:#64748B'>Papers</span>",
                        x=0.5, y=0.5, showarrow=False, font=dict(size=20, color="#0F172A"),
                    )
                    style_plotly(fig, height=360)
                    fig.update_layout(margin=dict(t=15, b=15, l=10, r=10), legend=dict(orientation="h", y=-0.12))
                    st.plotly_chart(fig, use_container_width=True)
                except ImportError:
                    st.dataframe(cls_counts, use_container_width=True, hide_index=True)

        with col_right:
            st.subheader("What happened to citations?")
            if "trend_code" in df.columns:
                trend_counts = df["trend_code"].value_counts().reset_index()
                trend_counts.columns = ["Trend", "Count"]
                try:
                    import plotly.express as px
                    fig3 = px.bar(
                        trend_counts, x="Trend", y="Count",
                        color="Trend", color_discrete_map=trend_colour_map,
                        text="Count",
                    )
                    fig3.update_traces(textposition="outside", marker_line_width=0)
                    style_plotly(fig3, height=360)
                    fig3.update_layout(showlegend=False, margin=dict(t=20, b=20))
                    st.plotly_chart(fig3, use_container_width=True)
                except ImportError:
                    st.dataframe(trend_counts, use_container_width=True, hide_index=True)

        st.divider()
        st.subheader("Citation speed: before vs. after retraction")
        st.caption(
            "Papers plotted **above** the dashed diagonal are accumulating citations *faster* after retraction than before."
        )
        vel_df = (
            df[df["pre_velocity"].notna() & df["post_velocity"].notna()].copy()
            if "pre_velocity" in df.columns and "post_velocity" in df.columns
            else pd.DataFrame()
        )
        if vel_df.empty:
            st.info("No citation velocity data available.", icon=":material/info:")
        else:
            try:
                import plotly.express as px
                hover = [c for c in ["title", "pub_year", "retraction_year", "classification", "trend_label"] if c in vel_df.columns]
                fig4 = px.scatter(
                    vel_df,
                    x="pre_velocity", y="post_velocity",
                    color="classification" if "classification" in vel_df.columns else "trend_code",
                    color_discrete_map=colour_map if "classification" in vel_df.columns else trend_colour_map,
                    hover_data=hover,
                    labels={
                        "pre_velocity": "Before retraction (citations/year)",
                        "post_velocity": "After retraction (citations/year)",
                    },
                )
                fig4.update_traces(marker=dict(size=10, opacity=0.88, line=dict(width=1, color="#FFFFFF")))
                max_v = max(vel_df["pre_velocity"].max(), vel_df["post_velocity"].max(), 1)
                fig4.add_shape(
                    type="path",
                    path=f"M 0,0 L 0,{max_v} L {max_v},{max_v} Z",
                    fillcolor="rgba(185, 28, 28, 0.04)",
                    line=dict(width=0),
                    layer="below",
                )
                fig4.add_shape(type="line", x0=0, y0=0, x1=max_v, y1=max_v, line=dict(color="#64748B", dash="dash", width=1.5))
                fig4.add_annotation(
                    x=max_v * 0.25, y=max_v * 0.88,
                    text="Faster After Retraction Zone",
                    showarrow=False,
                    font=dict(size=11, color="#B91C1C"),
                )
                style_plotly(fig4, height=450)
                st.plotly_chart(fig4, use_container_width=True)
            except ImportError:
                st.dataframe(vel_df[["title", "pre_velocity", "post_velocity"]].head(20), use_container_width=True)

    # ── TAB 2: Retraction Reasons & COPE ──────────────────────────────────────
    with tab_reasons:
        from ui.classification_page import render_classification_page
        render_classification_page(embedded=True)

    # ── TAB 3: Papers of Concern ──────────────────────────────────────────────
    with tab_concern:
        st.subheader(":material/warning: Papers still gaining citations after retraction")
        concern_df = df[df["concern_flag"] == True].copy() if "concern_flag" in df.columns else pd.DataFrame()
        if concern_df.empty:
            st.success(
                "No papers flagged — none appear to be gaining citations post-retraction.",
                icon=":material/check_circle:",
            )
        else:
            st.warning(
                f"**{len(concern_df):,} paper(s)** are still gaining citations after retraction.",
                icon=":material/warning:",
            )
            display = [c for c in [
                "record_id", "title", "pub_year", "retraction_year",
                "pre_velocity", "post_velocity", "total_citations",
                "classification", "trend_label",
            ] if c in concern_df.columns]
            st.dataframe(
                concern_df[display].sort_values("post_velocity", ascending=False)
                if "post_velocity" in concern_df.columns else concern_df[display],
                use_container_width=True,
                hide_index=True,
            )
            st.caption(":material/lightbulb: Tip: Open **Paper Explorer** in the sidebar to inspect any paper's full timeline.")

    # ── TAB 4: All Data & Export ──────────────────────────────────────────────
    with tab_data:
        st.subheader("Full Results Table")
        all_cols = df.columns.tolist()
        default_cols = [c for c in [
            "record_id", "title", "pub_year", "retraction_year",
            "classification", "confidence", "trend_label", "concern_flag",
            "pre_total", "post_total", "total_citations",
        ] if c in all_cols]
        selected = st.multiselect("Columns to display", options=all_cols, default=default_cols, key="ca_col_select")
        if selected:
            st.dataframe(df[selected], use_container_width=True, hide_index=True)

        csv_bytes = df.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")
        st.download_button(
            "Download Full Results as CSV",
            icon=":material/download:",
            data=csv_bytes,
            file_name="retractvision_analysis.csv",
            mime="text/csv",
            key="dl_analysis",
        )


# ── PAGE 3: PAPER EXPLORER ────────────────────────────────────────────────────
elif current_page == ":material/search: Paper Explorer":
    if st.session_state.get("df_summaries") is None and st.session_state.get("df_processed") is None:
        _render_no_results_guard(":material/search: Paper Explorer")
    render_hero(
        kicker="Single-Record Deep Dive",
        title="Paper Explorer",
        subtitle="Inspect an individual paper's annual citation timeline, retraction notice details, COPE mapping, and manual verification.",
        icon_name="graph-up",
    )
    from ui.paper_detail_page import render_paper_detail_page
    render_paper_detail_page()


# ── PAGE 4: REVIEW QUEUE ──────────────────────────────────────────────────────
elif current_page == ":material/fact_check: Review Queue":
    if st.session_state.get("df_summaries") is None:
        _render_no_results_guard(":material/fact_check: Review Queue")
    render_review_queue_page()


# ── PAGE 5: SETTINGS & HELP ───────────────────────────────────────────────────
elif current_page == ":material/settings: Settings & Help":
    render_hero(
        kicker="System & Reference",
        title="Settings & Help",
        subtitle="Inspect local cache storage, review definitions, and view active API endpoints.",
        icon_name="database",
    )

    tab_cache, tab_glossary, tab_about = st.tabs([
        ":material/storage: Cache & Storage",
        ":material/menu_book: Glossary",
        ":material/info: About & Config",
    ])

    with tab_cache:
        st.subheader("Saved API Results (30-Day Local Cache)")
        try:
            stats = cache_stats()
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Total Saved",  f"{stats.get('total_cached', 0):,}")
            c2.metric("Crossref",     f"{stats.get('crossref_count', 0):,}")
            c3.metric("OpenAlex",     f"{stats.get('openalex_count', 0):,}")
            c4.metric("Expired",      f"{stats.get('expired_count', 0):,}")
        except Exception:
            st.warning("Could not load cache information.", icon=":material/warning:")

        col1, col2 = st.columns(2)
        with col1:
            if st.button("Remove Expired Only", icon=":material/delete_sweep:", use_container_width=True):
                n = cache_clear(expired_only=True)
                st.success(f"Removed {n} expired entries.", icon=":material/check_circle:")
        with col2:
            if st.button("Clear Entire Cache", icon=":material/delete_forever:", use_container_width=True):
                import sqlite3
                conn = sqlite3.connect("data/cache/cache.db")
                n = conn.execute("SELECT COUNT(*) FROM api_cache").fetchone()[0]
                conn.execute("DELETE FROM api_cache")
                conn.commit()
                conn.close()
                st.success(f"Cleared {n} saved entries.", icon=":material/check_circle:")
                st.rerun()

    with tab_glossary:
        st.markdown("""
        | Term | Plain-English meaning |
        |------|-----------------------|
        | **Retraction** | A paper that has been officially withdrawn and should no longer be trusted or cited. |
        | **Misconduct (Bad)** | Retracted due to fraud, data fabrication, or plagiarism. |
        | **Honest Error (Good)** | Retracted due to a genuine mistake without ill intent. |
        | **Unclear (Neutral)** | Retraction reason is mixed or unclear. |
        | **Pre / Post-retraction velocity** | Average citations per year before vs. after retraction. |
        | **Concern flag** | Paper is still gaining citations at a concerning rate after retraction. |
        | **CEASED / DECLINING / INCREASING** | Whether citations stopped, slowed down, or kept growing after retraction. |
        """)

    with tab_about:
        st.markdown(f"""
        **{st.session_state.get("app_name", "RetractVision")}** v{st.session_state.get("app_version", "—")}
        analyses post-retraction citation behavior using **Retraction Watch** exports, **Crossref**, and **OpenAlex**.
        """)
        with st.expander("Technical Configuration & Session State", icon=":material/build:", expanded=False):
            from core.config import API_MAX_RETRIES, API_TIMEOUT, BATCH_SIZE, CROSSREF_BASE, OPENALEX_BASE
            st.json({
                "CROSSREF_BASE": CROSSREF_BASE,
                "OPENALEX_BASE": OPENALEX_BASE,
                "API_TIMEOUT": API_TIMEOUT,
                "API_MAX_RETRIES": API_MAX_RETRIES,
                "BATCH_SIZE": BATCH_SIZE,
            })
            for k, v in get_session_summary().items():
                st.text(f"{k:<26} : {v}")


else:
    render_upload_page()
