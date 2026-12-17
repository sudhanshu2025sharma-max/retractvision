"""
processing/hypothesis_generator.py
Step 23: Hypothesis Text Generator

Generates a structured, human-readable research hypothesis
per retracted paper based on:
  - classification   (Bad / Good / Neutral)
  - trend_code       (CEASED / DECLINING / STABLE / RECOVERING / INCREASING)
  - concern_flag     (bool)
  - paper-specific values from the 45-field summary dict

Public API:
  generate_hypothesis(summary_dict)  → str
  generate_hypothesis_dataframe(df)  → df (with hypothesis_text column)
"""

from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# SECTION 1 — Safe value extractors
# ---------------------------------------------------------------------------

def _safe_str(value: Any, fallback: str = "unknown") -> str:
    """Return string value or fallback if None/empty."""
    if value is None:
        return fallback
    s = str(value).strip()
    return s if s and s.lower() not in ("none", "nan", "") else fallback


def _safe_int(value: Any, fallback: int = 0) -> int:
    """Return int value or fallback."""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return fallback


def _safe_float(value: Any, fallback: float = 0.0) -> float:
    """Return float value or fallback."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _format_reason(raw: str) -> str:
    """
    Shorten retraction_reason_raw for inline template use.
    Truncates at first semicolon (reason lists) or 80 chars.
    """
    if not raw or raw == "unknown":
        return "an unspecified reason"
    # Take first item if semicolon-separated
    first = raw.split(";")[0].strip()
    if len(first) > 80:
        first = first[:77].rstrip() + "..."
    return first.lower()


def _format_field(subject: str) -> str:
    """Return field label for hypothesis text."""
    if not subject or subject == "unknown":
        return "this field"
    # Take first subject if pipe/semicolon separated
    first = subject.replace("|", ";").split(";")[0].strip()
    return first if first else "this field"


def _velocity_description(velocity: float) -> str:
    """Describe citation velocity in plain English."""
    if velocity <= 0:
        return "no citations per year"
    if velocity < 1:
        return f"{velocity:.1f} citations per year"
    return f"{velocity:.1f} citations per year"


def _trend_label_safe(trend_code: str, trend_label: str) -> str:
    """Return human-readable trend label."""
    label = _safe_str(trend_label, "")
    if label and label.lower() not in ("none", "unknown"):
        return label
    mapping = {
        "CEASED":     "Citation Cessation",
        "DECLINING":  "Declining Citations",
        "STABLE":     "Stable Citations",
        "RECOVERING": "Recovering Citations",
        "INCREASING": "Increasing Citations",
    }
    return mapping.get(trend_code.upper(), "Unknown Trend")


# ---------------------------------------------------------------------------
# SECTION 2 — Template builders per (classification, trend_code)
# ---------------------------------------------------------------------------

def _hyp_bad_ceased(v: dict) -> str:
    return (
        f"This paper (published {v['pub_year']}, retracted {v['retraction_year']}) "
        f"was retracted due to {v['reason']} — a misconduct-related cause. "
        f"Citation data shows complete cessation post-retraction "
        f"({v['post_total']} post-retraction citations vs {v['pre_total']} pre-retraction). "
        f"This pattern suggests the academic community in {v['field']} "
        f"responded appropriately by abandoning the work. "
        f"HYPOTHESIS: Retraction for research misconduct in {v['field']} "
        f"leads to citation abandonment, indicating effective community self-correction."
    )


def _hyp_bad_declining(v: dict) -> str:
    return (
        f"This paper (published {v['pub_year']}, retracted {v['retraction_year']}) "
        f"was retracted due to {v['reason']}. "
        f"Post-retraction citations are declining ({v['post_velocity']} citations/year) "
        f"but have not ceased entirely ({v['post_total']} post-retraction citations). "
        f"The {v['time_to_retraction']}-year delay before retraction may have "
        f"allowed contamination of {v['field']} literature. "
        f"HYPOTHESIS: Misconduct retractions in {v['field']} produce a slow "
        f"citation decline rather than immediate cessation, with retraction lag "
        f"as a moderating factor."
    )


def _hyp_bad_stable(v: dict) -> str:
    return (
        f"This paper (published {v['pub_year']}, retracted {v['retraction_year']}) "
        f"was retracted due to {v['reason']}, yet citations remain stable "
        f"post-retraction ({v['post_velocity']} citations/year, "
        f"{v['post_total']} total). "
        f"This is a concern flag pattern: the retraction appears ineffective "
        f"at reducing citation uptake in {v['field']}. "
        f"HYPOTHESIS: Misconduct retractions with stable post-retraction citations "
        f"indicate low retraction visibility or persistent reliance on the work in {v['field']}."
    )


def _hyp_bad_recovering(v: dict) -> str:
    return (
        f"This paper (published {v['pub_year']}, retracted {v['retraction_year']}) "
        f"was retracted due to {v['reason']}. "
        f"Despite retraction, citations are recovering — post-retraction velocity "
        f"({v['post_velocity']} citations/year) exceeds the pre-retraction average. "
        f"With {v['post_total']} post-retraction citations, this represents "
        f"a HIGH CONCERN pattern of literature contamination in {v['field']}. "
        f"HYPOTHESIS: Retraction for misconduct in {v['field']} is insufficient "
        f"to prevent citation recovery, suggesting systemic failure of retraction "
        f"notice dissemination."
    )


def _hyp_bad_increasing(v: dict) -> str:
    return (
        f"This paper (published {v['pub_year']}, retracted {v['retraction_year']}) "
        f"was retracted due to {v['reason']}, yet citations continue to increase "
        f"post-retraction ({v['post_velocity']} citations/year, "
        f"{v['post_total']} total post-retraction citations). "
        f"This is a CRITICAL pattern: the retracted work is actively contaminating "
        f"the {v['field']} literature. "
        f"HYPOTHESIS: Misconduct retractions in {v['field']} fail to prevent "
        f"continued citation uptake, indicating that retraction notices are not "
        f"reaching or influencing citing authors."
    )


def _hyp_good_ceased(v: dict) -> str:
    return (
        f"This paper (published {v['pub_year']}, retracted {v['retraction_year']}) "
        f"was retracted for {v['reason']} — a non-misconduct cause. "
        f"Citations ceased post-retraction ({v['post_total']} post-retraction citations), "
        f"suggesting that even non-misconduct retractions can effectively "
        f"halt citation uptake in {v['field']}. "
        f"HYPOTHESIS: Non-misconduct retractions accompanied by citation cessation "
        f"reflect appropriate community response regardless of retraction severity."
    )


def _hyp_good_declining(v: dict) -> str:
    return (
        f"This paper (published {v['pub_year']}, retracted {v['retraction_year']}) "
        f"was retracted for {v['reason']} (non-misconduct). "
        f"Post-retraction citations are declining naturally "
        f"({v['post_velocity']} citations/year, {v['post_total']} total). "
        f"The {v['time_to_retraction']}-year retraction lag suggests the work "
        f"had time to influence {v['field']} literature before withdrawal. "
        f"HYPOTHESIS: Honest-error retractions in {v['field']} produce a gradual "
        f"citation decline consistent with organic literature self-correction."
    )


def _hyp_good_stable(v: dict) -> str:
    return (
        f"This paper (published {v['pub_year']}, retracted {v['retraction_year']}) "
        f"was retracted for {v['reason']} (non-misconduct), yet citations "
        f"remain stable post-retraction ({v['post_velocity']} citations/year). "
        f"This may reflect continued dependency on the methodology or findings "
        f"in {v['field']} despite the retraction. "
        f"HYPOTHESIS: Non-misconduct retractions with persistent citations indicate "
        f"that the core contribution remains valued in {v['field']}, "
        f"even after formal withdrawal."
    )


def _hyp_good_recovering(v: dict) -> str:
    return (
        f"This paper (published {v['pub_year']}, retracted {v['retraction_year']}) "
        f"was retracted for {v['reason']} (non-misconduct). "
        f"Unexpectedly, citations are recovering post-retraction "
        f"({v['post_velocity']} citations/year). "
        f"This may indicate that the error was seen as minor or that "
        f"the work retains scientific value in {v['field']}. "
        f"HYPOTHESIS: Honest-error retractions in {v['field']} with recovering "
        f"citations suggest that the research community perceives the underlying "
        f"contribution as salvageable or referentially useful."
    )


def _hyp_good_increasing(v: dict) -> str:
    return (
        f"This paper (published {v['pub_year']}, retracted {v['retraction_year']}) "
        f"was retracted for {v['reason']} (non-misconduct), yet citations "
        f"continue to increase ({v['post_velocity']} citations/year, "
        f"{v['post_total']} post-retraction citations). "
        f"The retraction appears to have had minimal impact on citation behaviour "
        f"in {v['field']}. "
        f"HYPOTHESIS: Non-misconduct retractions in {v['field']} with increasing "
        f"post-retraction citations indicate limited awareness of withdrawal, "
        f"or that citing authors consider the retraction immaterial to their use."
    )


def _hyp_neutral(v: dict) -> str:
    return (
        f"This paper (published {v['pub_year']}, retracted {v['retraction_year']}) "
        f"has an unclear retraction classification. "
        f"Raw reason recorded: \"{v['raw_reason']}\". "
        f"Citation trend: {v['trend_label']} "
        f"({v['pre_total']} pre-retraction, {v['post_total']} post-retraction citations). "
        f"HYPOTHESIS: Cannot be auto-generated — classification is ambiguous. "
        f"Human review required to determine whether this represents misconduct, "
        f"honest error, or another retraction cause in {v['field']}."
    )


# ---------------------------------------------------------------------------
# SECTION 3 — Dispatch table
# ---------------------------------------------------------------------------

_TEMPLATE_MAP: dict[tuple[str, str], callable] = {
    ("BAD",  "ZERO_ALL"):   _hyp_bad_ceased,
    ("BAD",  "CEASED"):     _hyp_bad_ceased,
    ("BAD",  "DECLINING"):  _hyp_bad_declining,
    ("BAD",  "STABLE"):     _hyp_bad_stable,
    ("BAD",  "STAGNATED"):  _hyp_bad_declining,
    ("BAD",  "RECOVERING"): _hyp_bad_recovering,
    ("BAD",  "INCREASING"): _hyp_bad_increasing,
    ("GOOD", "ZERO_ALL"):   _hyp_good_ceased,
    ("GOOD", "CEASED"):     _hyp_good_ceased,
    ("GOOD", "DECLINING"):  _hyp_good_declining,
    ("GOOD", "STABLE"):     _hyp_good_stable,
    ("GOOD", "STAGNATED"):  _hyp_good_declining,
    ("GOOD", "RECOVERING"): _hyp_good_recovering,
    ("GOOD", "INCREASING"): _hyp_good_increasing,
}


# ---------------------------------------------------------------------------
# SECTION 4 — Public API
# ---------------------------------------------------------------------------

def generate_hypothesis(summary_dict: dict) -> str:
    """
    Generate a research hypothesis string for a single paper.

    Parameters
    ----------
    summary_dict : dict
        One row from df_summaries (45-field summary dict).
        Required keys used:
          classification, trend_code, trend_label,
          retraction_reason_raw, subject, pub_year,
          retraction_year, time_to_retraction,
          pre_total, post_total, pre_velocity, post_velocity,
          concern_flag

    Returns
    -------
    str : hypothesis text (never None, never raises)
    """
    try:
        classification = _safe_str(
            summary_dict.get("classification"), "Neutral"
        ).upper()

        trend_code = _safe_str(
            summary_dict.get("trend_code"), "STABLE"
        ).upper()

        trend_label = _trend_label_safe(
            trend_code,
            _safe_str(summary_dict.get("trend_label"), "")
        )

        # Build value dict for templates
        v = {
            "reason":           _format_reason(
                                    _safe_str(summary_dict.get("retraction_reason_raw"))
                                ),
            "raw_reason":       _safe_str(summary_dict.get("retraction_reason_raw")),
            "field":            _format_field(
                                    _safe_str(summary_dict.get("subject"))
                                ),
            "pub_year":         _safe_int(summary_dict.get("pub_year"), 0)
                                or "unknown year",
            "retraction_year":  _safe_int(summary_dict.get("retraction_year"), 0)
                                or "unknown year",
            "time_to_retraction": _safe_int(
                                    summary_dict.get("time_to_retraction"), 0
                                ),
            "pre_total":        _safe_int(summary_dict.get("pre_total"), 0),
            "post_total":       _safe_int(summary_dict.get("post_total"), 0),
            "pre_velocity":     _velocity_description(
                                    _safe_float(summary_dict.get("pre_velocity"))
                                ),
            "post_velocity":    _velocity_description(
                                    _safe_float(summary_dict.get("post_velocity"))
                                ),
            "trend_label":      trend_label,
            "concern_flag":     bool(summary_dict.get("concern_flag", False)),
        }

        # Neutral classification always gets neutral template
        if classification == "NEUTRAL":
            return _hyp_neutral(v)

        # Look up (classification, trend_code) in dispatch table
        key = (classification, trend_code)
        template_fn = _TEMPLATE_MAP.get(key)

        if template_fn is None:
            # Unknown trend code — fall back to neutral
            logger.warning(
                "generate_hypothesis: no template for key %s, using neutral", key
            )
            return _hyp_neutral(v)

        return template_fn(v)

    except Exception as exc:
        logger.error("generate_hypothesis: unexpected error: %s", exc)
        return (
            "Hypothesis generation failed due to an unexpected error. "
            "Manual review required."
        )


def generate_hypothesis_dataframe(df):
    """
    Apply generate_hypothesis() to every row of df_summaries.

    Adds / overwrites column:
      - hypothesis_text

    Parameters
    ----------
    df : pd.DataFrame  (df_summaries)

    Returns
    -------
    pd.DataFrame : same df with hypothesis_text filled
    """
    df["hypothesis_text"] = df.apply(
        lambda row: generate_hypothesis(row.to_dict()), axis=1
    )
    return df