# core/test_cache.py
# ─────────────────────────────────────────────────────────────────────────────
# Run this file to verify the cache manager works end-to-end
# Usage: python core/test_cache.py
# ─────────────────────────────────────────────────────────────────────────────

import sys
import os

# ── Make sure project root is on the path ────────────────────────────────────
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.cache_manager import (
    init_db, cache_get, cache_set,
    cache_clear, cache_stats, log_processing
)

DIVIDER = "─" * 55

def run_tests():
    print(DIVIDER)
    print("  RetractVision — Cache Manager Test Suite")
    print(DIVIDER)

    # ── TEST 1: Initialise database ───────────────────────────────────────────
    print("\n[TEST 1] Initialising database...")
    init_db()
    print("  PASSED ✓")

    # ── TEST 2: Cache MISS (nothing stored yet) ───────────────────────────────
    print("\n[TEST 2] Cache miss on empty db...")
    result = cache_get("10.0000/test-doi-001", "crossref")
    assert result is None, "Expected None on cache miss"
    print("  PASSED ✓  (returned None as expected)")

    # ── TEST 3: cache_set — store a mock Crossref response ────────────────────
    print("\n[TEST 3] Storing mock Crossref response...")
    mock_crossref = {
        "DOI"   : "10.0000/test-doi-001",
        "title" : ["Retraction Test Paper One"],
        "type"  : "proceedings-article",
        "is-referenced-by-count": 42
    }
    success = cache_set("10.0000/test-doi-001", "crossref", mock_crossref)
    assert success is True, "cache_set should return True"
    print("  PASSED ✓  (Crossref entry stored)")

    # ── TEST 4: cache_set — store a mock OpenAlex response ───────────────────
    print("\n[TEST 4] Storing mock OpenAlex response...")
    mock_openalex = {
        "doi"               : "https://doi.org/10.0000/test-doi-001",
        "title"             : "Retraction Test Paper One",
        "cited_by_count"    : 87,
        "publication_year"  : 2019
    }
    success = cache_set("10.0000/test-doi-001", "openalex", mock_openalex)
    assert success is True, "cache_set should return True"
    print("  PASSED ✓  (OpenAlex entry stored)")

    # ── TEST 5: cache_get — retrieve Crossref entry ───────────────────────────
    print("\n[TEST 5] Retrieving Crossref cache entry...")
    retrieved = cache_get("10.0000/test-doi-001", "crossref")
    assert retrieved is not None,              "Expected dict, got None"
    assert retrieved["DOI"] == "10.0000/test-doi-001"
    assert retrieved["is-referenced-by-count"] == 42
    print(f"  PASSED ✓  title={retrieved['title']}")

    # ── TEST 6: cache_get — retrieve OpenAlex entry ───────────────────────────
    print("\n[TEST 6] Retrieving OpenAlex cache entry...")
    retrieved = cache_get("10.0000/test-doi-001", "openalex")
    assert retrieved is not None,          "Expected dict, got None"
    assert retrieved["cited_by_count"] == 87
    print(f"  PASSED ✓  cited_by_count={retrieved['cited_by_count']}")

    # ── TEST 7: log_processing ────────────────────────────────────────────────
    print("\n[TEST 7] Writing to processing_log...")
    log_processing("10.0000/test-doi-001", "success")
    log_processing("10.0000/test-doi-002", "error",  "DOI not found in Crossref")
    log_processing("10.0000/test-doi-003", "skipped","Already processed")
    print("  PASSED ✓  (3 log entries written)")

    # ── TEST 8: cache_stats ───────────────────────────────────────────────────
    print("\n[TEST 8] Checking cache statistics...")
    stats = cache_stats()
    assert stats["total_cached"]   == 2, f"Expected 2, got {stats['total_cached']}"
    assert stats["crossref_count"] == 1
    assert stats["openalex_count"] == 1
    assert stats["total_logged"]   == 3
    assert stats["success_count"]  == 1
    assert stats["error_count"]    == 1
    assert stats["skipped_count"]  == 1

    print("  PASSED ✓")
    print()
    print("  ── Cache Statistics ──────────────────────────")
    for key, val in stats.items():
        print(f"     {key:<20} : {val}")

    # ── TEST 9: cache_clear (expired only — none should be deleted) ───────────
    print("\n[TEST 9] Clearing expired entries only...")
    deleted = cache_clear(expired_only=True)
    assert deleted == 0, f"Expected 0 expired rows, deleted {deleted}"
    print(f"  PASSED ✓  ({deleted} expired rows removed)")

    # ── TEST 10: Upsert — overwrite existing entry ────────────────────────────
    print("\n[TEST 10] Testing upsert (overwrite existing entry)...")
    updated_response = {
        "DOI"   : "10.0000/test-doi-001",
        "title" : ["Updated Title After Re-fetch"],
        "is-referenced-by-count": 99
    }
    cache_set("10.0000/test-doi-001", "crossref", updated_response)
    check = cache_get("10.0000/test-doi-001", "crossref")
    assert check["is-referenced-by-count"] == 99
    print(f"  PASSED ✓  citation count updated to {check['is-referenced-by-count']}")

    # ── ALL TESTS COMPLETE ────────────────────────────────────────────────────
    print()
    print(DIVIDER)
    print("  ALL 10 TESTS PASSED ✓")
    print(f"  Database location: data/cache/cache.db")
    print(DIVIDER)


if __name__ == "__main__":
    run_tests()