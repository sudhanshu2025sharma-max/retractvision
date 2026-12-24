# processing/csv_loader.py
# ─────────────────────────────────────────────────────────────────────────────
# RetractVision — Retraction Watch CSV Loader & Validator
# Handles encoding detection, column validation, basic cleaning
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import io
import logging
import pandas as pd

from datetime  import datetime
from pathlib   import Path
from typing    import Optional

from core.config import (
    RW_REQUIRED_COLUMNS,
    RW_CONFERENCE_KEYWORDS,
    PROCESSED_DIR,
)
from core.data_ingestion import parse_rw_dates

logger = logging.getLogger("RetractVision.CSVLoader")

# ─────────────────────────────────────────────────────────────────────────────
# Encoding candidates — tried in order until one succeeds
# ─────────────────────────────────────────────────────────────────────────────

ENCODINGS_TO_TRY: list[str] = [
    "utf-8",
    "utf-8-sig",     # UTF-8 with BOM (common in Excel exports)
    "latin-1",       # ISO-8859-1  (very common in older CSVs)
    "cp1252",        # Windows Western European
    "iso-8859-15",
]


# ─────────────────────────────────────────────────────────────────────────────
# Result dataclass (plain dict — no extra dependencies)
# ─────────────────────────────────────────────────────────────────────────────

def _make_result(
    success      : bool,
    df           : Optional[pd.DataFrame] = None,
    encoding     : str  = "unknown",
    row_count    : int  = 0,
    col_count    : int  = 0,
    missing_cols : list = None,
    warnings     : list = None,
    error        : str  = None,
    filename     : str  = "unknown",
) -> dict:
    return {
        "success"      : success,
        "df"           : df,
        "encoding"     : encoding,
        "row_count"    : row_count,
        "col_count"    : col_count,
        "missing_cols" : missing_cols or [],
        "warnings"     : warnings     or [],
        "error"        : error,
        "filename"     : filename,
        "loaded_at"    : datetime.utcnow().isoformat(),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Core Function: load_csv()
# ─────────────────────────────────────────────────────────────────────────────

def load_csv(file_obj, filename: str = "upload.csv") -> dict:
    """
    Load a Retraction Watch CSV from a Streamlit UploadedFile object.

    Steps
    ─────
    1. Read raw bytes
    2. Try encodings in order until one parses
    3. Validate required columns
    4. Basic type cleaning
    5. Return result dict

    Parameters
    ──────────
    file_obj : Streamlit UploadedFile (or any file-like with .read())
    filename : original filename for display

    Returns
    ───────
    dict — see _make_result() for all keys
    """
    warnings_list: list[str] = []

    # ── Step 1: Read raw bytes ────────────────────────────────────────────────
    try:
        if isinstance(file_obj, (str, Path)):
            raw_bytes = Path(file_obj).read_bytes()
        else:
            raw_bytes = file_obj.read()
        if len(raw_bytes) == 0:
            return _make_result(
                success  = False,
                error    = "Uploaded file is empty (0 bytes).",
                filename = filename,
            )
    except Exception as e:
        return _make_result(
            success  = False,
            error    = f"Could not read file bytes: {e}",
            filename = filename,
        )

    # ── Step 2: Try encodings ─────────────────────────────────────────────────
    df             = None
    used_encoding  = None

    for enc in ENCODINGS_TO_TRY:
        try:
            df = pd.read_csv(
                io.BytesIO(raw_bytes),
                encoding        = enc,
                low_memory      = False,
                on_bad_lines    = "warn",    # skip malformed rows
            )
            used_encoding = enc
            logger.info(
                f"[CSVLoader] ✓ Parsed with encoding={enc}  "
                f"rows={len(df)}  cols={len(df.columns)}"
            )
            break
        except (UnicodeDecodeError, UnicodeError):
            logger.debug(f"[CSVLoader] Encoding {enc} failed, trying next...")
            continue
        except Exception as e:
            return _make_result(
                success  = False,
                error    = f"CSV parse error with encoding {enc}: {e}",
                filename = filename,
            )

    if df is None:
        return _make_result(
            success  = False,
            error    = (
                "Could not decode file with any supported encoding "
                f"({', '.join(ENCODINGS_TO_TRY)}). "
                "Please re-save your CSV as UTF-8."
            ),
            filename = filename,
        )

    # ── Step 3: Empty DataFrame guard ─────────────────────────────────────────
    if df.empty:
        return _make_result(
            success  = False,
            error    = "CSV parsed but contains no data rows.",
            filename = filename,
        )

    # ── Step 4: Strip whitespace from column names ────────────────────────────
    df.columns = [col.strip() for col in df.columns]

    # ── Step 5: Validate required columns ────────────────────────────────────
    missing_cols = [
        col for col in RW_REQUIRED_COLUMNS
        if col not in df.columns
    ]

    if missing_cols:
        warnings_list.append(
            f"Missing expected columns: {missing_cols}. "
            f"Some features may be unavailable."
        )
        logger.warning(f"[CSVLoader] Missing columns: {missing_cols}")

    # ── Step 6: Basic type cleaning ───────────────────────────────────────────
    df = _clean_dataframe(df, warnings_list)

    logger.info(
        f"[CSVLoader] ✓ Load complete  "
        f"file={filename}  rows={len(df)}  "
        f"encoding={used_encoding}"
    )

    return _make_result(
        success      = True,
        df           = df,
        encoding     = used_encoding,
        row_count    = len(df),
        col_count    = len(df.columns),
        missing_cols = missing_cols,
        warnings     = warnings_list,
        filename     = filename,
    )


# ─────────────────────────────────────────────────────────────────────────────
# _clean_dataframe() — Standardise types and fill nulls
# ─────────────────────────────────────────────────────────────────────────────

def _clean_dataframe(
    df            : pd.DataFrame,
    warnings_list : list,
) -> pd.DataFrame:
    """
    Apply light cleaning to the raw DataFrame:
    - Strip string columns
    - Parse RetractionDate to datetime
    - Normalise DOI columns to lowercase
    - Add is_conference flag
    """

    # ── Strip all string columns ──────────────────────────────────────────────
    str_cols = df.select_dtypes(include="object").columns
    for col in str_cols:
        df[col] = df[col].astype(str).str.strip()
        df[col] = df[col].replace("nan", pd.NA)

    # ── Parse RetractionDate ──────────────────────────────────────────────────
    if "RetractionDate" in df.columns:
        try:
            df["RetractionDate"] = parse_rw_dates(df["RetractionDate"])
            nat_count = df["RetractionDate"].isna().sum()
            if nat_count > 0:
                warnings_list.append(
                    f"{nat_count} rows have unparseable RetractionDate values."
                )
        except Exception as e:
            warnings_list.append(f"RetractionDate parsing issue: {e}")

    # ── Normalise DOI columns to lowercase ────────────────────────────────────
    for doi_col in ["OriginalPaperDOI", "RetractionDOI"]:
        if doi_col in df.columns:
            df[doi_col] = (
                df[doi_col]
                .astype(str)
                .str.strip()
                .str.lower()
                .replace("nan", pd.NA)
            )

    # ── Add is_conference boolean flag ────────────────────────────────────────
    df["is_conference"] = False

    for kw_col in ["Journal", "ArticleType", "Publisher"]:
        if kw_col in df.columns:
            mask = df[kw_col].astype(str).str.lower().str.contains(
                "|".join(RW_CONFERENCE_KEYWORDS),
                na    = False,
                regex = True,
            )
            df["is_conference"] = df["is_conference"] | mask

    # ── Add row_id for stable referencing ─────────────────────────────────────
    df.insert(0, "row_id", range(1, len(df) + 1))

    return df


# ─────────────────────────────────────────────────────────────────────────────
# get_column_summary() — For display in UI
# ─────────────────────────────────────────────────────────────────────────────

def get_column_summary(df: pd.DataFrame) -> pd.DataFrame:
    """
    Return a summary DataFrame showing:
    - Column name
    - Data type
    - Non-null count
    - Null count
    - Null percentage
    - Sample value
    """
    rows = []
    for col in df.columns:
        non_null  = df[col].notna().sum()
        null_cnt  = df[col].isna().sum()
        null_pct  = round(null_cnt / len(df) * 100, 1) if len(df) > 0 else 0
        sample    = df[col].dropna().iloc[0] if non_null > 0 else "—"

        rows.append({
            "Column"      : col,
            "Type"        : str(df[col].dtype),
            "Non-Null"    : non_null,
            "Null Count"  : null_cnt,
            "Null %"      : f"{null_pct}%",
            "Sample Value": str(sample)[:60],
        })

    return pd.DataFrame(rows)


# ─────────────────────────────────────────────────────────────────────────────
# save_processed_csv() — Persist cleaned file
# ─────────────────────────────────────────────────────────────────────────────

def save_processed_csv(df: pd.DataFrame, filename: str) -> Path:
    """
    Save the cleaned DataFrame to data/processed/.

    Returns
    ───────
    Path — full path of saved file
    """
    stem     = Path(filename).stem
    out_path = PROCESSED_DIR / f"{stem}_cleaned.csv"
    df.to_csv(out_path, index=False, encoding="utf-8-sig")
    logger.info(f"[CSVLoader] ✓ Saved cleaned CSV → {out_path}")
    return out_path