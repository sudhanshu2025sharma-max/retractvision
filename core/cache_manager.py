# core/cache_manager.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — SQLite Cache Manager
# Handles persistent caching of Crossref & OpenAlex API responses
# TTL: 30 days per record
# ─────────────────────────────────────────────────────────────────────────────

import sqlite3
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

# ─────────────────────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────────────────────

# Path: data/cache/cache.db  (relative to project root)
BASE_DIR   = Path(__file__).resolve().parent.parent   # RetractVision/
DB_PATH    = BASE_DIR / "data" / "cache" / "cache.db"
TTL_DAYS   = 30   # cache expiry window

# ─────────────────────────────────────────────────────────────────────────────
# Internal Helper
# ─────────────────────────────────────────────────────────────────────────────

def _get_connection() -> sqlite3.Connection:
    """
    Open and return a SQLite connection with sensible defaults.
    Row factory enables column-name access (row['doi'] instead of row[0]).
    """
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)   # ensure data/cache/ exists
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row                       # dict-like rows
    conn.execute("PRAGMA journal_mode=WAL;")             # better concurrency
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


# ─────────────────────────────────────────────────────────────────────────────
# 1. init_db()
# ─────────────────────────────────────────────────────────────────────────────

def init_db() -> None:
    """
    Create the database and both tables if they do not already exist.
    Safe to call multiple times (idempotent).

    Tables
    ──────
    api_cache       – stores raw JSON responses from Crossref / OpenAlex
    processing_log  – records per-DOI processing status & errors
    """
    conn = _get_connection()
    try:
        cursor = conn.cursor()

        # ── Table 1: API response cache ──────────────────────────────────────
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS api_cache (
                doi          TEXT    NOT NULL,
                source       TEXT    NOT NULL,          -- 'crossref' | 'openalex'
                response     TEXT    NOT NULL,          -- JSON string
                fetched_at   DATETIME NOT NULL,
                expires_at   DATETIME NOT NULL,
                PRIMARY KEY (doi, source)               -- composite PK
            );
        """)

        # ── Table 2: Processing log ───────────────────────────────────────────
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS processing_log (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                doi           TEXT     NOT NULL,
                status        TEXT     NOT NULL,        -- 'success' | 'error' | 'skipped'
                error_message TEXT,                     -- NULL when status = 'success'
                processed_at  DATETIME NOT NULL
            );
        """)

        # ── Indexes for fast DOI look-ups ─────────────────────────────────────
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_cache_doi
            ON api_cache (doi);
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_cache_expires
            ON api_cache (expires_at);
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_log_doi
            ON processing_log (doi);
        """)

        conn.commit()
        print(f"[init_db] ✓ Database ready  →  {DB_PATH}")

    except sqlite3.Error as e:
        print(f"[init_db] ✗ Error: {e}")
        raise
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# 2. cache_get(doi, source)
# ─────────────────────────────────────────────────────────────────────────────

def cache_get(doi: str, source: str) -> dict | None:
    """
    Retrieve a cached API response.

    Parameters
    ──────────
    doi    : e.g. "10.1000/xyz123"
    source : "crossref" or "openalex"

    Returns
    ───────
    dict   – parsed JSON response if found AND not expired
    None   – if missing or expired (expired rows are deleted automatically)
    """
    conn = _get_connection()
    try:
        now = datetime.utcnow().isoformat()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT response, expires_at
            FROM   api_cache
            WHERE  doi    = ?
              AND  source = ?
        """, (doi.strip().lower(), source.strip().lower()))

        row = cursor.fetchone()

        if row is None:
            return None                          # cache miss

        if row["expires_at"] < now:
            # ── Expired: delete stale entry ──────────────────────────────────
            cursor.execute("""
                DELETE FROM api_cache
                WHERE doi = ? AND source = ?
            """, (doi.strip().lower(), source.strip().lower()))
            conn.commit()
            print(f"[cache_get] ⏰ Expired entry removed  doi={doi}  source={source}")
            return None                          # treat as cache miss

        print(f"[cache_get] ✓ Cache HIT  doi={doi}  source={source}")
        return json.loads(row["response"])       # return parsed dict

    except sqlite3.Error as e:
        print(f"[cache_get] ✗ Error: {e}")
        return None
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# 3. cache_set(doi, source, response)
# ─────────────────────────────────────────────────────────────────────────────

def cache_set(doi: str, source: str, response: dict) -> bool:
    """
    Insert or update a cached API response.

    Parameters
    ──────────
    doi      : DOI string
    source   : "crossref" or "openalex"
    response : Python dict (will be JSON-serialised)

    Returns
    ───────
    True on success, False on failure
    """
    conn = _get_connection()
    try:
        now        = datetime.utcnow()
        expires_at = now + timedelta(days=TTL_DAYS)

        conn.execute("""
            INSERT INTO api_cache (doi, source, response, fetched_at, expires_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(doi, source)
            DO UPDATE SET
                response   = excluded.response,
                fetched_at = excluded.fetched_at,
                expires_at = excluded.expires_at
        """, (
            doi.strip().lower(),
            source.strip().lower(),
            json.dumps(response),
            now.isoformat(),
            expires_at.isoformat()
        ))

        conn.commit()
        print(f"[cache_set] ✓ Cached  doi={doi}  source={source}  "
              f"expires={expires_at.date()}")
        return True

    except sqlite3.Error as e:
        print(f"[cache_set] ✗ Error: {e}")
        return False
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# 4. log_processing(doi, status, error_message)
# ─────────────────────────────────────────────────────────────────────────────

def log_processing(doi: str, status: str, error_message: str = None) -> None:
    """
    Write a record to processing_log.

    Parameters
    ──────────
    doi           : DOI string
    status        : "success" | "error" | "skipped"
    error_message : optional error detail string
    """
    conn = _get_connection()
    try:
        conn.execute("""
            INSERT INTO processing_log (doi, status, error_message, processed_at)
            VALUES (?, ?, ?, ?)
        """, (
            doi.strip().lower(),
            status,
            error_message,
            datetime.utcnow().isoformat()
        ))
        conn.commit()
        print(f"[log_processing] ✓ Logged  doi={doi}  status={status}")

    except sqlite3.Error as e:
        print(f"[log_processing] ✗ Error: {e}")
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# 5. cache_clear()
# ─────────────────────────────────────────────────────────────────────────────

def cache_clear(expired_only: bool = False) -> int:
    """
    Delete cached entries.

    Parameters
    ──────────
    expired_only : if True  → only remove expired rows
                   if False → wipe entire api_cache table

    Returns
    ───────
    int – number of rows deleted
    """
    conn = _get_connection()
    try:
        cursor = conn.cursor()

        if expired_only:
            now = datetime.utcnow().isoformat()
            cursor.execute("""
                DELETE FROM api_cache
                WHERE expires_at < ?
            """, (now,))
            label = "expired"
        else:
            cursor.execute("DELETE FROM api_cache")
            label = "ALL"

        deleted = cursor.rowcount
        conn.commit()
        print(f"[cache_clear] ✓ Removed {deleted} {label} cache entries")
        return deleted

    except sqlite3.Error as e:
        print(f"[cache_clear] ✗ Error: {e}")
        return 0
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────────────────────
# 6. cache_stats()
# ─────────────────────────────────────────────────────────────────────────────

def cache_stats() -> dict:
    """
    Return summary statistics about the cache and processing log.

    Returns
    ───────
    dict with keys:
        total_cached       – total rows in api_cache
        crossref_count     – rows from Crossref
        openalex_count     – rows from OpenAlex
        expired_count      – rows past their TTL
        valid_count        – rows still valid
        total_logged       – rows in processing_log
        success_count      – successful processing events
        error_count        – error processing events
        skipped_count      – skipped processing events
        db_size_kb         – database file size in KB
        db_path            – absolute path to cache.db
    """
    conn = _get_connection()
    try:
        now    = datetime.utcnow().isoformat()
        cursor = conn.cursor()

        # ── api_cache counts ─────────────────────────────────────────────────
        cursor.execute("SELECT COUNT(*) FROM api_cache")
        total_cached = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM api_cache WHERE source='crossref'")
        crossref_count = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM api_cache WHERE source='openalex'")
        openalex_count = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM api_cache WHERE expires_at < ?", (now,))
        expired_count = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM api_cache WHERE expires_at >= ?", (now,))
        valid_count = cursor.fetchone()[0]

        # ── processing_log counts ────────────────────────────────────────────
        cursor.execute("SELECT COUNT(*) FROM processing_log")
        total_logged = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM processing_log WHERE status='success'")
        success_count = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM processing_log WHERE status='error'")
        error_count = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM processing_log WHERE status='skipped'")
        skipped_count = cursor.fetchone()[0]

        # ── File size ────────────────────────────────────────────────────────
        db_size_kb = round(DB_PATH.stat().st_size / 1024, 2) if DB_PATH.exists() else 0

        stats = {
            "total_cached"   : total_cached,
            "crossref_count" : crossref_count,
            "openalex_count" : openalex_count,
            "expired_count"  : expired_count,
            "valid_count"    : valid_count,
            "total_logged"   : total_logged,
            "success_count"  : success_count,
            "error_count"    : error_count,
            "skipped_count"  : skipped_count,
            "db_size_kb"     : db_size_kb,
            "db_path"        : str(DB_PATH)
        }

        return stats

    except sqlite3.Error as e:
        print(f"[cache_stats] ✗ Error: {e}")
        return {}
    finally:
        conn.close()