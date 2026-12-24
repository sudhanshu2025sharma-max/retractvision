# ui/classification_page.py

import ast
import streamlit as st
import pandas as pd
from ui.theme import CLASSIFICATION_COLORS, COPE_COLORS, style_plotly


def render_classification_page(embedded: bool = False):
    if not embedded:
        st.title(":material/label: Retraction Classification")
        st.caption(
            "Breakdown of retraction reasons (misconduct vs. honest error), "
            "COPE categories, and auto-generated hypotheses."
        )

    df = st.session_state.get("df_summaries")

    if df is None or df.empty:
        st.info(
            "No analysis results yet. "
            "Run **Full Analysis** on Start & Upload first.",
            icon=":material/info:",
        )
        return

    # ── Summary metrics ──────────────────────────────────────────
    st.markdown("### :material/bar_chart: Classification Summary")

    total = len(df)
    bad_n     = int((df["classification"] == "Bad").sum())    if "classification" in df.columns else 0
    good_n    = int((df["classification"] == "Good").sum())   if "classification" in df.columns else 0
    neutral_n = int((df["classification"] == "Neutral").sum()) if "classification" in df.columns else 0

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Total Papers", total)
    col2.metric("Misconduct (Bad)", bad_n)
    col3.metric("Honest Error (Good)", good_n)
    col4.metric("Unclear (Neutral)", neutral_n)

    st.divider()

    # ── Classification & COPE Interactive Plotly Charts ───────────
    col_chart1, col_chart2 = st.columns(2)

    with col_chart1:
        st.markdown("**Classification Distribution**")
        try:
            import plotly.express as px
            chart_data = pd.DataFrame({
                "Category": ["Bad", "Good", "Neutral"],
                "Count":    [bad_n, good_n, neutral_n],
            })
            fig_c = px.bar(
                chart_data, x="Category", y="Count",
                color="Category", color_discrete_map=CLASSIFICATION_COLORS,
                text="Count",
            )
            fig_c.update_traces(textposition="outside", marker_line_width=0)
            style_plotly(fig_c, height=320)
            fig_c.update_layout(showlegend=False, margin=dict(t=20, b=20))
            st.plotly_chart(fig_c, use_container_width=True)
        except ImportError:
            chart_data = pd.DataFrame({"Category": ["Bad", "Good", "Neutral"], "Count": [bad_n, good_n, neutral_n]})
            st.bar_chart(chart_data.set_index("Category"))

    with col_chart2:
        st.markdown("**COPE Category Distribution**")
        if "primary_cope" in df.columns:
            cope_counts = df["primary_cope"].value_counts().reset_index()
            cope_counts.columns = ["COPE Category", "Count"]
            cope_counts = cope_counts.sort_values("Count", ascending=True)
            try:
                import plotly.express as px
                fig_cope = px.bar(
                    cope_counts, x="Count", y="COPE Category", orientation="h",
                    color="COPE Category", color_discrete_map=COPE_COLORS,
                    text="Count",
                )
                fig_cope.update_traces(textposition="outside", marker_line_width=0)
                style_plotly(fig_cope, height=320)
                fig_cope.update_layout(showlegend=False, margin=dict(t=20, b=20), yaxis_title="")
                st.plotly_chart(fig_cope, use_container_width=True)
            except ImportError:
                st.bar_chart(cope_counts.set_index("COPE Category"))
        else:
            st.info("COPE mapping not yet run.", icon=":material/info:")

    st.divider()

    # ── Filters ──────────────────────────────────────────────────
    st.markdown("### :material/filter_list: Filter Papers")

    col_f1, col_f2, col_f3 = st.columns(3)

    with col_f1:
        cls_filter = st.selectbox(
            "Classification",
            ["All", "Bad", "Good", "Neutral"],
        )
    with col_f2:
        cope_options = ["All"]
        if "primary_cope" in df.columns:
            cope_options += sorted(df["primary_cope"].dropna().unique().tolist())
        cope_filter = st.selectbox("COPE Category", cope_options)

    with col_f3:
        conf_filter = st.selectbox(
            "Confidence",
            ["All", "HIGH", "MEDIUM", "LOW"],
        )

    # Apply filters
    df_display = df.copy()

    if cls_filter != "All" and "classification" in df_display.columns:
        df_display = df_display[df_display["classification"] == cls_filter]

    if cope_filter != "All" and "primary_cope" in df_display.columns:
        df_display = df_display[df_display["primary_cope"] == cope_filter]

    if conf_filter != "All" and "confidence" in df_display.columns:
        df_display = df_display[df_display["confidence"] == conf_filter]

    st.caption(f"Showing {len(df_display)} of {total} papers")

    # ── Results table ─────────────────────────────────────────────
    display_cols = [c for c in [
        "record_id", "title", "pub_year", "retraction_year",
        "classification", "confidence", "final_source",
        "primary_cope", "cope_confidence",
        "trend_label", "concern_flag",
        "total_citations", "abstract_available",
    ] if c in df_display.columns]

    st.dataframe(
        df_display[display_cols],
        use_container_width=True,
        height=400,
        hide_index=True,
    )

    st.divider()

    # ── Paper detail & Manual Check ───────────────────────────────
    st.markdown("### :material/fact_check: Inspect & Verify Paper Reason")

    if "record_id" in df_display.columns:
        only_unverified = st.checkbox(
            "Show only papers not yet manually verified",
            value=False,
            key="cls_only_unverified",
        )
        check_df = df_display
        if only_unverified and "human_review_status" in check_df.columns:
            check_df = check_df[check_df["human_review_status"] != "Reviewed"]

        record_ids = check_df["record_id"].dropna().tolist()
        if record_ids:
            selected_id = st.selectbox("Select paper", record_ids, key="cls_select_paper")
            row = check_df[check_df["record_id"] == selected_id]

            if not row.empty:
                r = row.iloc[0]

                detail_col1, detail_col2 = st.columns(2)

                with detail_col1:
                    st.markdown(f"**Title:** {r.get('title','—')}")
                    st.markdown(f"**DOI:** `{r.get('doi_original','—')}`")
                    st.markdown(f"**Published:** {r.get('pub_year','—')}")
                    st.markdown(f"**Retracted:** {r.get('retraction_year','—')}")
                    st.markdown(f"**Subject:** {r.get('subject','—')}")

                with detail_col2:
                    st.markdown(f"**Classification:** {r.get('classification','—')}")
                    st.markdown(f"**Confidence:** {r.get('confidence','—')}")
                    st.markdown(f"**Source:** {r.get('final_source','—')}")
                    st.markdown(f"**COPE:** {r.get('primary_cope','—')}")
                    st.markdown(f"**Trend:** {r.get('trend_label','—')}")

                hyp = str(r.get("hypothesis_text",""))
                if hyp and hyp != "nan":
                    st.markdown("**Auto-generated Hypothesis:**")
                    st.success(hyp)

                kw = r.get("matched_keywords", [])
                if isinstance(kw, str) and kw.strip().startswith("["):
                    try:
                        kw = ast.literal_eval(kw)
                    except Exception:
                        kw = []
                if isinstance(kw, list) and kw:
                    st.markdown(
                        "**Matched keywords:** "
                        + " · ".join(f"`{k}`" for k in kw)
                    )

                from ui.manual_check import render_manual_reason_check
                render_manual_reason_check(r, key_prefix="cls_mc")
        else:
            st.success("All filtered papers have been manually verified.", icon=":material/check_circle:")

    # ── Export ────────────────────────────────────────────────────
    st.divider()
    csv = df_display.to_csv(index=False, encoding="utf-8-sig")
    st.download_button(
        "Download Filtered Results",
        icon=":material/download:",
        data=csv,
        file_name="classification_results.csv",
        mime="text/csv",
    )