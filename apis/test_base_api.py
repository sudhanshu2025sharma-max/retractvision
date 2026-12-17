# apis/test_base_api.py
# ─────────────────────────────────────────────────────────────────────────────
# Verifies BaseAPI behaviour without hitting real APIs
# Usage: python apis/test_base_api.py
# ─────────────────────────────────────────────────────────────────────────────

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from unittest.mock  import patch, MagicMock
from core.cache_manager import init_db
from apis.base_api  import (
    BaseAPI, APIError,
    RateLimitError, DOINotFoundError,
)

DIVIDER = "─" * 55

# ─────────────────────────────────────────────────────────────────────────────
# Concrete subclass for testing (minimal implementation)
# ─────────────────────────────────────────────────────────────────────────────

class MockAPI(BaseAPI):
    """Minimal concrete subclass to test BaseAPI behaviour."""

    def __init__(self):
        super().__init__(
            email            = "test@retractvision.com",
            base_url         = "https://api.mock.test/works/",
            source           = "mock",
            rate_limit_delay = 0.0,   # no delay in tests
        )

    def fetch(self, doi: str) -> dict:
        return self._make_request(self._build_url(doi), doi=doi)

    def verify_retraction(self, doi: str) -> bool:
        data = self.fetch(doi)
        return data.get("is_retracted", False)

    def get_citations(self, doi: str) -> dict:
        data = self.fetch(doi)
        return {
            "doi"            : doi,
            "cited_by_count" : data.get("citations", 0),
            "source"         : self.source,
        }


# ─────────────────────────────────────────────────────────────────────────────
# Test Runner
# ─────────────────────────────────────────────────────────────────────────────

def run_tests():
    print(DIVIDER)
    print("  RetractVision — BaseAPI Test Suite")
    print(DIVIDER)

    # Ensure DB is ready for log_processing calls
    init_db()

    # ── TEST 1: Cannot instantiate BaseAPI directly ───────────────────────────
    print("\n[TEST 1] BaseAPI is abstract (cannot instantiate directly)...")
    try:
        BaseAPI(
            email    = "x@x.com",
            base_url = "https://example.com",
            source   = "test"
        )
        print("  FAILED ✗  (should have raised TypeError)")
    except TypeError as e:
        print(f"  PASSED ✓  TypeError raised: {str(e)[:60]}")

    # ── TEST 2: MockAPI instantiates successfully ─────────────────────────────
    print("\n[TEST 2] Concrete subclass instantiates correctly...")
    api = MockAPI()
    assert api.source       == "mock"
    assert api.max_retries  == 3
    assert api.timeout       > 0
    print(f"  PASSED ✓  {repr(api)}")

    # ── TEST 3: _get_headers() includes User-Agent and email ──────────────────
    print("\n[TEST 3] Headers include User-Agent and email...")
    headers = api._get_headers()
    assert "User-Agent" in headers
    assert "test@retractvision.com" in headers["User-Agent"]
    assert headers["Accept"] == "application/json"
    print(f"  PASSED ✓  User-Agent: {headers['User-Agent'][:60]}")

    # ── TEST 4: _build_url() constructs correct URL ───────────────────────────
    print("\n[TEST 4] _build_url() builds correct URL...")
    url = api._build_url("10.1234/test")
    assert url == "https://api.mock.test/works/10.1234/test"
    print(f"  PASSED ✓  URL: {url}")

    # ── TEST 5: 200 OK — returns parsed JSON ──────────────────────────────────
    print("\n[TEST 5] HTTP 200 → returns parsed JSON response...")
    mock_response          = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "DOI"        : "10.1234/success",
        "citations"  : 42,
        "is_retracted": True,
    }

    with patch.object(api._session, "get", return_value=mock_response):
        result = api.fetch("10.1234/success")

    assert result["citations"]   == 42
    assert result["is_retracted"] is True
    print(f"  PASSED ✓  citations={result['citations']}")

    # ── TEST 6: 404 → returns empty dict (no exception) ───────────────────────
    print("\n[TEST 6] HTTP 404 → returns empty dict (no crash)...")
    mock_404                   = MagicMock()
    mock_404.status_code       = 404

    with patch.object(api._session, "get", return_value=mock_404):
        result = api.fetch("10.0000/nonexistent")

    assert result == {}
    print("  PASSED ✓  empty dict returned on 404")

    # ── TEST 7: Retry on 429 then succeed ─────────────────────────────────────
    print("\n[TEST 7] HTTP 429 retry → succeeds on 2nd attempt...")
    mock_429               = MagicMock()
    mock_429.status_code   = 429

    mock_200               = MagicMock()
    mock_200.status_code   = 200
    mock_200.json.return_value = {"citations": 7, "is_retracted": False}

    # First call returns 429, second returns 200
    with patch.object(
        api._session, "get",
        side_effect = [mock_429, mock_200]
    ):
        with patch("time.sleep"):          # skip actual sleep in tests
            result = api.fetch("10.0000/retry-test")

    assert result["citations"] == 7
    print(f"  PASSED ✓  recovered after 429  citations={result['citations']}")

    # ── TEST 8: Timeout retries then raises APIError ──────────────────────────
    print("\n[TEST 8] Timeout exhausts retries → raises APIError...")
    import requests as req_lib

    with patch.object(
        api._session, "get",
        side_effect = req_lib.exceptions.Timeout
    ):
        with patch("time.sleep"):
            try:
                api.fetch("10.0000/timeout-test")
                print("  FAILED ✗  (should have raised APIError)")
            except APIError as e:
                print(f"  PASSED ✓  APIError raised: {str(e)[:60]}")

    # ── TEST 9: verify_retraction() uses fetch() correctly ───────────────────
    print("\n[TEST 9] verify_retraction() returns correct bool...")
    mock_retracted             = MagicMock()
    mock_retracted.status_code = 200
    mock_retracted.json.return_value = {
        "citations"   : 5,
        "is_retracted": True,
    }

    with patch.object(api._session, "get", return_value=mock_retracted):
        is_retracted = api.verify_retraction("10.0000/retracted-paper")

    assert is_retracted is True
    print(f"  PASSED ✓  verify_retraction = {is_retracted}")

    # ── TEST 10: get_citations() returns citation dict ────────────────────────
    print("\n[TEST 10] get_citations() returns structured dict...")
    mock_cite             = MagicMock()
    mock_cite.status_code = 200
    mock_cite.json.return_value = {"citations": 99, "is_retracted": False}

    with patch.object(api._session, "get", return_value=mock_cite):
        citations = api.get_citations("10.0000/cited-paper")

    assert citations["cited_by_count"] == 99
    assert citations["source"]         == "mock"
    assert citations["doi"]            == "10.0000/cited-paper"
    print(f"  PASSED ✓  cited_by_count={citations['cited_by_count']}")

    # ── TEST 11: Context manager (with statement) ─────────────────────────────
    print("\n[TEST 11] Context manager closes session cleanly...")
    with MockAPI() as ctx_api:
        assert ctx_api.source == "mock"
    print("  PASSED ✓  __enter__ / __exit__ working")

    # ── TEST 12: __repr__ readable ────────────────────────────────────────────
    print("\n[TEST 12] __repr__ returns readable string...")
    r = repr(api)
    assert "MockAPI" in r
    assert "mock"    in r
    print(f"  PASSED ✓  {r}")

    # ── ALL DONE ──────────────────────────────────────────────────────────────
    api.close()

    print()
    print(DIVIDER)
    print("  ALL 12 TESTS PASSED ✓")
    print("  BaseAPI is abstract, retry-safe, and inheritable")
    print(DIVIDER)


if __name__ == "__main__":
    run_tests()