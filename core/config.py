# core/config.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — Central Configuration Loader
# Loads .env variables + defines all app-wide constants
# ─────────────────────────────────────────────────────────────────────────────

import os
from pathlib import Path
from dotenv import load_dotenv

# ─────────────────────────────────────────────────────────────────────────────
# Paths
# ─────────────────────────────────────────────────────────────────────────────

BASE_DIR      = Path(__file__).resolve().parent.parent   # RetractVision/
ENV_FILE      = BASE_DIR / ".env"
DATA_DIR      = BASE_DIR / "data"
CACHE_DIR     = DATA_DIR / "cache"
PROCESSED_DIR = DATA_DIR / "processed"
UPLOADS_DIR   = DATA_DIR / "uploads"

# ── Ensure all data directories exist ────────────────────────────────────────
for _dir in [CACHE_DIR, PROCESSED_DIR, UPLOADS_DIR]:
    _dir.mkdir(parents=True, exist_ok=True)

# ─────────────────────────────────────────────────────────────────────────────
# Load .env file
# ─────────────────────────────────────────────────────────────────────────────

load_dotenv(ENV_FILE)

# ─────────────────────────────────────────────────────────────────────────────
# App Identity
# ─────────────────────────────────────────────────────────────────────────────

APP_NAME        = os.getenv("APP_NAME",    "RetractVision")
APP_VERSION     = os.getenv("APP_VERSION", "1.0.0-phase1")
APP_DEBUG       = os.getenv("APP_DEBUG",   "False").lower() == "true"
APP_CACHE_TTL   = int(os.getenv("APP_CACHE_TTL", "3600"))   # seconds (UI cache)

# ─────────────────────────────────────────────────────────────────────────────
# API Configuration
# ─────────────────────────────────────────────────────────────────────────────

# ── Base URLs ─────────────────────────────────────────────────────────────────
CROSSREF_BASE   = "https://api.crossref.org/works/"
OPENALEX_BASE   = "https://api.openalex.org/works/doi:"

# ── Polite pool emails (improves rate limits) ─────────────────────────────────
CROSSREF_EMAIL  = os.getenv("CROSSREF_EMAIL",  "your@email.com")
OPENALEX_EMAIL  = os.getenv("OPENALEX_EMAIL",  "your@email.com")

# ── Request settings ──────────────────────────────────────────────────────────
API_TIMEOUT     = int(os.getenv("API_TIMEOUT",     "15"))   # seconds
API_MAX_RETRIES = int(os.getenv("API_MAX_RETRIES", "3"))
API_RETRY_DELAY = float(os.getenv("API_RETRY_DELAY", "1.5"))  # seconds

# ── Rate limiting (requests per second) ──────────────────────────────────────
CROSSREF_RATE_LIMIT = float(os.getenv("CROSSREF_RATE_LIMIT", "0.5"))
OPENALEX_RATE_LIMIT = float(os.getenv("OPENALEX_RATE_LIMIT", "0.5"))

# ─────────────────────────────────────────────────────────────────────────────
# Streamlit Page Settings
# ─────────────────────────────────────────────────────────────────────────────

PAGE_TITLE      = APP_NAME
PAGE_ICON       = ":material/analytics:"
PAGE_LAYOUT     = "wide"                          # "wide" | "centered"
SIDEBAR_STATE   = "expanded"                      # "expanded" | "collapsed"

# ─────────────────────────────────────────────────────────────────────────────
# Retraction Watch CSV — Expected Columns
# ─────────────────────────────────────────────────────────────────────────────

RW_REQUIRED_COLUMNS = [
    "Title",
    "Subject",
    "Institution",
    "Journal",
    "Publisher",
    "Country",
    "Author",
    "URLS",
    "ArticleType",
    "RetractionDate",
    "RetractionDOI",
    "OriginalPaperDOI",
    "Reason",
    "Paywalled",
]

RW_CONFERENCE_KEYWORDS = [
    "conference",
    "proceedings",
    "symposium",
    "workshop",
    "congress",
    "lecture notes",
    "springer lecture",
]

# ─────────────────────────────────────────────────────────────────────────────
# Processing Settings
# ─────────────────────────────────────────────────────────────────────────────

BATCH_SIZE      = int(os.getenv("BATCH_SIZE", "50"))    # DOIs per API batch
MAX_PAPERS      = int(os.getenv("MAX_PAPERS", "5000"))  # safety cap

# ─────────────────────────────────────────────────────────────────────────────
# Debug Helper
# ─────────────────────────────────────────────────────────────────────────────

def print_config() -> None:
    """Print current configuration to console (masks sensitive values)."""
    print("─" * 55)
    print("  RetractVision — Active Configuration")
    print("─" * 55)
    print(f"  APP_NAME          : {APP_NAME}")
    print(f"  APP_VERSION       : {APP_VERSION}")
    print(f"  APP_DEBUG         : {APP_DEBUG}")
    print(f"  CROSSREF_BASE     : {CROSSREF_BASE}")
    print(f"  OPENALEX_BASE     : {OPENALEX_BASE}")
    print(f"  CROSSREF_EMAIL    : {CROSSREF_EMAIL}")
    print(f"  OPENALEX_EMAIL    : {OPENALEX_EMAIL}")
    print(f"  API_TIMEOUT       : {API_TIMEOUT}s")
    print(f"  API_MAX_RETRIES   : {API_MAX_RETRIES}")
    print(f"  BATCH_SIZE        : {BATCH_SIZE}")
    print(f"  BASE_DIR          : {BASE_DIR}")
    print(f"  CACHE_DIR         : {CACHE_DIR}")
    print(f"  PROCESSED_DIR     : {PROCESSED_DIR}")
    print("─" * 55)


if __name__ == "__main__":
    print_config()