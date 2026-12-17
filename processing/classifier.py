"""
processing/classifier.py
Step 21 + Step 22: Keyword + Abstract-Based Retraction Classifier

Classification categories:
  - Bad      → fabrication, fraud, misconduct, etc.
  - Good     → honest error, unintentional, publisher error, etc.
  - Neutral  → unknown, investigation, concerns, etc.

Confidence levels:
  - HIGH   → dominant weighted score >= 2, not mixed
  - MEDIUM → dominant score = 1, OR mixed signal
  - LOW    → no keyword matches at all

Step 22 additions:
  - reconstruct_abstract()      : inverted index → plain text
  - classify_from_abstract()    : phrase-based abstract classification
  - combine_classifications()   : merge keyword + abstract results
  - classify_record() updated   : now accepts optional abstract
  - classify_dataframe() updated: pulls abstract if column present
"""

from __future__ import annotations

import re
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# SECTION 1 — Keyword Registry (Step 21, unchanged)
# ---------------------------------------------------------------------------

# Each entry: (keyword_string, weight)
# Weight 2 = strong signal, Weight 1 = weak signal

BAD_KEYWORDS: list[tuple[str, int]] = [
    ("fabricat",        2),   # fabrication / fabricated
    ("falsif",          2),   # falsification / falsified
    ("plagiar",         2),   # plagiarism / plagiarised
    ("paper mill",      2),
    ("fraud",           2),
    ("misconduct",      2),
    ("image manipulat", 2),   # image manipulation / manipulated
    ("fake peer review",2),
    ("fake review",     2),
    ("duplicate publicat", 2),
    ("rogue editor",    2),
    ("data fabricat",   2),
    ("data falsif",     2),
    ("forged",          2),
    ("invented",        2),
    ("stolen",          2),
    ("undisclosed conflict", 2),
    ("ethical violation", 2),
    ("research misconduct", 2),
    ("salami",          2),   # salami slicing
    ("self-plagiar",    2),
    ("contract cheat",  2),
    ("ghostwrit",       2),
    ("citation manipulat", 2),
    ("peer review manipulat", 2),
    ("compromised peer review", 2),
    ("tortured phrase", 2),
    ("citation ring",   2),
    ("authorship fraud", 2),
    ("data manipulat",  2),
    ("manipulat",       1),   # generic manipulation (lower weight)
    ("copyright infring", 1),
]

GOOD_KEYWORDS: list[tuple[str, int]] = [
    ("honest error",        2),
    ("honest mistake",      2),
    ("unintentional",       2),
    ("calculation error",   2),
    ("methodological error",2),
    ("publisher error",     2),
    ("data entry error",    2),
    ("no longer supported", 2),
    ("erroneous",           2),
    ("coding error",        2),
    ("transcription error", 2),
    ("statistical error",   2),
    ("mislabel",            2),   # mislabelled / mislabeling
    ("inadvertent",         2),
    ("oversight",           2),
    ("administrative error",2),
    ("software error",      2),
    ("typograph",           2),   # typographical / typo
    ("accidental",          2),
    ("incorrect analysis",  2),
    ("authorship dispute",  1),
    ("reproducib",          1),   # reproducibility
    ("corrected",           1),
]

NEUTRAL_KEYWORDS: list[tuple[str, int]] = [
    ("unknown",             1),
    ("investigation",       1),
    ("concerns",            1),
    ("objection",           1),
    ("withdrawal",          1),
    ("notice",              1),
    ("conflict of interest",1),
    ("legal",               1),
    ("court",               1),
    ("ethical",             1),   # generic — not "ethical violation"
    ("retracted",           1),
    ("request",             1),
    ("editor",              1),
]

# ---------------------------------------------------------------------------
# SECTION 2 — Abstract Phrase Registry (Step 22)
# ---------------------------------------------------------------------------
# Phrases are matched as substrings of lowercased abstract text.
# These are longer / more specific than the keyword registry.

ABSTRACT_BAD_PHRASES: list[tuple[str, int]] = [
    ("due to fabricat",             2),
    ("due to falsif",               2),
    ("due to plagiar",              2),
    ("due to misconduct",           2),
    ("due to fraud",                2),
    ("image manipulat",             2),
    ("data fabricat",               2),
    ("data falsif",                 2),
    ("fake peer review",            2),
    ("compromised peer review",     2),
    ("paper mill",                  2),
    ("duplicate publicat",          2),
    ("retracted due to ethical",    2),
    ("authorship fraud",            2),
    ("tortured phrase",             2),
    ("citation manipulat",          2),
    ("malpractice",                 2),
    ("infringed our integrity",     2),
    ("inappropriate references",    1),
]

ABSTRACT_GOOD_PHRASES: list[tuple[str, int]] = [
    ("errors were found in",        2),
    ("the authors have retracted",  2),
    ("honest error",                2),
    ("honest mistake",              2),
    ("unintentional",               2),
    ("calculation error",           2),
    ("publisher error",             2),
    ("data entry error",            2),
    ("methodological error",        2),
    ("the paper is retracted due to an error", 2),
    ("inadvertent error",           2),
    ("typographical error",         2),
    ("the authors wish to retract", 2),
    ("upon further review",         2),
    ("incorrect result",            2),
]

ABSTRACT_NEUTRAL_PHRASES: list[tuple[str, int]] = [
    ("the paper is retracted",      1),
    ("the authors have retracted",  1),   # lower-weight catch-all
    ("the editor has retracted",    1),
    ("upon investigation",          1),
    ("concerns were raised",        1),
    ("following an investigation",  1),
    ("the journal has retracted",   1),
    ("retraction notice",           1),
    ("conflict of interest",        1),
    ("legal reasons",               1),
]

# ---------------------------------------------------------------------------
# SECTION 3 — Core Keyword Matcher (Step 21 logic, shared)
# ---------------------------------------------------------------------------

def _score_text(
    text_lower: str,
    registry: list[tuple[str, int]],
) -> tuple[int, list[str]]:
    """
    Scan text_lower against a registry of (substring, weight).
    Returns (total_weight, matched_phrases_list).
    Deduplicates on phrase (in case same phrase appears twice in text).
    """
    total = 0
    matched: list[str] = []
    seen: set[str] = set()

    for phrase, weight in registry:
        if phrase in text_lower and phrase not in seen:
            total += weight
            matched.append(phrase)
            seen.add(phrase)

    return total, matched


def _determine_confidence(
    dominant_score: int,
    mixed: bool,
) -> str:
    if mixed:
        return "MEDIUM"
    if dominant_score >= 2:
        return "HIGH"
    if dominant_score == 1:
        return "MEDIUM"
    return "LOW"


def _build_result(
    score_bad: int,
    score_good: int,
    bad_matched: list[str],
    good_matched: list[str],
    neutral_matched: list[str],
    source: str,
) -> dict:
    """
    Apply the decision tree and build a classification result dict.
    This is shared by both keyword and abstract classifiers.
    """
    mixed = score_bad > 0 and score_good > 0

    if mixed:
        classification = "Neutral"
        confidence = "MEDIUM"
        note = "Mixed signals: both bad and good keywords present."
    elif score_bad > 0:
        classification = "Bad"
        confidence = _determine_confidence(score_bad, False)
        note = f"Bad keywords matched (score={score_bad})."
    elif score_good > 0:
        classification = "Good"
        confidence = _determine_confidence(score_good, False)
        note = f"Good keywords matched (score={score_good})."
    else:
        classification = "Neutral"
        confidence = "LOW"
        note = "No strong keywords found; defaulting to Neutral."
        if neutral_matched:
            note = f"Only neutral keywords found: {neutral_matched}."

    all_matched = bad_matched + good_matched + neutral_matched

    return {
        "classification":        classification,
        "confidence":            confidence,
        "matched_keywords":      all_matched,
        "bad_keywords":          bad_matched,
        "good_keywords":         good_matched,
        "neutral_keywords":      neutral_matched,
        "mixed_signal_flag":     mixed,
        "classification_source": source,
        "score_bad":             score_bad,
        "score_good":            score_good,
        "classification_note":   note,
    }


# ---------------------------------------------------------------------------
# SECTION 4 — Step 21: Keyword Classifier (public API, unchanged)
# ---------------------------------------------------------------------------

def classify_retraction(reason_text: str) -> dict:
    """
    Classify a retraction reason string using keyword matching.

    Parameters
    ----------
    reason_text : str
        Raw retraction reason text (may be semicolon-separated list).

    Returns
    -------
    dict with keys:
        classification, confidence, matched_keywords,
        bad_keywords, good_keywords, neutral_keywords,
        mixed_signal_flag, classification_source,
        score_bad, score_good, classification_note
    """
    if not reason_text or not isinstance(reason_text, str):
        return _build_result(0, 0, [], [], [], "keyword_match")

    text = reason_text.lower()

    score_bad,  bad_m  = _score_text(text, BAD_KEYWORDS)
    score_good, good_m = _score_text(text, GOOD_KEYWORDS)
    _,          neut_m = _score_text(text, NEUTRAL_KEYWORDS)

    return _build_result(score_bad, score_good, bad_m, good_m, neut_m,
                         "keyword_match")


# ---------------------------------------------------------------------------
# SECTION 5 — Step 22: Abstract Utilities
# ---------------------------------------------------------------------------

def reconstruct_abstract(inverted_index: Optional[dict]) -> Optional[str]:
    """
    Reconstruct plain text from OpenAlex abstract_inverted_index.

    OpenAlex format:
        {"word": [position1, position2, ...], ...}
    Positions are 0-based word indices.

    Parameters
    ----------
    inverted_index : dict or None
        Raw abstract_inverted_index from OpenAlex API response.

    Returns
    -------
    str   : reconstructed abstract text, or
    None  : if input is None, empty, or malformed
    """
    if not inverted_index or not isinstance(inverted_index, dict):
        return None

    # Build position → word mapping
    position_map: dict[int, str] = {}
    try:
        for word, positions in inverted_index.items():
            if not isinstance(positions, list):
                continue
            for pos in positions:
                if isinstance(pos, int):
                    position_map[pos] = word
    except Exception as exc:
        logger.warning("reconstruct_abstract: failed to parse index: %s", exc)
        return None

    if not position_map:
        return None

    # Sort by position and join
    words = [position_map[i] for i in sorted(position_map.keys())]
    return " ".join(words)


def classify_from_abstract(abstract_text: Optional[str]) -> dict:
    """
    Classify using abstract text with phrase-based matching.

    Parameters
    ----------
    abstract_text : str or None
        Plain-text retraction notice abstract.

    Returns
    -------
    dict  : same shape as classify_retraction(), plus
            abstract_available: bool
    """
    base_source = "abstract"

    if not abstract_text or not isinstance(abstract_text, str):
        result = _build_result(0, 0, [], [], [], base_source)
        result["abstract_available"] = False
        return result

    text = abstract_text.lower()

    score_bad,  bad_m  = _score_text(text, ABSTRACT_BAD_PHRASES)
    score_good, good_m = _score_text(text, ABSTRACT_GOOD_PHRASES)
    _,          neut_m = _score_text(text, ABSTRACT_NEUTRAL_PHRASES)

    result = _build_result(score_bad, score_good, bad_m, good_m, neut_m,
                           base_source)
    result["abstract_available"] = True
    return result


def combine_classifications(
    keyword_result: dict,
    abstract_result: dict,
) -> dict:
    """
    Merge keyword and abstract classification results.

    Priority rule:
      - If abstract is available AND abstract confidence is HIGH
        → use abstract result as final
      - Otherwise
        → use keyword result as final

    In all cases the final dict records which source was used
    and preserves both sub-results for audit.

    Parameters
    ----------
    keyword_result : dict  from classify_retraction()
    abstract_result: dict  from classify_from_abstract()

    Returns
    -------
    dict : final classification with extra fields:
        abstract_available      : bool
        final_source            : "abstract" | "keyword_match" | "combined"
        keyword_classification  : str (for audit)
        abstract_classification : str (for audit)
    """
    abstract_available = abstract_result.get("abstract_available", False)
    abstract_confidence = abstract_result.get("confidence", "LOW")
    abstract_high = abstract_available and abstract_confidence == "HIGH"

    if abstract_high:
        final = dict(abstract_result)          # copy abstract result
        final["final_source"] = "abstract"
    else:
        final = dict(keyword_result)           # copy keyword result
        final["final_source"] = "keyword_match"

    # Attach both sub-results for audit
    final["abstract_available"]      = abstract_available
    final["keyword_classification"]  = keyword_result.get("classification", "Neutral")
    final["abstract_classification"] = abstract_result.get("classification", "Neutral")

    # If sources disagree, upgrade note
    if (abstract_available
            and keyword_result.get("classification") != abstract_result.get("classification")):
        old_note = final.get("classification_note", "")
        final["classification_note"] = (
            old_note
            + f" [Source conflict: keyword={keyword_result.get('classification')}, "
            f"abstract={abstract_result.get('classification')}]"
        )

    return final


# ---------------------------------------------------------------------------
# SECTION 6 — classify_record() — single-record entry point (updated)
# ---------------------------------------------------------------------------

def classify_record(record: dict) -> dict:
    """
    Classify a single paper summary record.

    Reads:
      - record["retraction_reason_raw"]  : keyword classification input
      - record["abstract_text"]          : optional abstract (Step 22)
      - record["api_abstract_inverted"]  : optional raw inverted index

    Returns
    -------
    dict : final combined classification result
    """
    reason_text = record.get("retraction_reason_raw") or ""

    # --- Abstract: prefer pre-reconstructed text, else raw inverted index ---
    abstract_text: Optional[str] = record.get("abstract_text") or None

    if not abstract_text:
        inverted = record.get("api_abstract_inverted")
        if inverted:
            abstract_text = reconstruct_abstract(inverted)

    # --- Run both classifiers ---
    keyword_result  = classify_retraction(reason_text)
    abstract_result = classify_from_abstract(abstract_text)

    # --- Combine ---
    return combine_classifications(keyword_result, abstract_result)


# ---------------------------------------------------------------------------
# SECTION 7 — classify_dataframe() — bulk entry point (updated)
# ---------------------------------------------------------------------------

def classify_dataframe(df):
    """
    Apply classify_record() to every row of df_summaries.

    Expects columns (at minimum):
      - retraction_reason_raw

    Optionally uses:
      - abstract_text              (plain text, if already reconstructed)
      - api_abstract_inverted      (raw OpenAlex inverted index dict)

    Adds / overwrites columns:
      - classification
      - confidence
      - matched_keywords
      - bad_keywords
      - good_keywords
      - neutral_keywords
      - mixed_signal_flag
      - classification_source
      - score_bad
      - score_good
      - classification_note
      - abstract_available         ← NEW Step 22
      - final_source               ← NEW Step 22
      - keyword_classification     ← NEW Step 22 (audit)
      - abstract_classification    ← NEW Step 22 (audit)

    Parameters
    ----------
    df : pd.DataFrame  (df_summaries)

    Returns
    -------
    pd.DataFrame : same df with classification columns filled
    """
    import pandas as pd

    results = []
    for _, row in df.iterrows():
        record = row.to_dict()
        result = classify_record(record)
        results.append(result)

    result_df = pd.DataFrame(results)

    # Write each output column back into df
    output_cols = [
        "classification", "confidence", "matched_keywords",
        "bad_keywords", "good_keywords", "neutral_keywords",
        "mixed_signal_flag", "classification_source",
        "score_bad", "score_good", "classification_note",
        # Step 22 additions
        "abstract_available", "final_source",
        "keyword_classification", "abstract_classification",
    ]

    for col in output_cols:
        if col in result_df.columns:
            df[col] = result_df[col].values

    return df