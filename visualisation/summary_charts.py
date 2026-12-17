"""
visualisation/summary_charts.py
Step 27: Overview metric cards and summary charts

Public API:
  render_metric_cards(df_summaries, df_raw)
  render_retractions_by_year_chart(df)
  render_institution_chart(df)
  render_classification_donut(df)
  render_cope_breakdown(df)
  render_trend_distribution(df)
"""

from __future__ import annotations

import ast
import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from plotly.subplots import make_subplots


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _safe_int(val, fallback=0) -> int:
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return fallback


def _parse_list_col(series: pd.Series) -> list:
    """Flatten a column of lists/strings into one flat list."""
    flat = []
    for val in series.dropna():
        if isinstance(val, list):
            flat.extend(val)
        elif isinstance(val, str) and val.startswith("["):
            try:
                flat.extend(ast.literal_eval(val))
            except Exception:
                flat.append(val)
        elif isinstance(val, str) and val not in ("", "nan"):
            flat.append(val)
    return flat


# ---------------------------------------------------------------------------
# SECTION 1 — Metric Cards
# ---------------------------------------------------------------------------

def render_metric_cards(
    df_summaries: pd.DataFrame,
    df_raw: pd.DataFrame | None = None,
):
    """
    Render KPI metric cards row.

    Row 1: Total Papers | Unique Institutions | Countries | Bad | Good | Neutral
    Row 2: Post-retraction citations | Concern flags | Avg FWCI | Avg time to retraction
    """
    if df_summaries is None or df_summaries.empty:
        st.info("No data to display. Run Full Analysis first.")
        return

    df = df_summaries

    # ── Compute values ──────────────────────────────────────────
    total        = len(df)
    bad_n        = int((df["classification"] == "Bad").sum())    \
                   if "classification" in df.columns else 0
    good_n       = int((df["classification"] == "Good").sum())   \
                   if "classification" in df.columns else 0
    neutral_n    = int((df["classification"] == "Neutral").sum()) \
                   if "classification" in df.columns else 0

    # Institutions
    inst_col = "institutions_display" if "institutions_display" in df.columns \
               else "Institution" if "Institution" in df.columns else None
    if inst_col:
        institutions = _parse_list_col(df[inst_col])
        unique_insts = len(set(i.strip() for i in institutions if i.strip()))
    else:
        unique_insts = 0

    # Countries
    country_col = "country" if "country" in df.columns \
                  else "Country" if "Country" in df.columns else None
    if country_col:
        countries = df[country_col].dropna().str.split(";").explode().str.strip()
        unique_countries = countries[countries != ""].nunique()
    else:
        unique_countries = 0

    # Post-retraction citations
    post_col = "post_total" if "post_total" in df.columns else None
    post_cit_papers = int(
        (pd.to_numeric(df[post_col], errors="coerce").fillna(0) > 0).sum()
    ) if post_col else 0

    # Concern flags
    concern_n = int(df["concern_flag"].sum()) \
                if "concern_flag" in df.columns else 0

    # FWCI
    fwci_vals = pd.to_numeric(df.get("fwci", pd.Series(dtype=float)),
                               errors="coerce").dropna()
    avg_fwci = round(fwci_vals.mean(), 2) if len(fwci_vals) > 0 else 0.0

    # Avg time to retraction
    ttr_vals = pd.to_numeric(
        df.get("time_to_retraction", pd.Series(dtype=float)),
        errors="coerce"
    ).dropna()
    avg_ttr = round(ttr_vals.mean(), 1) if len(ttr_vals) > 0 else 0.0

    # ── Row 1 ────────────────────────────────────────────────────
    st.markdown("### 📊 Dataset Overview")
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("📄 Papers",       f"{total:,}")
    c2.metric("🏛️ Institutions", f"{unique_insts:,}")
    c3.metric("🌍 Countries",    f"{unique_countries:,}")
    c4.metric("🔴 Bad",          f"{bad_n:,}")
    c5.metric("🟢 Good",         f"{good_n:,}")
    c6.metric("⚪ Neutral",       f"{neutral_n:,}")

    # ── Row 2 ────────────────────────────────────────────────────
    st.markdown("")
    d1, d2, d3, d4 = st.columns(4)
    d1.metric("⚠️ Post-retraction citations",
              f"{post_cit_papers:,}",
              help="Papers with at least 1 citation after retraction date")
    d2.metric("🚨 Concern flags",
              f"{concern_n:,}",
              help="Papers with rising post-retraction citations")
    d3.metric("📐 Avg FWCI",
              f"{avg_fwci}",
              help="Field-Weighted Citation Impact (from OpenAlex)")
    d4.metric("⏱️ Avg retraction lag",
              f"{avg_ttr} yrs",
              help="Average years between publication and retraction")


# ---------------------------------------------------------------------------
# SECTION 2 — Retractions by Year
# ---------------------------------------------------------------------------

def render_retractions_by_year_chart(df: pd.DataFrame):
    """
    Plotly bar chart: retraction count per year with trend line.
    """
    if df is None or df.empty:
        st.info("No data available.")
        return

    year_col = "retraction_year" if "retraction_year" in df.columns \
               else "RetractionYear" if "RetractionYear" in df.columns else None

    if not year_col:
        st.warning("No retraction year column found.")
        return

    year_data = pd.to_numeric(df[year_col], errors="coerce").dropna()
    year_data = year_data[(year_data >= 1990) & (year_data <= 2030)]

    if year_data.empty:
        st.info("No valid retraction year data.")
        return

    counts = year_data.value_counts().sort_index().reset_index()
    counts.columns = ["Year", "Count"]

    # Trend line (simple rolling mean)
    counts["Trend"] = counts["Count"].rolling(window=3, min_periods=1).mean()

    fig = go.Figure()

    fig.add_trace(go.Bar(
        x=counts["Year"],
        y=counts["Count"],
        name="Retractions",
        marker_color="#3B82F6",
        opacity=0.8,
        hovertemplate="<b>%{x}</b><br>Retractions: %{y}<extra></extra>",
    ))

    fig.add_trace(go.Scatter(
        x=counts["Year"],
        y=counts["Trend"],
        name="3-yr trend",
        mode="lines",
        line=dict(color="#EF4444", width=2, dash="dot"),
        hovertemplate="<b>%{x}</b><br>Trend: %{y:.1f}<extra></extra>",
    ))

    fig.update_layout(
        title="Retractions by Year",
        xaxis_title="Year",
        yaxis_title="Number of Retractions",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
        height=380,
        margin=dict(l=20, r=20, t=60, b=20),
        xaxis=dict(tickmode="linear", dtick=2),
    )

    st.plotly_chart(fig, use_container_width=True)


# ---------------------------------------------------------------------------
# SECTION 3 — Institution Chart
# ---------------------------------------------------------------------------

def render_institution_chart(df: pd.DataFrame, top_n: int = 15):
    """
    Horizontal bar chart: top N institutions by retraction count.
    """
    if df is None or df.empty:
        st.info("No data available.")
        return

    inst_col = "institutions_display" if "institutions_display" in df.columns \
               else "Institution" if "Institution" in df.columns else None

    if not inst_col:
        st.warning("No institution column found.")
        return

    institutions = _parse_list_col(df[inst_col])
    if not institutions:
        st.info("No institution data found.")
        return

    inst_counts = (
        pd.Series(institutions)
        .str.strip()
        .replace("", pd.NA)
        .dropna()
        .value_counts()
        .head(top_n)
        .reset_index()
    )
    inst_counts.columns = ["Institution", "Count"]
    inst_counts = inst_counts.sort_values("Count", ascending=True)

    fig = go.Figure(go.Bar(
        x=inst_counts["Count"],
        y=inst_counts["Institution"],
        orientation="h",
        marker_color="#8B5CF6",
        hovertemplate="<b>%{y}</b><br>Retractions: %{x}<extra></extra>",
    ))

    fig.update_layout(
        title=f"Top {top_n} Institutions by Retraction Count",
        xaxis_title="Number of Retractions",
        yaxis_title="",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        height=max(350, top_n * 28),
        margin=dict(l=20, r=20, t=60, b=20),
    )

    st.plotly_chart(fig, use_container_width=True)


# ---------------------------------------------------------------------------
# SECTION 4 — Classification Donut
# ---------------------------------------------------------------------------

def render_classification_donut(df: pd.DataFrame):
    """Donut chart: Bad / Good / Neutral split."""
    if df is None or df.empty or "classification" not in df.columns:
        st.info("No classification data.")
        return

    counts = df["classification"].value_counts().reset_index()
    counts.columns = ["Classification", "Count"]

    colour_map = {
        "Bad":     "#EF4444",
        "Good":    "#22C55E",
        "Neutral": "#94A3B8",
    }
    colours = [colour_map.get(c, "#94A3B8") for c in counts["Classification"]]

    fig = go.Figure(go.Pie(
        labels=counts["Classification"],
        values=counts["Count"],
        hole=0.5,
        marker_colors=colours,
        hovertemplate="<b>%{label}</b><br>Count: %{value}<br>%{percent}<extra></extra>",
    ))

    fig.update_layout(
        title="Classification Distribution",
        height=320,
        margin=dict(l=20, r=20, t=60, b=20),
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=-0.2),
    )

    st.plotly_chart(fig, use_container_width=True)


# ---------------------------------------------------------------------------
# SECTION 5 — COPE Breakdown
# ---------------------------------------------------------------------------

def render_cope_breakdown(df: pd.DataFrame):
    """Horizontal bar: COPE category distribution."""
    if df is None or df.empty or "primary_cope" not in df.columns:
        st.info("No COPE mapping data.")
        return

    cope_counts = (
        df["primary_cope"]
        .dropna()
        .value_counts()
        .reset_index()
    )
    cope_counts.columns = ["COPE Category", "Count"]
    cope_counts = cope_counts.sort_values("Count", ascending=True)

    cope_colours = {
        "Research Misconduct (Systemic)":   "#991B1B",
        "Research Misconduct":              "#EF4444",
        "Publisher/Editorial Error":        "#F97316",
        "Unreliable Findings (Honest)":     "#22C55E",
        "Authorship Issues":                "#3B82F6",
        "Redundant Publication":            "#8B5CF6",
        "Undisclosed Conflict of Interest": "#F59E0B",
        "Legal/Ethical Issue":              "#EC4899",
        "Unclassified":                     "#94A3B8",
    }
    colours = [
        cope_colours.get(c, "#94A3B8")
        for c in cope_counts["COPE Category"]
    ]

    fig = go.Figure(go.Bar(
        x=cope_counts["Count"],
        y=cope_counts["COPE Category"],
        orientation="h",
        marker_color=colours,
        hovertemplate="<b>%{y}</b><br>Count: %{x}<extra></extra>",
    ))

    fig.update_layout(
        title="COPE Category Breakdown",
        xaxis_title="Number of Papers",
        yaxis_title="",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        height=380,
        margin=dict(l=20, r=20, t=60, b=20),
    )

    st.plotly_chart(fig, use_container_width=True)


# ---------------------------------------------------------------------------
# SECTION 6 — Citation Trend Distribution
# ---------------------------------------------------------------------------

def render_trend_distribution(df: pd.DataFrame):
    """Bar chart: citation trend code distribution."""
    if df is None or df.empty or "trend_code" not in df.columns:
        st.info("No trend data.")
        return

    trend_counts = (
        df["trend_code"]
        .dropna()
        .value_counts()
        .reset_index()
    )
    trend_counts.columns = ["Trend", "Count"]

    trend_order   = ["ZERO_ALL", "CEASED", "STAGNATED", "DECLINING", "INCREASING"]
    trend_colours = {
        "ZERO_ALL":   "#64748B",
        "CEASED":     "#22C55E",
        "STAGNATED":  "#F59E0B",
        "DECLINING":  "#3B82F6",
        "INCREASING": "#EF4444",
    }

    trend_counts["Order"] = trend_counts["Trend"].map(
        {t: i for i, t in enumerate(trend_order)}
    ).fillna(99)
    trend_counts = trend_counts.sort_values("Order")

    colours = [trend_colours.get(t, "#94A3B8") for t in trend_counts["Trend"]]

    fig = go.Figure(go.Bar(
        x=trend_counts["Trend"],
        y=trend_counts["Count"],
        marker_color=colours,
        hovertemplate="<b>%{x}</b><br>Papers: %{y}<extra></extra>",
    ))

    fig.update_layout(
        title="Citation Trend Distribution",
        xaxis_title="Trend",
        yaxis_title="Number of Papers",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        height=320,
        margin=dict(l=20, r=20, t=60, b=20),
    )

    st.plotly_chart(fig, use_container_width=True)