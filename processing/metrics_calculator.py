# processing/metrics_calculator.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — Citation Metrics Calculator + Trend Classifier
#
# Step 17: calculate_metrics(timeline)  → MetricsResult
# Step 18: classify_trend(metrics)      → TrendResult
#
# Input:  TimelineResult object  (processing.timeline_builder.TimelineResult)
# Output: MetricsResult dataclass (all fields always present, never raises)
#         TrendResult  dataclass  (trend_code, label, colour, concern_flag)
#
# Public API
# ──────────
#   calculate_metrics(timeline, fwci=None) → MetricsResult
#   classify_trend(metrics)                → TrendResult
#   MetricsResult   — dataclass with all computed fields
#   TrendResult     — dataclass with trend classification
#   CitationTrend   — enum: RISING / STABLE / DECLINING / NO_DATA
#   TrendCode       — enum: CEASED / DECLINING / STAGNATED / INCREASING / ZERO_ALL
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from enum        import Enum
from typing      import Optional

from processing.timeline_builder import TimelineResult

logger = logging.getLogger("RetractVision.MetricsCalculator")

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

# A peak is "burst-like" if it exceeds this multiple of the timeline average
_BURST_PEAK_MULTIPLIER : float = 3.0

# velocity_change_pct thresholds for CitationTrend classification
_RISING_THRESHOLD   : float =  10.0   # > +10 % → RISING
_DECLINING_THRESHOLD: float = -10.0   # < -10 % → DECLINING
                                       # else     → STABLE

# Stagnation: post_velocity must be below this fraction of pre_velocity
# to be STAGNATED rather than just DECLINING
# e.g. 0.25 → post velocity is ≤ 25% of pre velocity (nearly stopped)
_STAGNATION_FRACTION: float = 0.25


# ─────────────────────────────────────────────────────────────────────────────
# Enums — Step 17
# ─────────────────────────────────────────────────────────────────────────────

class CitationTrend(str, Enum):
    """
    Direction of citation velocity change after retraction.

    RISING   — post_velocity > pre_velocity by > 10 %
    STABLE   — velocity change within ± 10 %
    DECLINING— post_velocity < pre_velocity by > 10 %
    NO_DATA  — insufficient data to determine trend
               (no retraction year, or zero pre-years)
    """
    RISING    = "RISING"
    STABLE    = "STABLE"
    DECLINING = "DECLINING"
    NO_DATA   = "NO_DATA"


# ─────────────────────────────────────────────────────────────────────────────
# Enums — Step 18
# ─────────────────────────────────────────────────────────────────────────────

class TrendCode(str, Enum):
    """
    Five post-retraction citation behaviour categories.

    Priority order (checked top-to-bottom in classify_trend):
    1. ZERO_ALL   — total_citations == 0 (never cited at all)
    2. CEASED     — had citations before, zero after retraction
    3. INCREASING — post_velocity > pre_velocity  ← CONCERN FLAG
    4. STAGNATED  — post_velocity > 0 but ≤ 25% of pre_velocity
    5. DECLINING  — catch-all: post < pre but above stagnation floor
    """
    ZERO_ALL   = "ZERO_ALL"
    CEASED     = "CEASED"
    INCREASING = "INCREASING"
    STAGNATED  = "STAGNATED"
    DECLINING  = "DECLINING"


# ─────────────────────────────────────────────────────────────────────────────
# MetricsResult dataclass — Step 17
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class MetricsResult:
    """
    All citation metrics computed for one paper.

    Volume metrics
    ──────────────
    pre_total          : Total citations before retraction year
    post_total         : Total citations from retraction year onward
    total_citations    : pre_total + post_total

    Velocity metrics
    ────────────────
    pre_velocity       : Citations per year in pre-retraction window
                         (pre_total / n_pre_years).  None if 0 pre-years.
    post_velocity      : Citations per year in post-retraction window
                         (post_total / n_post_years). None if 0 post-years.
    velocity_change_pct: (post_vel - pre_vel) / pre_vel × 100.
                         None if pre_velocity is 0 or None.

    Peak metrics
    ────────────
    peak_year          : Year with the highest citation count.
                         None if timeline is empty.
    peak_count         : Citation count in peak_year. 0 if no citations.
    years_to_peak      : peak_year - pub_year. None if peak_year is None.

    Pattern flags
    ─────────────
    is_burst_pattern   : True if peak_count > _BURST_PEAK_MULTIPLIER × mean
                         AND the year after peak has 0 citations.
    is_stagnated_post  : True if post_retraction exists AND all values == 0.
    citation_trend     : CitationTrend enum value.

    Activity metrics
    ────────────────
    gap_years              : Years from pub_year to FIRST non-zero citation.
                             0 if citations start in pub_year itself.
                             None if pub_year is None or no citations ever.
    active_citation_years  : Sorted list of years with citation count > 0.
    n_pre_years            : Number of years in the pre-retraction window.
    n_post_years           : Number of years in the post-retraction window.

    External metrics
    ────────────────
    fwci               : Field-Weighted Citation Impact (passed through).
                         None if not available.

    Diagnostics
    ───────────
    metrics_note       : Human-readable explanation / warnings.
    """
    # Volume
    pre_total           : int             = 0
    post_total          : int             = 0
    total_citations     : int             = 0

    # Velocity
    pre_velocity        : Optional[float] = None
    post_velocity       : Optional[float] = None
    velocity_change_pct : Optional[float] = None

    # Peak
    peak_year           : Optional[int]   = None
    peak_count          : int             = 0
    years_to_peak       : Optional[int]   = None

    # Pattern flags
    is_burst_pattern    : bool            = False
    is_stagnated_post   : bool            = False
    citation_trend      : CitationTrend   = CitationTrend.NO_DATA

    # Activity
    gap_years               : Optional[int]  = None
    active_citation_years   : list[int]      = field(default_factory=list)
    n_pre_years             : int            = 0
    n_post_years            : int            = 0

    # External
    fwci                : Optional[float] = None

    # Diagnostics
    metrics_note        : str             = ""


# ─────────────────────────────────────────────────────────────────────────────
# TrendResult dataclass — Step 18
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class TrendResult:
    """
    Post-retraction citation behaviour classification for one paper.

    Attributes
    ──────────
    trend_code   : TrendCode enum — machine-readable category.
    trend_label  : str — human-readable label for display.
    trend_colour : str — hex colour for Streamlit charts / badges.
    concern_flag : bool — True only for INCREASING (paper still spreading
                   influence despite retraction — needs attention).
    classification_note : str — explains which rule fired.
    """
    trend_code          : TrendCode = TrendCode.ZERO_ALL
    trend_label         : str       = "No Citations Recorded"
    trend_colour        : str       = "#424242"
    concern_flag        : bool      = False
    classification_note : str       = ""


# ─────────────────────────────────────────────────────────────────────────────
# Trend catalogue — single source of truth for all 5 categories
# ─────────────────────────────────────────────────────────────────────────────

_TREND_CATALOGUE: dict[TrendCode, dict] = {
    TrendCode.ZERO_ALL: {
        "label"  : "No Citations Recorded",
        "colour" : "#424242",   # grey
        "concern": False,
    },
    TrendCode.CEASED: {
        "label"  : "Citations Ceased",
        "colour" : "#C62828",   # red
        "concern": False,
    },
    TrendCode.INCREASING: {
        "label"  : "Increasing Post-Retraction",
        "colour" : "#B71C1C",   # dark red
        "concern": True,        # ← FLAG
    },
    TrendCode.STAGNATED: {
        "label"  : "Stagnated",
        "colour" : "#E65100",   # orange
        "concern": False,
    },
    TrendCode.DECLINING: {
        "label"  : "Declining (Expected)",
        "colour" : "#F57F17",   # amber
        "concern": False,
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers — Step 17
# ─────────────────────────────────────────────────────────────────────────────

def _safe_divide(numerator: float, denominator: float) -> Optional[float]:
    """Return numerator / denominator, or None if denominator is 0."""
    if denominator == 0:
        return None
    return numerator / denominator


def _velocity_change(
    post_vel: Optional[float],
    pre_vel : Optional[float],
) -> Optional[float]:
    """
    Percentage change from pre_vel to post_vel.
    Returns None when pre_vel is None or zero (division undefined).
    Returns -100.0 when pre_vel > 0 and post_vel == 0 (full stop).
    """
    if pre_vel is None or pre_vel == 0:
        if post_vel is not None and post_vel > 0:
            return None   # undefined % change from zero base
        return None
    if post_vel is None:
        return None
    return ((post_vel - pre_vel) / pre_vel) * 100.0


def _classify_trend(
    velocity_change_pct: Optional[float],
    n_post_years       : int,
    post_retraction    : dict[int, int],
) -> CitationTrend:
    """Map velocity_change_pct → CitationTrend enum."""
    if velocity_change_pct is None:
        return CitationTrend.NO_DATA
    if n_post_years == 0:
        return CitationTrend.NO_DATA
    if velocity_change_pct > _RISING_THRESHOLD:
        return CitationTrend.RISING
    if velocity_change_pct < _DECLINING_THRESHOLD:
        return CitationTrend.DECLINING
    return CitationTrend.STABLE


def _detect_burst(
    full_timeline: dict[int, int],
    peak_year    : Optional[int],
    peak_count   : int,
) -> bool:
    """
    True if:
      (a) peak_count > BURST_PEAK_MULTIPLIER × mean annual citations, AND
      (b) the year immediately after peak_year has 0 citations.
    """
    if not full_timeline or peak_year is None or peak_count == 0:
        return False

    values     = list(full_timeline.values())
    mean_count = sum(values) / len(values) if values else 0.0

    if mean_count == 0:
        return False

    above_threshold = peak_count > (_BURST_PEAK_MULTIPLIER * mean_count)

    year_after = peak_year + 1
    if year_after in full_timeline:
        sharp_drop = full_timeline[year_after] == 0
    else:
        sharp_drop = True

    return above_threshold and sharp_drop


def _compute_gap_years(
    full_timeline: dict[int, int],
    pub_year     : Optional[int],
) -> Optional[int]:
    """
    Years from pub_year until the FIRST year with a non-zero citation count.
    Returns 0 if pub_year itself has citations.
    Returns None if pub_year is None or no citations ever.
    """
    if pub_year is None or not full_timeline:
        return None

    sorted_years = sorted(full_timeline.keys())
    for yr in sorted_years:
        if full_timeline[yr] > 0:
            return yr - pub_year

    return None


# ─────────────────────────────────────────────────────────────────────────────
# Public function — Step 17
# ─────────────────────────────────────────────────────────────────────────────

def calculate_metrics(
    timeline : TimelineResult,
    fwci     : Optional[float] = None,
) -> MetricsResult:
    """
    Compute all citation metrics for one paper from its TimelineResult.

    Parameters
    ──────────
    timeline : TimelineResult
        Output of processing.timeline_builder.reconstruct_timeline().
    fwci : float, optional
        Field-Weighted Citation Impact from OpenAlex.

    Returns
    ───────
    MetricsResult — all fields always populated, never raises.
    """
    m    = MetricsResult(fwci=fwci)
    notes: list[str] = []

    # ── Guard: empty / invalid timeline ───────────────────────────────────────
    if not isinstance(timeline, TimelineResult):
        m.metrics_note = (
            f"Invalid input type: expected TimelineResult, "
            f"got {type(timeline).__name__}. All metrics are defaults."
        )
        logger.error("[MetricsCalculator] %s", m.metrics_note)
        return m

    full  = timeline.full_timeline
    pre   = timeline.pre_retraction
    post  = timeline.post_retraction

    if not full:
        m.metrics_note = (
            "Timeline is empty (pub_year was None or invalid). "
            "All metrics are defaults."
        )
        logger.warning("[MetricsCalculator] Empty timeline — returning defaults.")
        return m

    # ── 1. Volume ─────────────────────────────────────────────────────────────
    m.pre_total       = timeline.total_pre
    m.post_total      = timeline.total_post
    m.total_citations = timeline.total_all
    m.n_pre_years     = len(pre)
    m.n_post_years    = len(post)

    # ── 2. Velocity ───────────────────────────────────────────────────────────
    m.pre_velocity  = _safe_divide(m.pre_total,  m.n_pre_years)
    m.post_velocity = _safe_divide(m.post_total, m.n_post_years)
    m.velocity_change_pct = _velocity_change(m.post_velocity, m.pre_velocity)

    if (
        m.pre_velocity  is not None and m.pre_velocity  == 0.0
        and m.post_velocity is not None and m.post_velocity > 0.0
    ):
        notes.append(
            "Citations appeared only AFTER retraction "
            "(pre_velocity=0, post_velocity>0). "
            "velocity_change_pct is undefined (set to None)."
        )

    # ── 3. Peak ───────────────────────────────────────────────────────────────
    if full:
        m.peak_year  = max(full, key=full.get)
        m.peak_count = full[m.peak_year]
        pub_year     = timeline.pub_year
        if pub_year is not None:
            m.years_to_peak = m.peak_year - pub_year
        else:
            notes.append("years_to_peak is None because pub_year is None.")

    # ── 4. Pattern flags ──────────────────────────────────────────────────────
    m.is_burst_pattern  = _detect_burst(full, m.peak_year, m.peak_count)

    if m.n_post_years > 0:
        m.is_stagnated_post = all(v == 0 for v in post.values())
    else:
        m.is_stagnated_post = False
        if timeline.retraction_year is None:
            notes.append(
                "is_stagnated_post=False because retraction_year is None."
            )

    m.citation_trend = _classify_trend(
        m.velocity_change_pct, m.n_post_years, post
    )

    # ── 5. Activity ───────────────────────────────────────────────────────────
    m.active_citation_years = sorted(
        yr for yr, cnt in full.items() if cnt > 0
    )
    m.gap_years = _compute_gap_years(full, timeline.pub_year)

    if m.gap_years is None and m.total_citations == 0:
        notes.append("gap_years is None: paper has zero citations in timeline.")

    # ── 6. Log ────────────────────────────────────────────────────────────────
    logger.info(
        "[MetricsCalculator] ✓ Metrics computed  "
        "pub=%s  ret=%s  "
        "pre=%d  post=%d  total=%d  "
        "pre_vel=%.3f  post_vel=%.3f  "
        "vel_chg=%s%%  "
        "peak=%s(%d)  burst=%s  stagnated=%s  trend=%s  gap=%s",
        timeline.pub_year, timeline.retraction_year,
        m.pre_total, m.post_total, m.total_citations,
        m.pre_velocity  if m.pre_velocity  is not None else -1,
        m.post_velocity if m.post_velocity is not None else -1,
        f"{m.velocity_change_pct:.1f}" if m.velocity_change_pct is not None else "N/A",
        m.peak_year, m.peak_count,
        m.is_burst_pattern, m.is_stagnated_post,
        m.citation_trend.value, m.gap_years,
    )

    # ── 7. metrics_note ───────────────────────────────────────────────────────
    summary_parts = [
        (
            f"pre={m.pre_total} ({m.n_pre_years} yrs, "
            f"vel={m.pre_velocity:.3f}/yr)"
            if m.pre_velocity is not None
            else f"pre={m.pre_total} ({m.n_pre_years} yrs, vel=N/A)"
        ),
        (
            f"post={m.post_total} ({m.n_post_years} yrs, "
            f"vel={m.post_velocity:.3f}/yr)"
            if m.post_velocity is not None
            else f"post={m.post_total} ({m.n_post_years} yrs, vel=N/A)"
        ),
        f"trend={m.citation_trend.value}",
        f"peak={m.peak_year}({m.peak_count})",
        f"burst={m.is_burst_pattern}",
        f"stagnated={m.is_stagnated_post}",
    ]
    m.metrics_note = "  |  ".join(summary_parts)
    if notes:
        m.metrics_note += "  NOTES: " + " | ".join(notes)

    return m


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers — Step 18
# ─────────────────────────────────────────────────────────────────────────────

def _build_trend_result(code: TrendCode, note: str) -> TrendResult:
    """
    Construct a TrendResult from the catalogue entry for *code*.
    Single point of truth — all label/colour/concern values live
    in _TREND_CATALOGUE only.
    """
    cat = _TREND_CATALOGUE[code]
    return TrendResult(
        trend_code          = code,
        trend_label         = cat["label"],
        trend_colour        = cat["colour"],
        concern_flag        = cat["concern"],
        classification_note = note,
    )


def _is_stagnated(
    post_velocity: Optional[float],
    pre_velocity : Optional[float],
) -> bool:
    """
    STAGNATED: post_velocity > 0 AND post_velocity ≤ _STAGNATION_FRACTION
    of pre_velocity.

    Rationale: the paper is technically still being cited but at such a
    low rate relative to its pre-retraction activity that it has effectively
    stopped spreading in the literature.
    """
    if post_velocity is None or pre_velocity is None:
        return False
    if post_velocity <= 0:
        return False
    if pre_velocity <= 0:
        # pre was zero but post is positive → INCREASING handles this
        return False
    return post_velocity <= (_STAGNATION_FRACTION * pre_velocity)


# ─────────────────────────────────────────────────────────────────────────────
# Public function — Step 18
# ─────────────────────────────────────────────────────────────────────────────

def classify_trend(metrics: MetricsResult) -> TrendResult:
    """
    Classify post-retraction citation behaviour into one of five categories.

    Decision tree (checked in priority order):
    ──────────────────────────────────────────
    1. ZERO_ALL   → total_citations == 0
                    (paper was never cited at all)
    2. CEASED     → pre_total > 0 AND post_total == 0
                    (citations existed before retraction, then stopped)
    3. INCREASING → post_velocity > pre_velocity
                    (citations accelerating after retraction — CONCERN)
    4. STAGNATED  → post_velocity > 0 AND ≤ 25 % of pre_velocity
                    (nearly stopped but not fully ceased)
    5. DECLINING  → catch-all for all other post < pre situations
                    (expected healthy decline)

    Edge cases handled
    ──────────────────
    - No retraction year (n_post_years == 0):
        Falls to ZERO_ALL or CEASED based on totals only.
    - pre_velocity is None (instant retraction / 0 pre-years):
        Cannot compute INCREASING vs DECLINING reliably →
        classified by post_total alone (CEASED or DECLINING).
    - Invalid input (not MetricsResult):
        Returns ZERO_ALL with explanation in classification_note.

    Parameters
    ──────────
    metrics : MetricsResult
        Output of calculate_metrics().

    Returns
    ───────
    TrendResult — never raises.
    """
    # ── Guard: wrong type ─────────────────────────────────────────────────────
    if not isinstance(metrics, MetricsResult):
        note = (
            f"Invalid input type: expected MetricsResult, "
            f"got {type(metrics).__name__}. Defaulting to ZERO_ALL."
        )
        logger.error("[classify_trend] %s", note)
        return _build_trend_result(TrendCode.ZERO_ALL, note)

    pre_vel  = metrics.pre_velocity
    post_vel = metrics.post_velocity

    # ── Priority 1: ZERO_ALL ──────────────────────────────────────────────────
    if metrics.total_citations == 0:
        note = (
            "total_citations == 0: paper has never been cited. "
            "No trend can be derived."
        )
        logger.info("[classify_trend] ZERO_ALL  (total=0)")
        return _build_trend_result(TrendCode.ZERO_ALL, note)

    # ── Priority 2: CEASED ────────────────────────────────────────────────────
    if metrics.pre_total > 0 and metrics.post_total == 0:
        note = (
            f"pre_total={metrics.pre_total} > 0 but post_total=0: "
            f"citations stopped at retraction year. "
            f"n_post_years={metrics.n_post_years}."
        )
        logger.info("[classify_trend] CEASED  pre=%d  post=0", metrics.pre_total)
        return _build_trend_result(TrendCode.CEASED, note)

    # ── Priority 3: INCREASING ────────────────────────────────────────────────
    # Requires both velocities to be non-None for a fair comparison.
    # Special sub-case: pre_velocity == 0 but post_velocity > 0
    # (no citations before retraction, then citations appeared after).
    if post_vel is not None and post_vel > 0:
        if pre_vel is None or pre_vel == 0:
            # Citations only appeared post-retraction — treat as INCREASING
            note = (
                f"post_velocity={post_vel:.3f} > 0 but pre_velocity is "
                f"{'None' if pre_vel is None else '0'}: "
                f"citations appeared only after retraction. "
                f"Flagged as INCREASING (concern)."
            )
            logger.info(
                "[classify_trend] INCREASING (pre_vel=0/None)  post_vel=%.3f",
                post_vel,
            )
            return _build_trend_result(TrendCode.INCREASING, note)

        if post_vel > pre_vel:
            note = (
                f"post_velocity={post_vel:.3f} > pre_velocity={pre_vel:.3f}: "
                f"citation rate increased after retraction. "
                f"velocity_change={metrics.velocity_change_pct:.1f}%."
            )
            logger.info(
                "[classify_trend] INCREASING  pre_vel=%.3f  post_vel=%.3f  chg=%.1f%%",
                pre_vel, post_vel,
                metrics.velocity_change_pct if metrics.velocity_change_pct else 0,
            )
            return _build_trend_result(TrendCode.INCREASING, note)

    # ── Priority 4: STAGNATED ─────────────────────────────────────────────────
    if _is_stagnated(post_vel, pre_vel):
        stagnation_pct = (
            (post_vel / pre_vel * 100) if pre_vel and pre_vel > 0 else 0.0
        )
        note = (
            f"post_velocity={post_vel:.3f} is only "
            f"{stagnation_pct:.1f}% of pre_velocity={pre_vel:.3f} "
            f"(≤ {_STAGNATION_FRACTION * 100:.0f}% threshold). "
            f"Citations nearly stopped."
        )
        logger.info(
            "[classify_trend] STAGNATED  pre_vel=%.3f  post_vel=%.3f  pct=%.1f%%",
            pre_vel, post_vel, stagnation_pct,
        )
        return _build_trend_result(TrendCode.STAGNATED, note)

    # ── Priority 5: DECLINING (catch-all) ────────────────────────────────────
    note = (
        f"post_velocity={post_vel if post_vel is not None else 'N/A'} "
        f"< pre_velocity={pre_vel if pre_vel is not None else 'N/A'}: "
        f"citations declining as expected after retraction. "
        f"velocity_change="
        f"{f'{metrics.velocity_change_pct:.1f}%' if metrics.velocity_change_pct is not None else 'N/A'}."
    )
    logger.info(
        "[classify_trend] DECLINING  pre_vel=%s  post_vel=%s",
        f"{pre_vel:.3f}" if pre_vel is not None else "N/A",
        f"{post_vel:.3f}" if post_vel is not None else "N/A",
    )
    return _build_trend_result(TrendCode.DECLINING, note)