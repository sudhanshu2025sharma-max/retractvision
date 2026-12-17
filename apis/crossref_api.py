# apis/crossref_api.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — Crossref API Implementation
# Endpoint: https://api.crossref.org/works/{DOI}
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations
import logging
from typing import Optional

from apis.base_api      import BaseAPI, APIError, DOINotFoundError
from core.cache_manager import cache_get, cache_set, log_processing
from core.config        import CROSSREF_BASE, CROSSREF_EMAIL

logger = logging.getLogger("RetractVision.Crossref")

SOURCE = "crossref"


class CrossrefAPI(BaseAPI):
    """
    Crossref REST API client.

    Inherits from BaseAPI:
        _make_request()   — retry + backoff
        _rate_limit()     — polite delay
        _get_headers()    — User-Agent + email
        _log_request()    — SQLite logging
    """

    def __init__(self, email: str = CROSSREF_EMAIL):
        super().__init__(
            email            = email,
            base_url         = CROSSREF_BASE,
            source           = SOURCE,
            rate_limit_delay = 0.5,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # fetch()
    # ─────────────────────────────────────────────────────────────────────────

    def fetch(self, doi: str) -> Optional[dict]:
        """
        Fetch raw Crossref JSON for a DOI.

        Returns
        ───────
        dict  — full Crossref message block
        None  — if DOI not found or error
        """
        doi = doi.strip().lower()

        # ── Cache check ───────────────────────────────────────────────────────
        cached = cache_get(doi, SOURCE)
        if cached is not None:
            logger.info(f"[Crossref] Cache HIT  doi={doi}")
            return cached

        # ── Live request ──────────────────────────────────────────────────────
        url = self._build_url(doi)
        self._rate_limit()

        try:
            raw = self._make_request(url, doi=doi)
        except APIError as e:
            logger.error(f"[Crossref] fetch failed  doi={doi}  {e}")
            return None

        if not raw:
            return None

        # Crossref wraps response in {"status":"ok","message":{...}}
        message = raw.get("message", {})
        if not message:
            logger.warning(f"[Crossref] Empty message block  doi={doi}")
            return None

        # ── Cache the message block ───────────────────────────────────────────
        cache_set(doi, SOURCE, message)
        return message

    # ─────────────────────────────────────────────────────────────────────────
    # verify_retraction()
    # ─────────────────────────────────────────────────────────────────────────

    def verify_retraction(self, doi: str) -> bool:
        """
        Check if Crossref marks this DOI as retracted.

        Crossref signals retractions via:
        - message.update-to[].type == "retraction"
        - message.relation.is-retracted-by (list)
        - message.type == "retraction"

        Returns
        ───────
        True  — confirmed retracted
        False — not retracted or not found
        """
        message = self.fetch(doi)
        if not message:
            return False

        # Check 1: update-to list
        for update in message.get("update-to", []):
            if str(update.get("type", "")).lower() == "retraction":
                logger.info(f"[Crossref] Retraction confirmed via update-to  doi={doi}")
                return True

        # Check 2: type field
        if str(message.get("type", "")).lower() == "retraction":
            logger.info(f"[Crossref] Retraction confirmed via type field  doi={doi}")
            return True

        # Check 3: relation.is-retracted-by
        relation = message.get("relation", {})
        if relation.get("is-retracted-by"):
            logger.info(f"[Crossref] Retraction confirmed via relation  doi={doi}")
            return True

        return False

    # ─────────────────────────────────────────────────────────────────────────
    # get_citations()
    # ─────────────────────────────────────────────────────────────────────────

    def get_citations(self, doi: str) -> dict:
        """
        Get citation count from Crossref.

        Returns
        ───────
        dict:
            doi             : str
            cited_by_count  : int
            reference_count : int
            source          : "crossref"
        """
        message = self.fetch(doi)
        if not message:
            return {
                "doi"            : doi,
                "cited_by_count" : 0,
                "reference_count": 0,
                "source"         : SOURCE,
            }

        return {
            "doi"            : doi,
            "cited_by_count" : int(message.get("is-referenced-by-count", 0)),
            "reference_count": int(message.get("references-count", 0)),
            "source"         : SOURCE,
        }

    # ─────────────────────────────────────────────────────────────────────────
    # parse_response()
    # ─────────────────────────────────────────────────────────────────────────

    def parse_response(self, message: dict) -> dict:
        """
        Parse a Crossref message block into a clean structured dict.

        Parameters
        ──────────
        message : the "message" block from a Crossref API response

        Returns
        ───────
        dict with keys:
            doi, title, authors, affiliations,
            publication_year, publisher,
            container_title, doi_type,
            is_retracted_crossref,
            total_citations_crossref,
            reference_count, issn, url
        """
        if not message:
            return {}

        # ── Title ─────────────────────────────────────────────────────────────
        title_list = message.get("title", [])
        title      = title_list[0].strip() if title_list else "Unknown Title"

        # ── Authors ───────────────────────────────────────────────────────────
        authors       = []
        affiliations  = []
        for author in message.get("author", []):
            given  = author.get("given", "")
            family = author.get("family", "")
            name   = f"{given} {family}".strip()
            if name:
                authors.append(name)
            # Affiliations
            for aff in author.get("affiliation", []):
                aff_name = aff.get("name", "")
                if aff_name and aff_name not in affiliations:
                    affiliations.append(aff_name)

        # ── Publication year ──────────────────────────────────────────────────
        # Check online/issued dates alongside print so print-lagged conference
        # volumes don't clip earlier citations.
        candidate_years = []
        for date_field in ["published-online", "issued", "published-print"]:
            date_parts = (
                message.get(date_field, {})
                       .get("date-parts", [[]])
            )
            if date_parts and date_parts[0]:
                try:
                    candidate_years.append(int(date_parts[0][0]))
                except (ValueError, IndexError):
                    continue
        pub_year = min(candidate_years) if candidate_years else None

        # ── Container (journal/proceedings) ───────────────────────────────────
        container_list = message.get("container-title", [])
        container      = container_list[0] if container_list else "Unknown"

        # ── Retraction check & update year ────────────────────────────────────
        is_retracted = False
        retraction_update_year = None
        for update in message.get("update-to", []):
            if str(update.get("type", "")).lower() == "retraction":
                is_retracted = True
                upd_parts = (update.get("updated") or {}).get("date-parts", [[]])
                if upd_parts and upd_parts[0]:
                    try:
                        yr = int(upd_parts[0][0])
                        if retraction_update_year is None or yr < retraction_update_year:
                            retraction_update_year = yr
                    except (ValueError, IndexError, TypeError):
                        pass
        if str(message.get("type", "")).lower() == "retraction":
            is_retracted = True

        # ── ISSN ──────────────────────────────────────────────────────────────
        issn_list = message.get("ISSN", [])
        issn      = issn_list[0] if issn_list else None

        # ── URL ───────────────────────────────────────────────────────────────
        url = message.get("URL", None)

        return {
            "doi"                     : message.get("DOI", "").lower(),
            "title"                   : title,
            "authors"                 : authors,
            "affiliations"            : affiliations,
            "publication_year"        : pub_year,
            "retraction_update_year"  : retraction_update_year,
            "publisher"               : message.get("publisher", "Unknown"),
            "container_title"         : container,
            "doi_type"                : message.get("type", "unknown"),
            "is_retracted_crossref"   : is_retracted,
            "total_citations_crossref": int(
                message.get("is-referenced-by-count", 0)
            ),
            "reference_count"         : int(
                message.get("references-count", 0)
            ),
            "issn"                    : issn,
            "url"                     : url,
        }

    # ─────────────────────────────────────────────────────────────────────────
    # fetch_parsed()
    # ─────────────────────────────────────────────────────────────────────────

    def fetch_parsed(self, doi: str) -> Optional[dict]:
        """
        Convenience: fetch + parse in one call.

        Returns
        ───────
        dict  — parsed structured response
        None  — if DOI not found
        """
        message = self.fetch(doi)
        if not message:
            return None
        return self.parse_response(message)