# apis/base_api.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — BaseAPI Abstract Class
# All API integrations (Crossref, OpenAlex, Scopus, etc.) inherit from this.
#
# Provides:
#   • Abstract interface  → fetch / verify_retraction / get_citations
#   • HTTP request engine → _make_request() with retry + backoff
#   • Rate limiting       → _rate_limit() (configurable delay)
#   • Header builder      → _get_headers() with User-Agent + polite email
#   • Error handler       → _handle_error() for 4xx / 5xx responses
#   • DB logger           → _log_request() writes to processing_log table
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import time
import logging
import requests

from abc        import ABC, abstractmethod
from datetime   import datetime
from typing     import Optional

from core.config        import API_TIMEOUT, API_MAX_RETRIES, API_RETRY_DELAY
from core.cache_manager import log_processing

# ─────────────────────────────────────────────────────────────────────────────
# Module-level logger
# ─────────────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level  = logging.INFO,
    format = "%(asctime)s  [%(levelname)s]  %(name)s  →  %(message)s",
    datefmt= "%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger("RetractVision.API")


# ─────────────────────────────────────────────────────────────────────────────
# Retry-able HTTP status codes
# ─────────────────────────────────────────────────────────────────────────────

RETRYABLE_CODES: set[int] = {
    429,   # Too Many Requests  — back off and retry
    500,   # Internal Server Error
    502,   # Bad Gateway
    503,   # Service Unavailable
    504,   # Gateway Timeout
}

# Human-readable error descriptions
HTTP_ERROR_MESSAGES: dict[int, str] = {
    400 : "Bad Request — malformed DOI or query",
    401 : "Unauthorised — check API credentials",
    403 : "Forbidden — access denied",
    404 : "Not Found — DOI does not exist in this source",
    429 : "Rate Limited — too many requests, backing off",
    500 : "Internal Server Error — API side issue",
    502 : "Bad Gateway",
    503 : "Service Unavailable — API temporarily down",
    504 : "Gateway Timeout",
}


# ─────────────────────────────────────────────────────────────────────────────
# Custom Exceptions
# ─────────────────────────────────────────────────────────────────────────────

class APIError(Exception):
    """Raised when an API call fails after all retries."""
    def __init__(self, message: str, status_code: int = None, doi: str = None):
        super().__init__(message)
        self.status_code = status_code
        self.doi         = doi


class RateLimitError(APIError):
    """Raised specifically for 429 Too Many Requests."""
    pass


class DOINotFoundError(APIError):
    """Raised when a DOI returns HTTP 404."""
    pass


# ─────────────────────────────────────────────────────────────────────────────
# BaseAPI Abstract Class
# ─────────────────────────────────────────────────────────────────────────────

class BaseAPI(ABC):
    """
    Abstract base class for all RetractVision API integrations.

    Subclasses MUST implement:
        fetch(doi)               → dict
        verify_retraction(doi)   → bool
        get_citations(doi)       → dict

    Subclasses inherit for free:
        _make_request(url)       → dict   (retry + backoff)
        _rate_limit()                     (polite delay)
        _get_headers()           → dict   (User-Agent + email)
        _handle_error(...)                (status code routing)
        _log_request(...)                 (DB + console logging)
    """

    # ── Constructor ───────────────────────────────────────────────────────────

    def __init__(
        self,
        email    : str,
        base_url : str,
        source   : str,
        rate_limit_delay : float = 0.5,
    ) -> None:
        """
        Parameters
        ──────────
        email            : Polite pool email (improves rate limits)
        base_url         : API root URL e.g. "https://api.crossref.org/works/"
        source           : Short name  e.g. "crossref" | "openalex"
        rate_limit_delay : Seconds to wait between requests (default 0.5s)
        """
        self.email             = email
        self.base_url          = base_url.rstrip("/")
        self.source            = source.lower()
        self.rate_limit_delay  = rate_limit_delay
        self.max_retries       = API_MAX_RETRIES    # from config (default 3)
        self.timeout           = API_TIMEOUT        # from config (default 15s)
        self.retry_base_delay  = API_RETRY_DELAY    # from config (default 1.5s)

        # Per-instance request session (connection pooling)
        self._session          = requests.Session()
        self._session.headers.update(self._get_headers())

        logger.info(
            f"[{self.source.upper()}] BaseAPI initialised  "
            f"base_url={self.base_url}"
        )

    # ─────────────────────────────────────────────────────────────────────────
    # Abstract Methods — subclasses MUST override these
    # ─────────────────────────────────────────────────────────────────────────

    @abstractmethod
    def fetch(self, doi: str) -> dict:
        """
        Fetch full metadata for a given DOI.

        Returns
        ───────
        dict — raw API response parsed as Python dict
             — empty dict {} if not found
        """
        ...

    @abstractmethod
    def verify_retraction(self, doi: str) -> bool:
        """
        Check whether a DOI is marked as retracted in this source.

        Returns
        ───────
        True  — confirmed retracted
        False — not retracted or not found
        """
        ...

    @abstractmethod
    def get_citations(self, doi: str) -> dict:
        """
        Retrieve citation count and related citation metadata.

        Returns
        ───────
        dict with at minimum:
            {
              "doi"            : str,
              "cited_by_count" : int,
              "source"         : str,
            }
        """
        ...

    # ─────────────────────────────────────────────────────────────────────────
    # _get_headers() — Build request headers
    # ─────────────────────────────────────────────────────────────────────────

    def _get_headers(self) -> dict:
        """
        Build HTTP request headers.

        Includes:
        - User-Agent  : identifies RetractVision (good API citizenship)
        - From        : polite pool email for Crossref / OpenAlex
        - Accept      : JSON responses only
        """
        return {
            "User-Agent" : (
                f"RetractVision/1.0 "
                f"(bibliographic-retraction-analysis; "
                f"mailto:{self.email})"
            ),
            "From"   : self.email,
            "Accept" : "application/json",
        }

    # ─────────────────────────────────────────────────────────────────────────
    # _rate_limit() — Polite delay between requests
    # ─────────────────────────────────────────────────────────────────────────

    def _rate_limit(self) -> None:
        """
        Sleep for rate_limit_delay seconds between consecutive requests.
        Prevents API banning and respects server load.
        """
        time.sleep(self.rate_limit_delay)

    # ─────────────────────────────────────────────────────────────────────────
    # _make_request() — Core HTTP engine with retry + exponential backoff
    # ─────────────────────────────────────────────────────────────────────────

    def _make_request(self, url: str, doi: str = "unknown") -> dict:
        """
        Make a GET request with automatic retry and exponential backoff.

        Retry Logic
        ───────────
        Attempt 1  → immediate
        Attempt 2  → wait 1.5s  (retry_base_delay × 2^0)
        Attempt 3  → wait 3.0s  (retry_base_delay × 2^1)
        Attempt 4  → wait 6.0s  (retry_base_delay × 2^2)
        After max_retries → raise APIError

        Parameters
        ──────────
        url : full request URL
        doi : DOI string (for logging only)

        Returns
        ───────
        dict — parsed JSON response

        Raises
        ──────
        DOINotFoundError  — on HTTP 404
        RateLimitError    — on HTTP 429 after retries exhausted
        APIError          — on all other unrecoverable errors
        """
        last_exception: Exception = None

        for attempt in range(1, self.max_retries + 1):

            try:
                logger.info(
                    f"[{self.source.upper()}] "
                    f"Request attempt {attempt}/{self.max_retries}  "
                    f"doi={doi}"
                )

                response = self._session.get(
                    url,
                    timeout = self.timeout,
                    headers = self._get_headers(),
                )

                # ── SUCCESS ───────────────────────────────────────────────────
                if response.status_code == 200:
                    self._log_request(doi, self.source, "success")
                    logger.info(
                        f"[{self.source.upper()}] "
                        f"✓ 200 OK  doi={doi}"
                    )
                    return response.json()

                # ── NOT FOUND (no retry) ──────────────────────────────────────
                if response.status_code == 404:
                    self._handle_error(404, doi)
                    self._log_request(doi, self.source, "not_found")
                    return {}

                # ── RETRYABLE ERROR ───────────────────────────────────────────
                if response.status_code in RETRYABLE_CODES:
                    wait_seconds = self.retry_base_delay * (2 ** (attempt - 1))
                    logger.warning(
                        f"[{self.source.upper()}] "
                        f"HTTP {response.status_code} — "
                        f"retrying in {wait_seconds:.1f}s  "
                        f"(attempt {attempt}/{self.max_retries})"
                    )
                    self._handle_error(response.status_code, doi)

                    if attempt < self.max_retries:
                        time.sleep(wait_seconds)
                        continue
                    else:
                        # All retries exhausted
                        raise RateLimitError(
                            f"HTTP {response.status_code} after "
                            f"{self.max_retries} attempts for doi={doi}",
                            status_code = response.status_code,
                            doi         = doi,
                        )

                # ── NON-RETRYABLE CLIENT ERROR (4xx) ─────────────────────────
                self._handle_error(response.status_code, doi)
                self._log_request(
                    doi, self.source,
                    f"http_error_{response.status_code}"
                )
                return {}

            # ── TIMEOUT ───────────────────────────────────────────────────────
            except requests.exceptions.Timeout:
                wait_seconds = self.retry_base_delay * (2 ** (attempt - 1))
                logger.warning(
                    f"[{self.source.upper()}] "
                    f"Timeout on attempt {attempt}/{self.max_retries}  "
                    f"doi={doi}  — retrying in {wait_seconds:.1f}s"
                )
                last_exception = APIError(
                    f"Request timed out after {self.timeout}s  doi={doi}",
                    doi=doi
                )
                if attempt < self.max_retries:
                    time.sleep(wait_seconds)
                    continue

            # ── CONNECTION ERROR ───────────────────────────────────────────────
            except requests.exceptions.ConnectionError as e:
                wait_seconds = self.retry_base_delay * (2 ** (attempt - 1))
                logger.warning(
                    f"[{self.source.upper()}] "
                    f"Connection error attempt {attempt}/{self.max_retries}  "
                    f"doi={doi}  — retrying in {wait_seconds:.1f}s  "
                    f"detail={str(e)[:80]}"
                )
                last_exception = APIError(
                    f"Connection error: {str(e)[:120]}",
                    doi=doi
                )
                if attempt < self.max_retries:
                    time.sleep(wait_seconds)
                    continue

            # ── JSON DECODE ERROR ─────────────────────────────────────────────
            except requests.exceptions.JSONDecodeError as e:
                logger.error(
                    f"[{self.source.upper()}] "
                    f"JSON decode error  doi={doi}  detail={e}"
                )
                self._log_request(doi, self.source, "json_error")
                return {}

            # ── UNEXPECTED ERROR ──────────────────────────────────────────────
            except Exception as e:
                logger.error(
                    f"[{self.source.upper()}] "
                    f"Unexpected error  doi={doi}  "
                    f"type={type(e).__name__}  detail={e}"
                )
                last_exception = e
                break

        # ── ALL RETRIES EXHAUSTED ─────────────────────────────────────────────
        self._log_request(doi, self.source, "failed_all_retries")
        raise APIError(
            f"All {self.max_retries} attempts failed for doi={doi}  "
            f"source={self.source}",
            doi=doi,
        ) from last_exception

    # ─────────────────────────────────────────────────────────────────────────
    # _handle_error() — Route HTTP error codes to log messages
    # ─────────────────────────────────────────────────────────────────────────

    def _handle_error(self, status_code: int, doi: str) -> None:
        """
        Log a human-readable message for each HTTP error code.
        Does NOT raise — callers decide whether to retry or abort.

        Parameters
        ──────────
        status_code : HTTP response status code
        doi         : DOI being fetched (for log context)
        """
        message = HTTP_ERROR_MESSAGES.get(
            status_code,
            f"Unexpected HTTP {status_code}"
        )
        log_level = logging.WARNING if status_code in RETRYABLE_CODES \
                    else logging.ERROR

        logger.log(
            log_level,
            f"[{self.source.upper()}] "
            f"HTTP {status_code} — {message}  doi={doi}"
        )

    # ─────────────────────────────────────────────────────────────────────────
    # _log_request() — Persist to SQLite processing_log table
    # ─────────────────────────────────────────────────────────────────────────

    def _log_request(
        self,
        doi    : str,
        source : str,
        status : str,
        error  : str = None,
    ) -> None:
        """
        Write an API call event to the SQLite processing_log table.

        Parameters
        ──────────
        doi    : DOI string
        source : "crossref" | "openalex"
        status : "success" | "not_found" | "http_error_xxx" | "failed_all_retries"
        error  : optional error detail string
        """
        try:
            log_processing(
                doi           = doi,
                status        = status,
                error_message = error,
            )
        except Exception as e:
            # Never let logging crash the main request flow
            logger.warning(f"[_log_request] Could not write to DB: {e}")

    # ─────────────────────────────────────────────────────────────────────────
    # _build_url() — Convenience URL builder
    # ─────────────────────────────────────────────────────────────────────────

    def _build_url(self, doi: str) -> str:
        """
        Construct a full API URL from base_url + DOI.

        Example
        ───────
        base_url = "https://api.crossref.org/works/"
        doi      = "10.1000/xyz123"
        result   = "https://api.crossref.org/works/10.1000/xyz123"
        """
        return f"{self.base_url}/{doi.strip()}"

    # ─────────────────────────────────────────────────────────────────────────
    # __repr__ — Readable string representation
    # ─────────────────────────────────────────────────────────────────────────

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}("
            f"source={self.source!r}, "
            f"base_url={self.base_url!r}, "
            f"max_retries={self.max_retries})"
        )

    # ─────────────────────────────────────────────────────────────────────────
    # close() — Clean up session
    # ─────────────────────────────────────────────────────────────────────────

    def close(self) -> None:
        """Close the underlying requests.Session (free connections)."""
        self._session.close()
        logger.info(f"[{self.source.upper()}] Session closed.")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()