"""
ui/paper_detail_page.py
Paper Detail Explorer — full citation timeline, retraction details,
classification, hypothesis, and COPE mapping for a single paper.
"""

from __future__ import annotations

import ast
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from ui.theme import render_pill, style_plotly


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _safe(val, fallback="—"):
    if val is None:
        return fallback
    s = str(val).strip()
    return s if s and s.lower() not in ("none", "nan", "") else fallback


def _parse_list(val) -> list:
    """Parse a list stored as string (from CSV round-trip)."""
    if isinstance(val, list):
        return val
    if isinstance(val, str) and val.startswith("["):
        try:
            return ast.literal_eval(val)
        except Exception:
            return [val]
    if isinstance(val, str) and val not in ("", "nan"):
        return [val]
    return []


def _parse_timeline(val) -> dict:
    """Parse timeline dict stored as string."""
    if isinstance(val, dict):
        return val
    if isinstance(val, str) and val.startswith("{"):
        try:
            return ast.literal_eval(val)
        except Exception:
            return {}
    return {}


def _classification_badge(cls: str) -> str:
    variants = {
        "Bad":     ("Misconduct (Bad)", "bad", "exclamation-triangle"),
        "Good":    ("Honest Error (Good)", "good", "check-circle"),
        "Neutral": ("Unclear (Neutral)", "neutral", "clock"),
    }
    label, var, ic = variants.get(cls, (str(cls), "neutral", "clock"))
    return render_pill(label, variant=var, icon_name=ic)


def _confidence_badge(conf: str) -> str:
    key = str(conf).upper()
    variants = {
        "HIGH":   ("HIGH", "good", "check-circle"),
        "MEDIUM": ("MEDIUM", "warn", "clock"),
        "LOW":    ("LOW", "bad", "exclamation-triangle"),
    }
    label, var, ic = variants.get(key, (str(conf), "neutral", "clock"))
    return render_pill(label, variant=var, icon_name=ic)


def _trend_badge(trend: str) -> str:
    key = str(trend).upper()
    variants = {
        "ZERO_ALL":   ("No Citations", "neutral", "clock"),
        "CEASED":     ("Ceased", "good", "check-circle"),
        "STAGNATED":  ("Stagnated", "warn", "clock"),
        "DECLINING":  ("Declining", "info", "graph-up"),
        "STABLE":     ("Stable", "info", "graph-up"),
        "RECOVERING": ("Recovering", "warn", "graph-up"),
        "INCREASING": ("Increasing", "bad", "exclamation-triangle"),
    }
    label, var, ic = variants.get(key, (str(trend), "neutral", "graph-up"))
    return render_pill(label, variant=var, icon_name=ic)


# ---------------------------------------------------------------------------
# Citation Timeline Chart
# ---------------------------------------------------------------------------

def _render_timeline_chart(row: pd.Series, retraction_year: int):
    """Render pre/post retraction citation timeline as Plotly bar chart."""
    timeline_raw = row.get("full_timeline") or row.get("timeline_full")
    timeline = _parse_timeline(timeline_raw)

    if not timeline:
        st.info("No citation timeline data available for this paper.")
        return

    years  = sorted(int(y) for y in timeline.keys())
    counts = [int(timeline[str(y)] if str(y) in timeline else timeline.get(y, 0))
              for y in years]

    # Colour bars: pre (< retraction_year) = blue, post (>= retraction_year) = red
    # Matches processing/timeline_builder.py split convention exactly.
    colours = [
        "#B91C1C" if (retraction_year and y >= retraction_year) else "#2563EB"
        for y in years
    ]

    fig = go.Figure()

    fig.add_trace(go.Bar(
        x=years,
        y=counts,
        marker_color=colours,
        marker_line_width=0,
        name="Citations per year",
        hovertemplate="<b>Year %{x}</b><br>Citations: %{y}<extra></extra>",
    ))

    # Retraction year vertical line
    if retraction_year and retraction_year in years:
        fig.add_vline(
            x=retraction_year,
            line_dash="dash",
            line_color="#D97706",
            annotation_text=f"Retracted {retraction_year}",
            annotation_position="top right",
            annotation_font_color="#B45309",
        )

    style_plotly(fig, height=360, title="Annual Citation Timeline")
    fig.update_layout(
        xaxis_title="Year",
        yaxis_title="Citations",
        showlegend=False,
        margin=dict(l=20, r=20, t=55, b=20),
        xaxis=dict(tickmode="linear", dtick=1),
    )

    # Legend annotation (zero emoji)
    fig.add_annotation(
        x=0.01, y=0.99, xref="paper", yref="paper",
        text="<span style='color:#2563EB'><b>■</b> Pre-retraction</span> &nbsp;&nbsp; <span style='color:#B91C1C'><b>■</b> Post-retraction</span>",
        showarrow=False,
        font=dict(size=11, color="#334155"),
        bgcolor="rgba(255,255,255,0.88)",
        bordercolor="#E2E8F0",
        borderwidth=1,
        borderpad=5,
    )

    st.plotly_chart(fig, use_container_width=True)


# ---------------------------------------------------------------------------
# Citation Metrics Panel
# ---------------------------------------------------------------------------

def _render_citation_metrics(row: pd.Series):
    st.markdown("#### :material/analytics: Citation Metrics")

    m1, m2, m3 = st.columns(3)
    m1.metric("Total Citations",      _safe(row.get("total_citations"), "0"))
    m2.metric("Pre-retraction",       _safe(row.get("pre_total"), "0"))
    m3.metric("Post-retraction",      _safe(row.get("post_total"), "0"))

    m4, m5, m6 = st.columns(3)
    pre_raw  = row.get("pre_velocity", None)
    post_raw = row.get("post_velocity", None)
    fwci     = row.get("fwci", None)

    pre_disp  = "N/A" if pre_raw  is None or pd.isna(pre_raw)  else f"{float(pre_raw):.1f}"
    post_disp = "N/A" if post_raw is None or pd.isna(post_raw) else f"{float(post_raw):.1f}"
    fwci_disp = "N/A" if fwci     is None or pd.isna(fwci)     else _safe(fwci)

    m4.metric("Pre velocity (citations/yr)",  pre_disp)
    m5.metric("Post velocity (citations/yr)", post_disp)
    m6.metric("FWCI", fwci_disp)

    m7, m8, m9 = st.columns(3)
    m7.metric("Peak year",            _safe(row.get("peak_year")))
    m8.metric("Peak citations",       _safe(row.get("peak_count")))
    m9.metric("Years to peak",        _safe(row.get("years_to_peak")))


# ---------------------------------------------------------------------------
# Main Render
# ---------------------------------------------------------------------------

def render_paper_detail_page():
    # ── Load data ─────────────────────────────────────────────────
    df = st.session_state.get("df_summaries")

    if df is None or df.empty:
        st.info(
            "No analysis data found. Run **Full Analysis** on Start & Upload first.",
            icon=":material/info:",
        )
        return

    # ── Search bar ────────────────────────────────────────────────
    st.markdown("### :material/filter_alt: Search Papers")

    search_col1, search_col2 = st.columns([3, 1])

    with search_col1:
        search_term = st.text_input(
            "Search by title, DOI, author, or institution",
            placeholder="e.g. neural network, 10.1016/..., Smith",
        )

    with search_col2:
        cls_filter = st.selectbox(
            "Classification",
            ["All", "Bad", "Good", "Neutral"],
        )

    # ── Filter papers ─────────────────────────────────────────────
    df_search = df.copy()

    if cls_filter != "All" and "classification" in df_search.columns:
        df_search = df_search[df_search["classification"] == cls_filter]

    if search_term.strip():
        term = search_term.strip().lower()
        masks = []
        for col in ["title", "doi_original", "authors_display",
                    "institutions_display", "subject"]:
            if col in df_search.columns:
                masks.append(
                    df_search[col].fillna("").str.lower().str.contains(
                        term, regex=False
                    )
                )
        if masks:
            combined = masks[0]
            for m in masks[1:]:
                combined = combined | m
            df_search = df_search[combined]

    st.caption(f"**{len(df_search)}** papers match")

    if df_search.empty:
        st.warning("No papers match your search. Try a different term.")
        return

    # ── Paper selector ────────────────────────────────────────────
    # Build display labels for selectbox
    def _label(r):
        rid   = _safe(r.get("record_id"), "?")
        title = _safe(r.get("title"), "Untitled")[:70]
        year  = _safe(r.get("pub_year"), "")
        cls   = _safe(r.get("classification"), "")
        return f"[{cls}] [{rid}] {title} ({year})"

    labels = [_label(r) for _, r in df_search.iterrows()]
    record_ids = df_search["record_id"].tolist() if "record_id" in df_search.columns \
        else list(range(len(df_search)))

    label_to_idx = {lbl: i for i, lbl in enumerate(labels)}

    selected_label = st.selectbox(
        "Select paper to explore",
        labels,
        index=0,
    )

    selected_idx = label_to_idx[selected_label]
    row = df_search.iloc[selected_idx]

    st.divider()

    # ── Paper header ──────────────────────────────────────────────
    title = _safe(row.get("title"), "Untitled Paper")
    st.markdown(f"### :material/article: {title}")

    badge_col1, badge_col2, badge_col3, badge_col4 = st.columns(4)

    with badge_col1:
        cls = _safe(row.get("classification"), "Neutral")
        st.markdown("**Classification**")
        st.markdown(_classification_badge(cls), unsafe_allow_html=True)

    with badge_col2:
        st.markdown("**Confidence**")
        st.markdown(_confidence_badge(_safe(row.get("confidence"), "LOW")), unsafe_allow_html=True)

    with badge_col3:
        trend = _safe(row.get("trend_code"), "STABLE")
        st.markdown("**Citation Trend**")
        st.markdown(_trend_badge(trend), unsafe_allow_html=True)

    with badge_col4:
        concern = bool(row.get("concern_flag", False))
        st.markdown("**Concern Flag**")
        concern_pill = (
            render_pill("Rising Post-Retraction", variant="bad", icon_name="exclamation-triangle")
            if concern
            else render_pill("No Rising Concern", variant="good", icon_name="check-circle")
        )
        st.markdown(concern_pill, unsafe_allow_html=True)

    st.divider()

    # ── Tabs ──────────────────────────────────────────────────────
    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        ":material/description: Metadata",
        ":material/timeline: Citation Timeline",
        ":material/label: Classification",
        ":material/science: Hypothesis",
        ":material/table_view: Raw Data",
    ])

    # ── TAB 1: Metadata ───────────────────────────────────────────
    with tab1:
        col1, col2 = st.columns(2)

        with col1:
            st.markdown("#### :material/article: Paper Details")
            st.markdown(f"**Record ID:** `{_safe(row.get('record_id'))}`")
            st.markdown(f"**DOI (original):** `{_safe(row.get('doi_original'))}`")
            st.markdown(f"**DOI (retraction):** `{_safe(row.get('doi_retraction'))}`")
            st.markdown(f"**Published:** {_safe(row.get('pub_year'))}")
            st.markdown(f"**Retracted:** {_safe(row.get('retraction_year'))}")
            st.markdown(f"**Time to retraction:** "
                        f"{_safe(row.get('time_to_retraction'))} years")
            st.markdown(f"**Article type:** {_safe(row.get('article_type'))}")

        with col2:
            st.markdown("#### :material/account_balance: Institutional Details")
            st.markdown(f"**Authors:** {_safe(row.get('authors_display'))}")
            st.markdown(f"**Institutions:** {_safe(row.get('institutions_display'))}")
            st.markdown(f"**Country:** {_safe(row.get('country'))}")
            st.markdown(f"**Publisher:** {_safe(row.get('publisher'))}")
            st.markdown(f"**Conference:** {_safe(row.get('conference'))}")
            st.markdown(f"**Subject:** {_safe(row.get('subject'))}")

        st.divider()
        st.markdown("#### :material/gavel: Retraction Details")

        reason_raw = _safe(row.get("retraction_reason_raw"), "Not recorded")
        parts = [p.strip() for p in reason_raw.replace("+", ";").split(";")
                 if p.strip()]

        st.markdown("**Retraction reason:**")
        if parts:
            for part in parts:
                st.markdown(f"  - {part}")
        else:
            st.markdown(f"  {reason_raw}")

        st.markdown(f"**Retraction nature:** "
                    f"{_safe(row.get('retraction_nature'))}")
        st.markdown(f"**COPE category:** "
                    f"{_safe(row.get('primary_cope'))}")

        st.divider()
        st.markdown("#### :material/hub: Data Sources")
        st.markdown(f"**Sources used:** {_safe(row.get('data_sources_used'))}")
        st.markdown(f"**API fetch status:** {_safe(row.get('api_fetch_status'))}")
        st.markdown(f"**Abstract available:** "
                    f"{'Yes' if row.get('abstract_available') else 'No'}")

    # ── TAB 2: Citation Timeline ──────────────────────────────────
    with tab2:
        ret_year = int(row.get("retraction_year") or 0)
        _render_timeline_chart(row, ret_year)
        st.divider()
        _render_citation_metrics(row)

        # Pre/post split table
        st.markdown("#### :material/calendar_month: Year-by-Year Breakdown")
        timeline = _parse_timeline(
            row.get("full_timeline") or row.get("timeline_full")
        )
        if timeline:
            tl_df = pd.DataFrame([
                {
                    "Year":   int(y),
                    "Citations": int(timeline[y]),
                    "Period": "Post-retraction" if (ret_year and int(y) >= ret_year)
                              else "Pre-retraction",
                }
                for y in sorted(timeline.keys(), key=int)
            ])
            st.dataframe(
                tl_df,
                use_container_width=True,
                hide_index=True,
                height=300,
            )
        else:
            st.info("No year-by-year data available.")

    # ── TAB 3: Classification ─────────────────────────────────────
    with tab3:
        cl1, cl2 = st.columns(2)

        with cl1:
            st.markdown("#### :material/label: Classification Result")
            st.markdown("**Final classification:**")
            st.markdown(_classification_badge(_safe(row.get("classification"))), unsafe_allow_html=True)
            st.markdown("**Confidence:**")
            st.markdown(_confidence_badge(_safe(row.get("confidence"))), unsafe_allow_html=True)
            st.markdown(f"**Decision source:** "
                        f"`{_safe(row.get('final_source'))}`")
            st.markdown(f"**Mixed signal flag:** "
                        f"{'Yes' if row.get('mixed_signal_flag') else 'No'}")
            st.markdown(f"**Abstract used:** "
                        f"{'Yes' if row.get('abstract_available') else 'No'}")

            note = _safe(row.get("classification_note"), "")
            if note:
                st.markdown(f"**Note:** _{note}_")

        with cl2:
            st.markdown("#### :material/category: COPE Mapping")
            st.markdown(f"**Primary COPE category:**")
            cope = _safe(row.get("primary_cope"), "Unclassified")
            cope_conf = _safe(row.get("cope_confidence"), "LOW")

            colour_map = {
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
            c = colour_map.get(cope, "gray")
            st.markdown(f":{c}[**{cope}**]")
            st.markdown(f"**COPE confidence:** {cope_conf}")

            all_cope = _parse_list(row.get("all_cope_categories"))
            if len(all_cope) > 1:
                st.markdown("**All matched COPE categories:**")
                for cat in all_cope:
                    st.markdown(f"  - {cat}")

        st.divider()
        st.markdown("#### :material/key: Matched Keywords")
        bad_kw  = _parse_list(row.get("bad_keywords"))
        good_kw = _parse_list(row.get("good_keywords"))
        neut_kw = _parse_list(row.get("neutral_keywords"))

        kw_col1, kw_col2, kw_col3 = st.columns(3)
        with kw_col1:
            st.markdown(":red[**Bad keywords**]")
            if bad_kw:
                for k in bad_kw: st.markdown(f"  - `{k}`")
            else:
                st.caption("None matched")

        with kw_col2:
            st.markdown(":green[**Good keywords**]")
            if good_kw:
                for k in good_kw: st.markdown(f"  - `{k}`")
            else:
                st.caption("None matched")

        with kw_col3:
            st.markdown(":gray[**Neutral keywords**]")
            if neut_kw:
                for k in neut_kw: st.markdown(f"  - `{k}`")
            else:
                st.caption("None matched")

        st.divider()
        st.markdown("#### :material/person_check: Human Review Status")
        hrs = _safe(row.get("human_review_status"), "Pending")
        status_variants = {
            "Pending":  ("Pending", "warn", "clock"),
            "Reviewed": ("Reviewed", "good", "check-circle"),
            "Skipped":  ("Skipped", "neutral", "clock"),
            "Flagged":  ("Flagged", "bad", "flag"),
        }
        lbl_s, var_s, ic_s = status_variants.get(hrs, (hrs, "neutral", "clock"))
        st.markdown(render_pill(lbl_s, variant=var_s, icon_name=ic_s), unsafe_allow_html=True)

        from ui.manual_check import render_manual_reason_check
        render_manual_reason_check(row, key_prefix="pd_mc")

    # ── TAB 4: Hypothesis ─────────────────────────────────────────
    with tab4:
        st.markdown("#### :material/science: Auto-Generated Research Hypothesis")
        st.caption(
            "Generated from classification and citation trend rules."
        )

        hyp = _safe(row.get("hypothesis_text"), "")
        if hyp and "Hypothesis generation failed" not in hyp:
            # Split at HYPOTHESIS: for better display
            if "HYPOTHESIS:" in hyp:
                context, _, hypothesis = hyp.partition("HYPOTHESIS:")
                st.markdown("**Context:**")
                st.info(context.strip(), icon=":material/info:")
                st.markdown("**Hypothesis:**")
                st.success("HYPOTHESIS: " + hypothesis.strip(), icon=":material/check_circle:")
            else:
                st.info(hyp, icon=":material/info:")
        else:
            st.warning(
                "No hypothesis generated for this paper. "
                "Run the full pipeline to generate hypotheses.",
                icon=":material/warning:",
            )

        st.divider()
        st.markdown("#### :material/analytics: Supporting Evidence")

        ev1, ev2, ev3 = st.columns(3)
        ev1.metric("Pre-retraction citations",  _safe(row.get("pre_total"),  "0"))
        ev2.metric("Post-retraction citations", _safe(row.get("post_total"), "0"))
        ev3.metric("Citation trend",            _safe(row.get("trend_label")))

        ev4, ev5, ev6 = st.columns(3)
        ev4.metric("Concern flag",
                   "Yes" if row.get("concern_flag") else "No")
        ev5.metric("Time to retraction",
                   f"{_safe(row.get('time_to_retraction'))} yrs")
        ev6.metric("FWCI", _safe(row.get("fwci")))

    # ── TAB 5: Raw Data ───────────────────────────────────────────
    with tab5:
        st.markdown("#### :material/table_view: Full Record (All Fields)")
        st.caption("Complete summary attributes for this paper.")

        raw_data = {
            k: str(v) for k, v in row.to_dict().items()
        }
        raw_df = pd.DataFrame(
            list(raw_data.items()),
            columns=["Field", "Value"],
        )
        st.dataframe(
            raw_df,
            use_container_width=True,
            hide_index=True,
            height=500,
        )

        # Export single paper
        single_csv = pd.DataFrame([row.to_dict()]).to_csv(
            index=False, encoding="utf-8-sig"
        )
        st.download_button(
            "Download this paper's data",
            icon=":material/download:",
            data=single_csv,
            file_name=f"paper_{_safe(row.get('record_id'),'unknown')}.csv",
            mime="text/csv",
        )