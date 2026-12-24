# ui/theme.py — Editorial Academic Theme, Animations & Inline Bootstrap Icons
from __future__ import annotations

import html
import streamlit as st

# ---------------------------------------------------------------------------
# Color Palette — Editorial Research Integrity (No Neon / AI-Slop Gradients)
# ---------------------------------------------------------------------------
PALETTE = {
    "ink":          "#0F172A",
    "ink_muted":    "#475569",
    "ink_subtle":   "#64748B",
    "surface":      "#FFFFFF",
    "canvas":       "#F8FAFC",
    "border":       "#E2E8F0",
    "primary":      "#1D4ED8",   # Cobalt blue
    "primary_soft": "#EFF6FF",
    "teal":         "#0F766E",   # Scholarly teal
    "teal_soft":    "#F0FDFA",
    "danger":       "#B91C1C",   # Editorial crimson
    "danger_soft":  "#FEF2F2",
    "warning":      "#B45309",   # Warm amber
    "warning_soft": "#FFFBEB",
    "neutral":      "#475569",   # Slate
    "neutral_soft": "#F1F5F9",
}

CLASSIFICATION_COLORS = {
    "Bad":     "#B91C1C",
    "Good":    "#0F766E",
    "Neutral": "#64748B",
}

TREND_COLORS = {
    "ZERO_ALL":   "#64748B",
    "CEASED":     "#0F766E",
    "STAGNATED":  "#D97706",
    "DECLINING":  "#2563EB",
    "INCREASING": "#B91C1C",
}

COPE_COLORS = {
    "Research Misconduct (Systemic)":   "#991B1B",
    "Research Misconduct":              "#DC2626",
    "Publisher/Editorial Error":        "#D97706",
    "Unreliable Findings (Honest)":     "#0F766E",
    "Authorship Issues":                "#1D4ED8",
    "Redundant Publication":            "#4338CA",
    "Undisclosed Conflict of Interest": "#B45309",
    "Legal/Ethical Issue":              "#BE123C",
    "Unclassified":                     "#64748B",
}

# ---------------------------------------------------------------------------
# Inline Bootstrap-Style SVG Icons (16x16 viewBox — works 100% offline)
# ---------------------------------------------------------------------------
_SVG_PATHS: dict[str, str] = {
    "shield-check": (
        '<path d="M5.338 1.59a61 61 0 0 0-2.837.856.48.48 0 0 0-.328.39c-.554 4.157.726 '
        '7.19 2.253 9.188a10.7 10.7 0 0 0 2.287 2.233c.346.244.652.42.893.533q.18.085.293.118a1 '
        '1 0 0 0 .101.025 1 1 0 0 0 .1-.025q.114-.034.294-.118c.24-.113.547-.29.893-.533a10.7 '
        '10.7 0 0 0 2.287-2.233c1.527-1.997 2.807-5.031 2.253-9.188a.48.48 0 0 0-.328-.39c-.651-.213'
        '-1.75-.56-2.837-.855C9.552 1.29 8.531 1.067 8 1.067c-.53 0-1.552.223-2.662.524zM5.072.56C6.157.265 '
        '7.31 0 8 0s1.843.265 2.928.56c1.11.3 2.229.655 2.887.87a1.54 1.54 0 0 1 1.044 1.262c.596 '
        '4.477-.787 7.795-2.465 9.99a11.8 11.8 0 0 1-2.517 2.453 7 7 0 0 1-1.048.625c-.28.132-.581.24-.829.24s'
        '-.548-.108-.829-.24a7 7 0 0 1-1.048-.625 11.8 11.8 0 0 1-2.517-2.453C1.928 10.487.545 7.169 '
        '1.141 2.692A1.54 1.54 0 0 1 2.185 1.43 63 63 0 0 1 5.072.56"/>'
        '<path d="M10.854 5.146a.5.5 0 0 1 0 .708l-3 3a.5.5 0 0 1-.708 0l-1.5-1.5a.5.5 0 1 1 .708-.708L7.5 '
        '7.793l2.646-2.647a.5.5 0 0 1 .708 0"/>'
    ),
    "graph-up": (
        '<path fill-rule="evenodd" d="M0 0h1v15h15v1H0zm14.817 3.113a.5.5 0 0 1 .07.704l-4.5 '
        '5.5a.5.5 0 0 1-.74.037L7.06 6.767l-3.656 5.027a.5.5 0 0 1-.808-.588l4-5.5a.5.5 0 0 1 '
        '.758-.06l2.609 2.61 4.15-5.073a.5.5 0 0 1 .704-.07"/>'
    ),
    "file-spreadsheet": (
        '<path d="M2 2a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2zm2-1a1 '
        '1 0 0 0-1 1v4h10V2a1 1 0 0 0-1-1zm9 6h-3v2h3zm0 3h-3v2h3zm0 3h-3v2h2a1 1 0 0 0 '
        '1-1zm-4 2v-2H6v2zm-4 0v-2H3v1a1 1 0 0 0 1 1zm-2-3h2v-2H3zm0-3h2V7H3zm3-2v2h3V7zm3 '
        '3H6v2h3z"/>'
    ),
    "database": (
        '<path d="M4.318 2.687C5.234 2.271 6.536 2 8 2s2.766.27 3.682.687C12.644 3.125 13 3.627 '
        '13 4c0 .374-.356.875-1.318 1.313C10.766 5.729 9.464 6 8 6s-2.766-.27-3.682-.687C3.356 '
        '4.875 3 4.373 3 4s.356-.875 1.318-1.313M13 5.698V7c0 .374-.356.875-1.318 1.313C10.766 '
        '8.729 9.464 9 8 9s-2.766-.27-3.682-.687C3.356 7.875 3 7.373 3 7V5.698c.271.202.58.378.904.525C4.978 '
        '6.711 6.427 7 8 7s3.022-.289 4.096-.777A5 5 0 0 0 13 5.698M14 4c0-1.007-.875-1.755-1.904-2.223C11.022 '
        '1.289 9.573 1 8 1s-3.022.289-4.096.777C2.875 2.245 2 2.993 2 4v9c0 1.007.875 1.755 1.904 '
        '2.223C4.978 15.71 6.427 16 8 16s3.022-.289 4.096-.777C13.125 14.755 14 14.007 14 13zm-1 '
        '4.698V10c0 .374-.356.875-1.318 1.313C10.766 11.729 9.464 12 8 12s-2.766-.27-3.682-.687C3.356 '
        '10.875 3 10.373 3 10V8.698c.271.202.58.378.904.525C4.978 9.71 6.427 10 8 10s3.022-.289 '
        '4.096-.777A5 5 0 0 0 13 8.698m0 3V13c0 .374-.356.875-1.318 1.313C10.766 14.729 9.464 15 '
        '8 15s-2.766-.27-3.682-.687C3.356 13.875 3 13.373 3 13v-1.302c.271.202.58.378.904.525C4.978 '
        '12.71 6.427 13 8 13s3.022-.289 4.096-.777q.485-.22.904-.525"/>'
    ),
    "clipboard-check": (
        '<path fill-rule="evenodd" d="M10.854 7.146a.5.5 0 0 1 0 .708l-3 3a.5.5 0 0 1-.708 0l-1.5-1.5a.5.5 '
        '0 1 1 .708-.708L7.5 9.793l2.646-2.647a.5.5 0 0 1 .708 0"/>'
        '<path d="M4 1.5H3a2 2 0 0 0-2 2V14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V3.5a2 2 0 0 0-2-2h-1v1h1a1 '
        '1 0 0 1 1 1V14a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V3.5a1 1 0 0 1 1-1h1z"/>'
        '<path d="M9.5 1a.5.5 0 0 1 .5.5v1a.5.5 0 0 1-.5.5h-3a.5.5 0 0 1-.5-.5v-1a.5.5 0 0 1 .5-.5zm-3-1A1.5 '
        '1.5 0 0 0 5 1.5v1A1.5 1.5 0 0 0 6.5 4h3A1.5 1.5 0 0 0 11 2.5v-1A1.5 1.5 0 0 0 9.5 0z"/>'
    ),
    "lightning": (
        '<path d="M5.52.359A.5.5 0 0 1 6 0h4a.5.5 0 0 1 .474.658L8.694 6H12.5a.5.5 0 0 1 .395.807l-7 '
        '9a.5.5 0 0 1-.873-.454L6.823 9.5H3.5a.5.5 0 0 1-.48-.641zM6.374 1 4.168 8.5H7.5a.5.5 0 0 1 '
        '.478.647L6.78 13.04 11.478 7H8a.5.5 0 0 1-.474-.658L9.306 1z"/>'
    ),
    "exclamation-triangle": (
        '<path d="M7.938 2.016A.13.13 0 0 1 8.002 2a.13.13 0 0 1 .063.016.15.15 0 0 1 .054.057l6.857 '
        '11.667c.036.06.035.124.002.183a.2.2 0 0 1-.054.06.1.1 0 0 1-.066.017H1.146a.1.1 0 0 '
        '1-.066-.017.2.2 0 0 1-.054-.06.18.18 0 0 1 .002-.183L7.884 2.073a.15.15 0 0 1 .054-.057m1.044-.45a1.13 '
        '1.13 0 0 0-1.96 0L.165 13.233c-.457.778.091 1.767.98 1.767h13.713c.889 0 1.438-.99.98-1.767z"/>'
        '<path d="M7.002 12a1 1 0 1 1 2 0 1 1 0 0 1-2 0M7.1 5.995a.905.905 0 1 1 1.8 0l-.35 3.507a.552.552 '
        '0 0 1-1.1 0z"/>'
    ),
    "check-circle": (
        '<path d="M8 15A7 7 0 1 1 8 1a7 7 0 0 1 0 14m0 1A8 8 0 1 0 8 0a8 8 0 0 0 0 16"/>'
        '<path d="m10.97 4.97-.02.022-3.473 4.425-2.093-2.094a.75.75 0 0 0-1.06 1.06L6.97 11.03a.75.75 '
        '0 0 0 1.079-.02l3.992-4.99a.75.75 0 0 0-1.071-1.05"/>'
    ),
    "clock": (
        '<path d="M8 3.5a.5.5 0 0 0-1 0V9a.5.5 0 0 0 .252.434l3.5 2a.5.5 0 0 0 .496-.868L8 8.71z"/>'
        '<path d="M8 16A8 8 0 1 0 8 0a8 8 0 0 0 0 16m7-8A7 7 0 1 1 1 8a7 7 0 0 1 14 0"/>'
    ),
    "flag": (
        '<path d="M14.778.085A.5.5 0 0 1 15 .5V8a.5.5 0 0 1-.314.464L14.5 8l.186.464-.003.001-.006.003-.023.009a12 '
        '12 0 0 1-.397.15c-.264.095-.631.223-1.047.35-.816.252-1.879.523-2.71.523-.847 0-1.548-.28-2.158-.525l-.028-.01C7.68 '
        '8.71 7.14 8.5 6.5 8.5c-.7 0-1.638.23-2.437.477A20 20 0 0 0 3 9.342V15.5a.5.5 0 0 1-1 '
        '0V.5a.5.5 0 0 1 1 0v.282c.226-.079.496-.17.79-.26C4.606.272 5.67 0 6.5 0c.84 0 1.524.277 '
        '2.121.519l.043.018C9.286.788 9.828 1 10.5 1c.7 0 1.638-.23 2.437-.477a20 20 0 0 0 '
        '1.349-.476l.019-.007.004-.002h.001"/>'
    ),
}


def icon_svg(name: str, size: int = 16, color: str = "currentColor") -> str:
    """Return an inline crisp Bootstrap-style SVG icon string."""
    paths = _SVG_PATHS.get(name, _SVG_PATHS["shield-check"])
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'fill="{color}" viewBox="0 0 16 16" style="vertical-align:-0.15em;flex-shrink:0;">'
        f"{paths}</svg>"
    )


def inject_theme() -> None:
    """Inject editorial CSS styling, subtle animations, and interactive hover affordances."""
    st.markdown(
        """
        <style>
        @keyframes rvFadeSlideUp {
            0%   { opacity: 0; transform: translateY(8px); }
            100% { opacity: 1; transform: translateY(0); }
        }
        @keyframes rvPulse {
            0%   { box-shadow: 0 0 0 0 rgba(15, 118, 110, 0.45); }
            70%  { box-shadow: 0 0 0 6px rgba(15, 118, 110, 0); }
            100% { box-shadow: 0 0 0 0 rgba(15, 118, 110, 0); }
        }

        /* Editorial Canvas & Clean Container Breathing Room */
        .block-container {
            padding-top: 1.75rem;
            padding-bottom: 2.5rem;
        }

        /* Sidebar Navigation Polish */
        [data-testid="stSidebar"] {
            background-color: #FFFFFF;
            border-right: 1px solid #E2E8F0;
        }
        [data-testid="stSidebar"] .stRadio div[role="radiogroup"] > label {
            padding: 0.48rem 0.72rem;
            border-radius: 8px;
            margin-bottom: 0.22rem;
            border: 1px solid transparent;
            transition: background-color 0.16s ease, border-color 0.16s ease, transform 0.14s ease;
        }
        [data-testid="stSidebar"] .stRadio div[role="radiogroup"] > label:hover {
            background-color: #EFF6FF;
            border-color: #BFDBFE;
            transform: translateX(2px);
        }
        [data-testid="stSidebar"] .stRadio div[role="radiogroup"] > label:has(input:checked) {
            background-color: #EFF6FF;
            border-color: #93C5FD;
            font-weight: 600;
        }

        /* Elevated Animated KPI Metric Cards */
        [data-testid="stMetric"] {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 10px;
            padding: 0.85rem 1rem;
            box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
            animation: rvFadeSlideUp 0.35s cubic-bezier(0.16, 1, 0.3, 1) both;
            transition: transform 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease;
        }
        [data-testid="stMetric"]:hover {
            transform: translateY(-2px);
            box-shadow: 0 6px 16px rgba(15, 23, 42, 0.07);
            border-color: #BFDBFE;
        }
        [data-testid="stMetricLabel"] {
            color: #475569;
            font-size: 0.84rem;
            font-weight: 600;
        }
        [data-testid="stMetricValue"] {
            color: #0F172A;
            font-weight: 700;
        }

        /* Interactive Bordered Containers & Tabs */
        [data-testid="stVerticalBlockBorderWrapper"] {
            border-radius: 12px !important;
            transition: box-shadow 0.2s ease, border-color 0.2s ease;
        }
        [data-testid="stVerticalBlockBorderWrapper"]:hover {
            box-shadow: 0 6px 18px rgba(15, 23, 42, 0.05);
        }
        [data-testid="stTabs"] button[role="tab"] {
            border-radius: 8px 8px 0 0;
            padding: 0.5rem 0.95rem;
            font-weight: 500;
            transition: background-color 0.15s ease, color 0.15s ease;
        }
        [data-testid="stTabs"] button[role="tab"]:hover {
            background-color: #EFF6FF;
            color: #1D4ED8;
        }

        /* Buttons Subtle Tactile Lift */
        .stButton > button, .stDownloadButton > button {
            border-radius: 8px !important;
            font-weight: 600 !important;
            transition: transform 0.15s ease, box-shadow 0.15s ease !important;
        }
        .stButton > button:hover, .stDownloadButton > button:hover {
            transform: translateY(-1px);
            box-shadow: 0 4px 12px rgba(29, 78, 216, 0.14);
        }

        /* Editorial Hero Card */
        .rv-hero {
            background:
                radial-gradient(circle at 92% 18%, rgba(29, 78, 216, 0.07) 0%, transparent 45%),
                linear-gradient(135deg, #FFFFFF 0%, #F1F5F9 100%);
            border: 1px solid #E2E8F0;
            border-left: 4px solid #1D4ED8;
            border-radius: 12px;
            padding: 1.4rem 1.6rem;
            margin-bottom: 1.15rem;
            box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04);
            animation: rvFadeSlideUp 0.4s cubic-bezier(0.16, 1, 0.3, 1) both;
        }
        .rv-hero-kicker {
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            font-size: 0.76rem;
            font-weight: 700;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            color: #1D4ED8;
            background: #EFF6FF;
            border: 1px solid #BFDBFE;
            padding: 0.2rem 0.6rem;
            border-radius: 999px;
            margin-bottom: 0.55rem;
        }
        .rv-hero-title {
            margin: 0 0 0.35rem 0;
            font-size: 1.65rem;
            font-weight: 700;
            color: #0F172A;
            line-height: 1.25;
        }
        .rv-hero-sub {
            margin: 0;
            font-size: 0.97rem;
            color: #475569;
            line-height: 1.5;
            max-width: 78ch;
        }

        /* Workflow Step Cards */
        .rv-step-card {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 10px;
            padding: 1rem 1.1rem;
            height: 100%;
            box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
            animation: rvFadeSlideUp 0.42s cubic-bezier(0.16, 1, 0.3, 1) both;
            transition: transform 0.18s ease, border-color 0.18s ease, box-shadow 0.18s ease;
        }
        .rv-step-card:hover {
            transform: translateY(-2px);
            border-color: #93C5FD;
            box-shadow: 0 8px 20px rgba(15, 23, 42, 0.07);
        }
        .rv-step-head {
            display: flex;
            align-items: center;
            gap: 0.55rem;
            font-weight: 700;
            font-size: 0.98rem;
            color: #0F172A;
            margin-bottom: 0.35rem;
        }
        .rv-step-num {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            width: 24px;
            height: 24px;
            border-radius: 6px;
            background: #EFF6FF;
            color: #1D4ED8;
            font-size: 0.8rem;
            font-weight: 700;
            border: 1px solid #BFDBFE;
        }
        .rv-step-body {
            font-size: 0.88rem;
            color: #475569;
            line-height: 1.45;
            margin: 0;
        }

        /* Semantic Pills (zero emojis) */
        .rv-pill {
            display: inline-flex;
            align-items: center;
            gap: 0.35rem;
            padding: 0.22rem 0.62rem;
            border-radius: 999px;
            font-size: 0.8rem;
            font-weight: 600;
            line-height: 1.3;
            border: 1px solid transparent;
        }
        .rv-pill-bad     { background: #FEF2F2; color: #B91C1C; border-color: #FECACA; }
        .rv-pill-good    { background: #ECFDF5; color: #047857; border-color: #A7F3D0; }
        .rv-pill-neutral { background: #F1F5F9; color: #334155; border-color: #CBD5E1; }
        .rv-pill-warn    { background: #FFFBEB; color: #B45309; border-color: #FDE68A; }
        .rv-pill-info    { background: #EFF6FF; color: #1D4ED8; border-color: #BFDBFE; }

        /* Live Status Dots */
        .rv-dot {
            display: inline-block;
            width: 8px;
            height: 8px;
            border-radius: 50%;
            margin-right: 4px;
            vertical-align: middle;
        }
        .rv-dot-online  { background: #0F766E; animation: rvPulse 2.2s infinite; }
        .rv-dot-offline { background: #B91C1C; }
        .rv-dot-unknown { background: #D97706; }

        /* Progress Step Bar */
        .rv-prog-pill {
            display: flex;
            align-items: center;
            gap: 0.5rem;
            padding: 0.6rem 0.85rem;
            border-radius: 9px;
            border: 1px solid #E2E8F0;
            background: #FFFFFF;
            font-size: 0.9rem;
            font-weight: 600;
            color: #475569;
            animation: rvFadeSlideUp 0.3s ease both;
        }
        .rv-prog-pill.done {
            background: #F0FDFA;
            border-color: #99F6E4;
            color: #0F766E;
        }
        .rv-prog-pill.active {
            background: #EFF6FF;
            border-color: #93C5FD;
            color: #1D4ED8;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_hero(kicker: str, title: str, subtitle: str, icon_name: str = "shield-check") -> None:
    """Render an editorial hero header with subtle entrance animation."""
    svg = icon_svg(icon_name, size=14, color="#1D4ED8")
    st.markdown(
        f"""
        <div class="rv-hero">
            <div class="rv-hero-kicker">{svg}<span>{html.escape(kicker)}</span></div>
            <h1 class="rv-hero-title">{html.escape(title)}</h1>
            <p class="rv-hero-sub">{html.escape(subtitle)}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_pill(label: str, variant: str = "neutral", icon_name: str | None = None) -> str:
    """Return HTML for a styled semantic status pill."""
    color_map = {
        "bad":     "#B91C1C",
        "good":    "#047857",
        "neutral": "#334155",
        "warn":    "#B45309",
        "info":    "#1D4ED8",
    }
    svg = icon_svg(icon_name, size=13, color=color_map.get(variant, "#334155")) if icon_name else ""
    return f'<span class="rv-pill rv-pill-{variant}">{svg}<span>{html.escape(label)}</span></span>'


def style_plotly(fig, height: int = 360, title: str | None = None):
    """Apply consistent editorial typography, gridlines, tooltips, and transitions to a Plotly figure."""
    layout_kwargs = dict(
        font=dict(family="Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif", color="#0F172A", size=12),
        plot_bgcolor="rgba(255,255,255,0)",
        paper_bgcolor="rgba(255,255,255,0)",
        height=height,
        hoverlabel=dict(
            bgcolor="#0F172A",
            bordercolor="#0F172A",
            font=dict(color="#FFFFFF", size=12),
        ),
        transition=dict(duration=450, easing="cubic-in-out"),
    )
    if title:
        layout_kwargs["title"] = dict(text=title, font=dict(size=15, color="#0F172A"), x=0.01)
    fig.update_layout(**layout_kwargs)
    fig.update_xaxes(showgrid=False, linecolor="#CBD5E1", zeroline=False)
    fig.update_yaxes(gridcolor="#E2E8F0", zeroline=False)
    return fig
