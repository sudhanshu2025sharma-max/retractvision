# processing/timeline_builder.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — Citation Timeline Reconstructor
#
# Converts sparse OpenAlex counts_by_year into a complete year-by-year
# citation series, then splits it at the retraction year.
#
# Input shape (from OpenAlex get_citations):
#   [{'year': 2026, 'cited_by_count': 9}, {'year': 2024, 'cited_by_count': 80}, ...]
#   → Sparse: years with 0 citations are ABSENT
#   → Key is 'cited_by_count', NOT 'count'
#
# Public API
# ──────────
#   reconstruct_timeline(counts_by_year, pub_year,
#                        retraction_year, current_year) → TimelineResult
#   TimelineResult   — dataclass holding all output fields
#   DataCompleteness — enum: FULL / PARTIAL / SPARSE
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime   import datetime
from enum       import Enum
from typing     import Optional

logger = logging.getLogger("RetractVision.TimelineBuilder")

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

# A paper with >= this fraction of years having real data = FULL
_FULL_THRESHOLD    : float = 0.90
# >= this fraction = PARTIAL, below = SPARSE
_PARTIAL_THRESHOLD : float = 0.50


# ─────────────────────────────────────────────────────────────────────────────
# Enums & Dataclasses
# ─────────────────────────────────────────────────────────────────────────────

class DataCompleteness(str, Enum):
    """
    How much of the reconstructed timeline has real (non-zero-filled) data.

    FULL    — ≥ 90 % of years have observed citation counts
    PARTIAL — 50–89 % of years have observed counts
    SPARSE  — < 50 % of years have observed counts
              (includes the case where counts_by_year was empty)
    """
    FULL    = "FULL"
    PARTIAL = "PARTIAL"
    SPARSE  = "SPARSE"


@dataclass
class TimelineResult:
    """
    Complete output of reconstruct_timeline().

    Attributes
    ──────────
    full_timeline       : {year(int): count(int)} — pub_year → current_year
    pre_retraction      : {year(int): count(int)} — pub_year → retraction_year-1
    post_retraction     : {year(int): count(int)} — retraction_year → current_year
    years_reconstructed : number of years that were 0-filled (not in source data)
    data_completeness   : FULL / PARTIAL / SPARSE
    reconstruction_note : human-readable explanation of what was done
    total_pre           : sum of citations before retraction
    total_post          : sum of citations from retraction year onward
    total_all           : sum of all citations across full timeline
    pub_year            : publication year used
    retraction_year     : retraction year used (None if not retracted)
    current_year        : upper bound year used
    is_instant_retraction : True when pub_year == retraction_year
    """
    full_timeline        : dict[int, int]     = field(default_factory=dict)
    pre_retraction       : dict[int, int]     = field(default_factory=dict)
    post_retraction      : dict[int, int]     = field(default_factory=dict)
    years_reconstructed  : int                = 0
    data_completeness    : DataCompleteness   = DataCompleteness.SPARSE
    reconstruction_note  : str                = ""
    total_pre            : int                = 0
    total_post           : int                = 0
    total_all            : int                = 0
    pub_year             : Optional[int]      = None
    retraction_year      : Optional[int]      = None
    current_year         : int                = 0
    is_instant_retraction: bool               = False


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _parse_counts_by_year(counts_by_year) -> dict[int, int]:
    """
    Convert whatever shape counts_by_year arrives in into {year: count}.

    Handles all observed variants:
      • None                                    → {}
      • []                                      → {}
      • [{'year': 2020, 'cited_by_count': 5}]  → {2020: 5}   ← OpenAlex real
      • {'2020': 5, '2021': 3}                  → {2020: 5, 2021: 3}
      • {2020: 5}                               → {2020: 5}
    """
    if not counts_by_year:
        return {}

    # List of dicts (OpenAlex real format)
    if isinstance(counts_by_year, list):
        result: dict[int, int] = {}
        for entry in counts_by_year:
            if not isinstance(entry, dict):
                continue
            # Key is 'cited_by_count' in OpenAlex, guard with fallbacks
            year  = entry.get("year")
            count = (
                entry.get("cited_by_count")
                or entry.get("count")
                or entry.get("citations")
                or 0
            )
            if year is not None:
                try:
                    result[int(year)] = int(count)
                except (ValueError, TypeError):
                    continue
        return result

    # Plain dict {year: count} or {'year': count}
    if isinstance(counts_by_year, dict):
        result = {}
        for k, v in counts_by_year.items():
            try:
                result[int(k)] = int(v)
            except (ValueError, TypeError):
                continue
        return result

    logger.warning(
        "[TimelineBuilder] Unrecognised counts_by_year type: %s",
        type(counts_by_year),
    )
    return {}


def _classify_completeness(
    total_years       : int,
    years_reconstructed: int,
) -> DataCompleteness:
    """
    Classify how complete the timeline is.

    Parameters
    ──────────
    total_years        : number of years in the full range
    years_reconstructed: years that had to be 0-filled
    """
    if total_years == 0:
        return DataCompleteness.SPARSE

    observed_fraction = 1.0 - (years_reconstructed / total_years)

    if observed_fraction >= _FULL_THRESHOLD:
        return DataCompleteness.FULL
    if observed_fraction >= _PARTIAL_THRESHOLD:
        return DataCompleteness.PARTIAL
    return DataCompleteness.SPARSE


def _build_reconstruction_note(
    result           : TimelineResult,
    raw_year_count   : int,
    notes            : list[str],
) -> str:
    """Assemble the human-readable reconstruction_note string."""
    parts = [
        f"Range: {result.pub_year}–{result.current_year} "
        f"({len(result.full_timeline)} years total).",
        f"Source provided {raw_year_count} year(s) with data; "
        f"{result.years_reconstructed} year(s) zero-filled.",
        f"Completeness: {result.data_completeness.value}.",
    ]
    if result.is_instant_retraction:
        parts.append("Instant retraction: pub_year == retraction_year.")
    if result.retraction_year:
        parts.append(
            f"Pre-retraction: {result.total_pre} citations "
            f"({len(result.pre_retraction)} yrs). "
            f"Post-retraction: {result.total_post} citations "
            f"({len(result.post_retraction)} yrs)."
        )
    parts.extend(notes)
    return " ".join(parts)


# ─────────────────────────────────────────────────────────────────────────────
# Public function
# ─────────────────────────────────────────────────────────────────────────────

def reconstruct_timeline(
    counts_by_year  : object,
    pub_year        : Optional[int],
    retraction_year : Optional[int] = None,
    current_year    : Optional[int] = None,
) -> TimelineResult:
    """
    Reconstruct a complete year-by-year citation timeline from sparse data.

    Parameters
    ──────────
    counts_by_year  : Sparse citation data from OpenAlex.
                      Accepted shapes:
                        • list[dict]  — [{'year': 2020, 'cited_by_count': 5}]
                        • dict        — {2020: 5}
                        • None / []   — treated as zero citations
    pub_year        : Year the paper was published.
                      If None, returns a minimal SPARSE result.
    retraction_year : Year the retraction notice appeared.
                      If None, post_retraction will be empty.
    current_year    : Upper bound (inclusive) for the timeline.
                      Defaults to the current calendar year.

    Returns
    ───────
    TimelineResult — see dataclass docstring for all fields.

    Raises
    ──────
    ValueError — if retraction_year > current_year (logical impossibility)
                 or if pub_year > current_year.
    """
    # ── 0. Defaults & guard ───────────────────────────────────────────────────
    if current_year is None:
        current_year = datetime.now().year

    result = TimelineResult(
        pub_year        = pub_year,
        retraction_year = retraction_year,
        current_year    = current_year,
    )

    # ── 1. Validate years ─────────────────────────────────────────────────────
    extra_notes: list[str] = []

    if pub_year is None:
        result.reconstruction_note = (
            "pub_year is None — cannot build timeline. "
            "All timeline dicts are empty."
        )
        result.data_completeness = DataCompleteness.SPARSE
        logger.warning("[TimelineBuilder] pub_year is None — returning empty result.")
        return result

    if pub_year > current_year:
        result.reconstruction_note = (
            f"pub_year ({pub_year}) > current_year ({current_year}) — "
            "invalid input. Returning empty result."
        )
        logger.warning(
            "[TimelineBuilder] pub_year %d > current_year %d",
            pub_year, current_year,
        )
        return result

    if retraction_year is not None and retraction_year > current_year:
        raise ValueError(
            f"retraction_year ({retraction_year}) > current_year ({current_year}). "
            "A retraction cannot happen in the future."
        )

    if retraction_year is not None and retraction_year < pub_year:
        extra_notes.append(
            f"WARNING: retraction_year ({retraction_year}) < pub_year ({pub_year}). "
            "Treating as no retraction split."
        )
        logger.warning(
            "[TimelineBuilder] retraction_year %d < pub_year %d — ignoring split.",
            retraction_year, pub_year,
        )
        retraction_year = None
        result.retraction_year = None

    # ── 2. Parse sparse source data → {year: count} ───────────────────────────
    sparse: dict[int, int] = _parse_counts_by_year(counts_by_year)
    raw_year_count = len(sparse)

    # Include any pre-publication citations (e.g. online-first proceedings) so
    # sum(full_timeline.values()) never silently drops recorded citations.
    nonzero_years = [yr for yr, cnt in sparse.items() if cnt > 0]
    start_year = min([pub_year] + nonzero_years) if nonzero_years else pub_year
    if start_year < pub_year:
        extra_notes.append(
            f"Included online-first/early citations starting in {start_year} "
            f"(before recorded pub_year {pub_year})."
        )

    # ── 3. Build full dense timeline ──────────────────────────────────────────
    full: dict[int, int] = {}
    years_reconstructed  = 0

    for yr in range(start_year, current_year + 1):
        if yr in sparse:
            full[yr] = sparse[yr]
        else:
            full[yr] = 0
            years_reconstructed += 1

    result.full_timeline       = full
    result.years_reconstructed = years_reconstructed

    # ── 4. Classify completeness ──────────────────────────────────────────────
    total_years = len(full)
    result.data_completeness = _classify_completeness(
        total_years, years_reconstructed
    )

    # ── 5. Detect instant retraction ──────────────────────────────────────────
    if retraction_year is not None and retraction_year == pub_year:
        result.is_instant_retraction = True
        extra_notes.append(
            "Instant retraction: paper was retracted in its publication year."
        )
        logger.info(
            "[TimelineBuilder] Instant retraction detected  "
            "pub_year=%d  retraction_year=%d",
            pub_year, retraction_year,
        )

    # ── 6. Split timeline at retraction year ──────────────────────────────────
    if retraction_year is not None:
        # pre  : pub_year → retraction_year - 1  (years BEFORE retraction)
        # post : retraction_year → current_year  (retraction year + after)
        #
        # Special case — instant retraction (pub == ret):
        #   pre  = {}   (nothing before retraction year)
        #   post = all years from pub_year onward

        pre: dict[int, int] = {
            yr: cnt
            for yr, cnt in full.items()
            if yr < retraction_year
        }
        post: dict[int, int] = {
            yr: cnt
            for yr, cnt in full.items()
            if yr >= retraction_year
        }
    else:
        # No retraction year known → everything is "pre", post is empty
        pre  = dict(full)
        post = {}
        extra_notes.append(
            "retraction_year is None — post_retraction is empty, "
            "all citations placed in pre_retraction."
        )

    result.pre_retraction  = pre
    result.post_retraction = post

    # ── 7. Aggregate totals ───────────────────────────────────────────────────
    result.total_pre  = sum(pre.values())
    result.total_post = sum(post.values())
    result.total_all  = sum(full.values())

    # ── 8. Build reconstruction note ──────────────────────────────────────────
    result.reconstruction_note = _build_reconstruction_note(
        result, raw_year_count, extra_notes
    )

    logger.info(
        "[TimelineBuilder] ✓ Timeline built  "
        "pub=%s  ret=%s  cur=%d  "
        "total_years=%d  reconstructed=%d  "
        "completeness=%s  "
        "pre=%d  post=%d  all=%d",
        pub_year, retraction_year, current_year,
        total_years, years_reconstructed,
        result.data_completeness.value,
        result.total_pre, result.total_post, result.total_all,
    )

    return result