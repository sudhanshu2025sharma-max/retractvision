# apis/openalex_api.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — OpenAlex API Implementation
# Endpoint: https://api.openalex.org/works/doi:{DOI}
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations
import logging
from typing import Optional

from apis.base_api      import BaseAPI, APIError
from core.cache_manager import cache_get, cache_set
from core.config        import OPENALEX_BASE, OPENALEX_EMAIL
from core.doi_manager   import RETRACTION_NOTE_KEYWORDS

logger = logging.getLogger("RetractVision.OpenAlex")

SOURCE = "openalex"


class OpenAlexAPI(BaseAPI):
    """
    OpenAlex REST API client.

    Inherits from BaseAPI:
        _make_request()  — retry + backoff
        _rate_limit()    — polite delay
        _get_headers()   — User-Agent + email
        _log_request()   — SQLite logging
    """

    def __init__(self, email: str = OPENALEX_EMAIL):
        super().__init__(
            email            = email,
            base_url         = OPENALEX_BASE,
            source           = SOURCE,
            rate_limit_delay = 0.5,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # _build_url() override — OpenAlex uses "doi:" not "/"
    # ─────────────────────────────────────────────────────────────────────────

    def _build_url(self, doi: str) -> str:
        """
        OpenAlex URL format:
        https://api.openalex.org/works/doi:10.1234/abc
        (base_url already ends with "doi:")
        """
        return f"{self.base_url}{doi.strip()}"

    # ─────────────────────────────────────────────────────────────────────────
    # fetch()
    # ─────────────────────────────────────────────────────────────────────────

    def fetch(self, doi: str) -> Optional[dict]:
        """
        Fetch raw OpenAlex JSON for a DOI.

        Returns
        ───────
        dict  — full OpenAlex work object
        None  — if not found or error
        """
        doi = doi.strip().lower()

        # ── Cache check ───────────────────────────────────────────────────────
        cached = cache_get(doi, SOURCE)
        if cached is not None:
            logger.info(f"[OpenAlex] Cache HIT  doi={doi}")
            return cached

        # ── Live request ──────────────────────────────────────────────────────
        url = self._build_url(doi)
        self._rate_limit()

        try:
            raw = self._make_request(url, doi=doi)
        except APIError as e:
            logger.error(f"[OpenAlex] fetch failed  doi={doi}  {e}")
            return None

        if not raw:
            return None

        # OpenAlex returns the work object directly (no wrapper)
        # Validate it looks like a real work object
        if "id" not in raw and "doi" not in raw:
            logger.warning(f"[OpenAlex] Unexpected response structure  doi={doi}")
            return None

        # ── Cache ─────────────────────────────────────────────────────────────
        cache_set(doi, SOURCE, raw)
        return raw

    # ─────────────────────────────────────────────────────────────────────────
    # verify_retraction()
    # ─────────────────────────────────────────────────────────────────────────

    def verify_retraction(self, doi: str) -> bool:
        """
        Check if OpenAlex marks this work as retracted.

        OpenAlex signals retraction via:
        - is_retracted == True
        - title contains retraction keywords

        Returns
        ───────
        True  — confirmed retracted
        False — not retracted or not found
        """
        work = self.fetch(doi)
        if not work:
            return False

        # Check 1: is_retracted field
        if work.get("is_retracted") is True:
            logger.info(
                f"[OpenAlex] Retraction confirmed via is_retracted  doi={doi}"
            )
            return True

        # Check 2: title keywords
        title = ""
        title_data = work.get("title", "")
        if isinstance(title_data, str):
            title = title_data
        elif isinstance(title_data, list) and title_data:
            title = title_data[0]

        if self.detect_retraction_note(work):
            logger.info(
                f"[OpenAlex] Retraction confirmed via title keywords  doi={doi}"
            )
            return True

        return False

    # ─────────────────────────────────────────────────────────────────────────
    # get_citations()
    # ─────────────────────────────────────────────────────────────────────────

    def get_citations(self, doi: str) -> dict:
        """
        Get full citation data from OpenAlex.

        Returns
        ───────
        dict:
            doi               : str
            cited_by_count    : int
            counts_by_year    : list[dict]  [{year, cited_by_count}]
            fwci              : float | None
            is_retracted      : bool
            publication_year  : int | None
            primary_topic     : str | None
            institutions_list : list[str]
            source            : "openalex"
        """
        work = self.fetch(doi)
        if not work:
            return {
                "doi"              : doi,
                "cited_by_count"   : 0,
                "counts_by_year"   : [],
                "fwci"             : None,
                "is_retracted"     : False,
                "publication_year" : None,
                "primary_topic"    : None,
                "institutions_list": [],
                "abstract_inverted_index": None,
                "source"           : SOURCE,
            }

        # counts_by_year — sparse array sorted descending by year
        counts_by_year = sorted(
            work.get("counts_by_year", []),
            key     = lambda x: x.get("year", 0),
            reverse = True,
        )

        # Primary topic
        primary_topic = None
        topics = work.get("topics", [])
        if topics:
            primary_topic = topics[0].get("display_name")

        # fwci (Field-Weighted Citation Impact)
        fwci = work.get("fwci", None)

        return {
            "doi"              : doi,
            "cited_by_count"   : int(work.get("cited_by_count", 0)),
            "counts_by_year"   : counts_by_year,
            "fwci"             : float(fwci) if fwci is not None else None,
            "is_retracted"     : bool(work.get("is_retracted", False)),
            "publication_year" : work.get("publication_year"),
            "primary_topic"    : primary_topic,
            "institutions_list": self.parse_institutions(
                work.get("authorships", [])
            ),
            "abstract_inverted_index": work.get("abstract_inverted_index"),
            "source"           : SOURCE,
        }

    # ─────────────────────────────────────────────────────────────────────────
    # detect_retraction_note()
    # ─────────────────────────────────────────────────────────────────────────

    def detect_retraction_note(self, work: dict) -> bool:
        """
        Check if a work's title contains retraction note keywords.

        Parameters
        ──────────
        work : raw OpenAlex work dict

        Returns
        ───────
        True  — title matches a retraction keyword
        False — no match or no title
        """
        if not work:
            return False

        title_raw = work.get("title", "")
        if isinstance(title_raw, list):
            title = " ".join(title_raw)
        else:
            title = str(title_raw) if title_raw else ""

        title_lower = title.lower().strip()

        for keyword in RETRACTION_NOTE_KEYWORDS:
            if keyword in title_lower:
                return True
        return False

    # ─────────────────────────────────────────────────────────────────────────
    # parse_institutions()
    # ─────────────────────────────────────────────────────────────────────────

    def parse_institutions(self, authorships: list) -> list[str]:
        """
        Extract unique institution names from an authorships list.

        OpenAlex authorships structure:
        [
          {
            "author": {"display_name": "..."},
            "institutions": [
              {"display_name": "MIT", "country_code": "US"},
              ...
            ]
          },
          ...
        ]

        Returns
        ───────
        list[str] — unique institution display names
        """
        seen         : set[str]  = set()
        institutions : list[str] = []

        for authorship in authorships:
            for inst in authorship.get("institutions", []):
                name = inst.get("display_name", "").strip()
                if name and name not in seen:
                    seen.add(name)
                    institutions.append(name)

        return institutions

    # ─────────────────────────────────────────────────────────────────────────
    # parse_response()
    # ─────────────────────────────────────────────────────────────────────────

    def parse_response(self, work: dict) -> dict:
        """
        Parse a full OpenAlex work object into a clean structured dict.

        Returns
        ───────
        dict with keys:
            doi, openalex_id, title, authors, affiliations,
            publication_year, publisher, container_title,
            doi_type, is_retracted_openalex,
            total_citations_openalex, counts_by_year,
            fwci, primary_topic, institutions_list,
            open_access, language
        """
        if not work:
            return {}

        # Title
        title_raw = work.get("title", "")
        title     = (
            title_raw[0].strip()
            if isinstance(title_raw, list) and title_raw
            else str(title_raw).strip() if title_raw
            else "Unknown Title"
        )

        # Authors
        authors = []
        for authorship in work.get("authorships", []):
            name = authorship.get("author", {}).get("display_name", "")
            if name:
                authors.append(name)

        # Institutions
        institutions = self.parse_institutions(work.get("authorships", []))

        # Container / venue
        venue      = work.get("primary_location", {}) or {}
        source     = venue.get("source", {}) or {}
        container  = source.get("display_name", "Unknown")

        # Open access
        oa        = work.get("open_access", {}) or {}
        open_access = oa.get("is_oa", False)

        # counts_by_year sorted descending
        counts_by_year = sorted(
            work.get("counts_by_year", []),
            key=lambda x: x.get("year", 0),
            reverse=True,
        )

        # Primary topic
        topics        = work.get("topics", [])
        primary_topic = topics[0].get("display_name") if topics else None

        return {
            "doi"                      : (work.get("doi") or "").replace(
                "https://doi.org/", ""
            ).lower(),
            "openalex_id"              : work.get("id", ""),
            "title"                    : title,
            "authors"                  : authors,
            "affiliations"             : institutions,
            "publication_year"         : work.get("publication_year"),
            "publisher"                : (
                source.get("host_organization_name") or "Unknown"
            ),
            "container_title"          : container,
            "doi_type"                 : work.get("type", "unknown"),
            "is_retracted_openalex"    : bool(work.get("is_retracted", False)),
            "total_citations_openalex" : int(work.get("cited_by_count", 0)),
            "counts_by_year"           : counts_by_year,
            "fwci"                     : work.get("fwci"),
            "primary_topic"            : primary_topic,
            "institutions_list"        : institutions,
            "open_access"              : open_access,
            "language"                 : work.get("language", None),
        }

    # ─────────────────────────────────────────────────────────────────────────
    # fetch_parsed()
    # ─────────────────────────────────────────────────────────────────────────

    def fetch_parsed(self, doi: str) -> Optional[dict]:
        """Convenience: fetch + parse in one call."""
        work = self.fetch(doi)
        if not work:
            return None
        return self.parse_response(work)