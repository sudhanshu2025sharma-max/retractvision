# apis/query_orchestrator.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — Dual-API Query Orchestrator
# Queries Crossref + OpenAlex for both original and retraction DOIs
# Returns a unified merged paper record
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations
import logging
from datetime import datetime, timezone
from typing   import Optional

from apis.crossref_api  import CrossrefAPI
from apis.openalex_api  import OpenAlexAPI
from core.cache_manager import cache_get
from core.config        import CROSSREF_EMAIL, OPENALEX_EMAIL
from core.doi_manager   import clean_doi, validate_doi_format

logger = logging.getLogger("RetractVision.Orchestrator")

# ─────────────────────────────────────────────────────────────────────────────
# Unified Record Schema — all keys always present (None if missing)
# ─────────────────────────────────────────────────────────────────────────────

UNIFIED_RECORD_KEYS: list[str] = [
    "doi_original",
    "doi_retraction",
    "title",
    "authors",
    "institutions",
    "publication_year",
    "retraction_year",
    "publisher",
    "conference_name",
    "is_retracted_crossref",
    "is_retracted_openalex",
    "total_citations",
    "counts_by_year",
    "fwci",
    "primary_topic",
    "reference_count",
    "abstract_inverted",
    "data_sources_used",
    "missing_fields",
    "doi_warnings",
    "query_timestamp",
]


def _empty_record(
    doi_original  : Optional[str] = None,
    doi_retraction: Optional[str] = None,
) -> dict:
    """Return a blank unified record with all keys set to None."""
    record = {k: None for k in UNIFIED_RECORD_KEYS}
    record["doi_original"]    = doi_original
    record["doi_retraction"]  = doi_retraction
    record["authors"]         = []
    record["institutions"]    = []
    record["counts_by_year"]  = []
    record["data_sources_used"] = []
    record["missing_fields"]  = []
    record["doi_warnings"]    = []
    record["query_timestamp"] = datetime.now(timezone.utc).isoformat()
    return record


# ─────────────────────────────────────────────────────────────────────────────
# query_paper()
# ─────────────────────────────────────────────────────────────────────────────

def query_paper(
    original_doi  : Optional[str],
    retraction_doi: Optional[str] = None,
    crossref_email: str           = CROSSREF_EMAIL,
    openalex_email: str           = OPENALEX_EMAIL,
) -> dict:
    """
    Query both Crossref and OpenAlex for a paper's DOI pair.

    Steps
    ─────
    a. Validate inputs
    b. Query Crossref  (original_doi)   → metadata + retraction flag
    c. Query OpenAlex  (original_doi)   → citations + counts_by_year + fwci
    d. Query OpenAlex  (retraction_doi) → retraction year (if available)
    e. Merge all responses → unified record
    f. Flag missing fields + data source tracking

    Parameters
    ──────────
    original_doi   : DOI of the original paper
    retraction_doi : DOI of the retraction notice (optional)
    crossref_email : polite pool email for Crossref
    openalex_email : polite pool email for OpenAlex

    Returns
    ───────
    dict — unified paper record (all UNIFIED_RECORD_KEYS always present)
    """
    record = _empty_record(original_doi, retraction_doi)

    # ── a. Validate ───────────────────────────────────────────────────────────
    doi = clean_doi(original_doi)
    if not doi or not validate_doi_format(doi):
        reason = (
            "original_doi is missing — cannot query APIs"
            if not doi
            else f"original_doi has invalid format ({doi!r}) — cannot query APIs"
        )
        record["doi_warnings"].append(reason)
        record["missing_fields"] = list(UNIFIED_RECORD_KEYS)
        logger.warning(f"[Orchestrator] Skipping invalid original_doi={original_doi!r}")
        return record

    record["doi_original"] = doi

    # ── b. Crossref query ─────────────────────────────────────────────────────
    crossref_data : Optional[dict] = None
    try:
        with CrossrefAPI(email=crossref_email) as crossref:
            crossref_data = crossref.fetch_parsed(doi)

        if crossref_data:
            record["data_sources_used"].append("crossref")
            logger.info(f"[Orchestrator] Crossref OK  doi={doi}")
        else:
            record["doi_warnings"].append(
                f"Crossref returned no data for doi={doi}"
            )
            logger.warning(f"[Orchestrator] Crossref empty  doi={doi}")

    except Exception as e:
        record["doi_warnings"].append(f"Crossref error: {str(e)[:80]}")
        logger.error(f"[Orchestrator] Crossref exception  doi={doi}  {e}")

    # ── c. OpenAlex query (original DOI) ─────────────────────────────────────
    openalex_data : Optional[dict] = None
    try:
        with OpenAlexAPI(email=openalex_email) as openalex:
            openalex_data = openalex.get_citations(doi)

        if openalex_data and openalex_data.get("cited_by_count") is not None:
            record["data_sources_used"].append("openalex")
            logger.info(f"[Orchestrator] OpenAlex OK  doi={doi}")
        else:
            record["doi_warnings"].append(
                f"OpenAlex returned no data for doi={doi}"
            )

    except Exception as e:
        record["doi_warnings"].append(f"OpenAlex error: {str(e)[:80]}")
        logger.error(f"[Orchestrator] OpenAlex exception  doi={doi}  {e}")

    # ── d. OpenAlex query (retraction DOI) ───────────────────────────────────
    retraction_year: Optional[int] = (
        crossref_data.get("retraction_update_year") if crossref_data else None
    )
    notice_abstract_inverted: Optional[dict] = None
    orig_pub_year = None
    pub_candidates = [
        y for y in (
            crossref_data.get("publication_year") if crossref_data else None,
            openalex_data.get("publication_year") if openalex_data else None,
        )
        if isinstance(y, int)
    ]
    if pub_candidates:
        orig_pub_year = min(pub_candidates)

    ret_doi = clean_doi(retraction_doi)
    if ret_doi and validate_doi_format(ret_doi):
        record["doi_retraction"] = ret_doi
        try:
            with OpenAlexAPI(email=openalex_email) as oa_ret:
                ret_work = oa_ret.fetch(ret_doi)
                if ret_work:
                    # Extract notice abstract if distinct from the original paper's abstract
                    raw_notice_abs = ret_work.get("abstract_inverted_index")
                    orig_abs = openalex_data.get("abstract_inverted_index") if openalex_data else None
                    if isinstance(raw_notice_abs, dict) and raw_notice_abs and raw_notice_abs != orig_abs:
                        notice_abstract_inverted = raw_notice_abs

                    if retraction_year is None:
                        oa_ret_pub = ret_work.get("publication_year")
                        created_str = str(ret_work.get("created_date") or "")[:4]
                        oa_ret_created = int(created_str) if created_str.isdigit() else None
                        # Conference proceedings often assign the book volume year to notice DOIs;
                        # prefer OpenAlex created_date when notice publication_year <= original pub_year.
                        if (
                            isinstance(oa_ret_pub, int)
                            and isinstance(oa_ret_created, int)
                            and oa_ret_created > oa_ret_pub
                            and orig_pub_year is not None
                            and oa_ret_pub <= orig_pub_year
                        ):
                            retraction_year = oa_ret_created
                        else:
                            retraction_year = oa_ret_pub or oa_ret_created
                    logger.info(
                        f"[Orchestrator] Retraction DOI OpenAlex OK  "
                        f"doi={ret_doi}  year={retraction_year}"
                    )
        except Exception as e:
            record["doi_warnings"].append(
                f"Retraction DOI query error: {str(e)[:60]}"
            )
    elif retraction_doi is not None and str(retraction_doi).strip():
        record["doi_warnings"].append(
            f"Retraction DOI skipped (missing or invalid format): {str(retraction_doi).strip()!r}"
        )

    # ── e. Merge responses ────────────────────────────────────────────────────
    record = _merge_responses(
        record         = record,
        crossref_data  = crossref_data,
        openalex_data  = openalex_data,
        retraction_year = retraction_year,
        notice_abstract_inverted = notice_abstract_inverted,
    )

    # ── f. Flag missing fields ────────────────────────────────────────────────
    important_fields = [
        "title", "publication_year", "total_citations",
        "publisher", "conference_name", "authors",
    ]
    record["missing_fields"] = [
        f for f in important_fields
        if not record.get(f)
    ]

    logger.info(
        f"[Orchestrator] ✓ Complete  doi={doi}  "
        f"sources={record['data_sources_used']}  "
        f"missing={record['missing_fields']}"
    )

    return record


# ─────────────────────────────────────────────────────────────────────────────
# _merge_responses() — Combine Crossref + OpenAlex into unified record
# ─────────────────────────────────────────────────────────────────────────────

def _merge_responses(
    record         : dict,
    crossref_data  : Optional[dict],
    openalex_data  : Optional[dict],
    retraction_year: Optional[int],
    notice_abstract_inverted: Optional[dict] = None,
) -> dict:
    """
    Merge Crossref and OpenAlex data into the unified record.

    Priority
    ────────
    - title           : Crossref → OpenAlex fallback
    - authors         : Crossref → OpenAlex fallback
    - institutions    : OpenAlex (richer) → Crossref fallback
    - citations       : OpenAlex (cited_by_count) → Crossref fallback
    - counts_by_year  : OpenAlex only
    - fwci            : OpenAlex only
    - publisher       : Crossref → OpenAlex fallback
    - conference_name : Crossref container_title → OpenAlex container_title
    - retraction flags: each from their own source
    """
    cr = crossref_data or {}
    oa = openalex_data or {}

    # ── Metadata (Crossref primary) ───────────────────────────────────────────
    record["title"]            = (
        cr.get("title")
        or _get_oa_field(oa, "title")
        or "Unknown Title"
    )
    record["authors"]          = (
        cr.get("authors")
        or _get_oa_field(oa, "authors")
        or []
    )
    record["institutions"]     = (
        oa.get("institutions_list")
        or cr.get("affiliations")
        or []
    )
    pub_candidates = [
        y for y in (cr.get("publication_year"), oa.get("publication_year"))
        if isinstance(y, int)
    ]
    record["publication_year"] = (
        min(pub_candidates)
        if pub_candidates
        else (cr.get("publication_year") or oa.get("publication_year"))
    )
    record["publisher"]        = (
        cr.get("publisher")
        or "Unknown"
    )
    record["conference_name"]  = (
        cr.get("container_title")
        or "Unknown"
    )

    # ── Citation data (OpenAlex primary) ──────────────────────────────────────
    record["total_citations"]  = (
        oa.get("cited_by_count")
        if oa.get("cited_by_count") is not None
        else cr.get("total_citations_crossref", 0)
    )
    record["counts_by_year"]   = oa.get("counts_by_year", [])
    record["fwci"]             = oa.get("fwci")
    record["primary_topic"]     = oa.get("primary_topic")
    record["reference_count"]   = cr.get("reference_count", 0)
    record["abstract_inverted"] = notice_abstract_inverted

    # ── Retraction flags (each source independently) ──────────────────────────
    record["is_retracted_crossref"] = cr.get("is_retracted_crossref", False)
    record["is_retracted_openalex"] = bool(oa.get("is_retracted", False))

    # ── Retraction year ───────────────────────────────────────────────────────
    record["retraction_year"] = retraction_year

    return record


def _get_oa_field(oa_citations: dict, field: str):
    """
    OpenAlex get_citations() returns a flat dict.
    Some fields like title/authors aren't in get_citations() —
    this safely returns None for missing keys.
    """
    return oa_citations.get(field)


# ─────────────────────────────────────────────────────────────────────────────
# query_batch()
# ─────────────────────────────────────────────────────────────────────────────

def query_batch(
    doi_pairs      : list[tuple[str, str]],
    crossref_email : str = CROSSREF_EMAIL,
    openalex_email : str = OPENALEX_EMAIL,
    progress_cb    = None,
) -> list[dict]:
    """
    Query multiple DOI pairs sequentially.

    Parameters
    ──────────
    doi_pairs    : list of (original_doi, retraction_doi) tuples
    crossref_email, openalex_email : polite pool emails
    progress_cb  : optional callable(current, total) for progress updates

    Returns
    ───────
    list[dict] — one unified record per DOI pair
    """
    results: list[dict] = []
    total = len(doi_pairs)

    for i, (orig_doi, ret_doi) in enumerate(doi_pairs, start=1):
        logger.info(
            f"[Orchestrator] Batch {i}/{total}  "
            f"doi={orig_doi}"
        )

        record = query_paper(
            original_doi   = orig_doi,
            retraction_doi = ret_doi,
            crossref_email = crossref_email,
            openalex_email = openalex_email,
        )
        results.append(record)

        if progress_cb and callable(progress_cb):
            progress_cb(i, total)

    logger.info(
        f"[Orchestrator] Batch complete  "
        f"total={total}  "
        f"success={sum(1 for r in results if r['data_sources_used'])}"
    )
    return results