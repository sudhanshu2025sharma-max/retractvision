"""
vscript26.py — Step 26 Verification
Tests: apply_override, apply_skip, apply_flag,
       save_decisions, load_decisions, get_review_stats,
       apply_all_saved_decisions
No live API calls. No Streamlit.
"""

import sys
import json
import pandas as pd
from pathlib import Path
sys.path.insert(0, ".")

from processing.review_engine import (
    apply_override,
    apply_skip,
    apply_flag,
    save_decisions,
    load_decisions,
    get_review_stats,
    apply_all_saved_decisions,
    save_results,
    DECISIONS_PATH,
    VALID_DECISIONS,
)

PASS = []
FAIL = []

def check(label: str, condition: bool, detail: str = ""):
    if condition:
        PASS.append(label)
        print(f"  ✅ {label}")
    else:
        FAIL.append(label)
        print(f"  ❌ {label}" + (f" — {detail}" if detail else ""))


# ---------------------------------------------------------------------------
# Synthetic df_summaries
# ---------------------------------------------------------------------------

def make_df():
    return pd.DataFrame({
        "record_id":             ["R001","R002","R003","R004","R005"],
        "classification":        ["Neutral","Neutral","Bad","Good","Neutral"],
        "human_review_status":   ["Pending","Pending","Pending","Pending","Pending"],
        "confidence":            ["LOW","MEDIUM","HIGH","HIGH","LOW"],
        "concern_flag":          [True, False, False, False, False],
        "total_citations":       [50, 20, 100, 10, 3],
        "retraction_reason_raw": ["unknown","concerns","fraud","honest error","unknown"],
        "classification_note":   ["note1","note2","note3","note4","note5"],
        "final_source":          ["keyword_match"] * 5,
    })


# ===========================================================================
# GROUP 1: apply_override
# ===========================================================================
print("\n── GROUP 1: apply_override ──")

df = make_df()
df = apply_override(df, "R001", "Bad", "Clear misconduct pattern")

r = df[df["record_id"] == "R001"].iloc[0]
check("1.1 classification updated to Bad",
      r["classification"] == "Bad", r["classification"])
check("1.2 human_review_status = Reviewed",
      r["human_review_status"] == "Reviewed")
check("1.3 final_source = human_review",
      r["final_source"] == "human_review")
check("1.4 note appended to classification_note",
      "Human review" in str(r["classification_note"]), str(r["classification_note"]))
check("1.5 reviewer note in classification_note",
      "Clear misconduct" in str(r["classification_note"]))
check("1.6 other rows unchanged",
      df[df["record_id"] == "R002"].iloc[0]["classification"] == "Neutral")

# Good decision
df = apply_override(df, "R002", "Good", "")
r2 = df[df["record_id"] == "R002"].iloc[0]
check("1.7 Good decision applied",
      r2["classification"] == "Good")

# Neutral confirmed
df = apply_override(df, "R005", "Neutral", "confirmed ambiguous")
r5 = df[df["record_id"] == "R005"].iloc[0]
check("1.8 Neutral confirmed",
      r5["classification"] == "Neutral"
      and r5["human_review_status"] == "Reviewed")

# Invalid decision raises ValueError
try:
    apply_override(df, "R001", "INVALID", "")
    check("1.9 invalid decision raises ValueError", False)
except ValueError:
    check("1.9 invalid decision raises ValueError", True)

# Unknown record_id → no crash, df unchanged
df_before = df.copy()
df_after  = apply_override(df, "RZZZ", "Bad", "")
check("1.10 unknown record_id → no crash",
      len(df_after) == len(df_before))


# ===========================================================================
# GROUP 2: apply_skip + apply_flag
# ===========================================================================
print("\n── GROUP 2: apply_skip + apply_flag ──")

df = make_df()
df = apply_skip(df, "R001")
r = df[df["record_id"] == "R001"].iloc[0]
check("2.1 skip → human_review_status=Skipped",
      r["human_review_status"] == "Skipped")
check("2.2 skip → classification unchanged",
      r["classification"] == "Neutral")

df = apply_flag(df, "R002", "Needs expert opinion")
r2 = df[df["record_id"] == "R002"].iloc[0]
check("2.3 flag → human_review_status=Flagged",
      r2["human_review_status"] == "Flagged")
check("2.4 flag note appended",
      "Needs expert" in str(r2["classification_note"]))

# Edge: skip/flag on missing column df
df_bare = pd.DataFrame({"record_id": ["R001"], "classification": ["Neutral"]})
df_bare = apply_skip(df_bare, "R001")
check("2.5 skip adds human_review_status column if missing",
      "human_review_status" in df_bare.columns)


# ===========================================================================
# GROUP 3: save_decisions + load_decisions
# ===========================================================================
print("\n── GROUP 3: save / load decisions ──")

test_decisions = {
    "R001": {"decision": "Bad",  "note": "fraud",   "timestamp": "2024-01-01 10:00"},
    "R002": {"decision": "Good", "note": "error",   "timestamp": "2024-01-01 10:05"},
    "R003": {"decision": "Skipped", "note": "",     "timestamp": "2024-01-01 10:06"},
}

path = save_decisions(test_decisions)
check("3.1 save returns Path",
      path is not None and str(path).endswith(".json"), str(path))
check("3.2 file exists",
      DECISIONS_PATH.exists())

loaded = load_decisions()
check("3.3 load returns dict",
      isinstance(loaded, dict))
check("3.4 all records preserved",
      set(loaded.keys()) == {"R001","R002","R003"}, str(loaded.keys()))
check("3.5 decision values correct",
      loaded["R001"]["decision"] == "Bad"
      and loaded["R002"]["decision"] == "Good")

# Load when file missing
DECISIONS_PATH.rename(DECISIONS_PATH.with_suffix(".bak"))
loaded_missing = load_decisions()
check("3.6 load missing file → empty dict",
      loaded_missing == {})
DECISIONS_PATH.with_suffix(".bak").rename(DECISIONS_PATH)


# ===========================================================================
# GROUP 4: apply_all_saved_decisions
# ===========================================================================
print("\n── GROUP 4: apply_all_saved_decisions ──")

# Save known decisions first
save_decisions({
    "R001": {"decision": "Bad",  "note": "test", "timestamp": "2024-01-01"},
    "R002": {"decision": "Good", "note": "",     "timestamp": "2024-01-01"},
})

df = make_df()
df = apply_all_saved_decisions(df)

check("4.1 R001 → Bad from saved decisions",
      df[df["record_id"]=="R001"].iloc[0]["classification"] == "Bad")
check("4.2 R002 → Good from saved decisions",
      df[df["record_id"]=="R002"].iloc[0]["classification"] == "Good")
check("4.3 R003 unchanged (no saved decision)",
      df[df["record_id"]=="R003"].iloc[0]["classification"] == "Bad")

# Empty decisions file
save_decisions({})
df2 = make_df()
df2 = apply_all_saved_decisions(df2)
check("4.4 empty decisions → df unchanged",
      df2[df2["record_id"]=="R001"].iloc[0]["classification"] == "Neutral")


# ===========================================================================
# GROUP 5: get_review_stats
# ===========================================================================
print("\n── GROUP 5: get_review_stats ──")

df = make_df()
s = get_review_stats(df)
check("5.1 total_papers = 5",
      s["total_papers"] == 5, str(s))
check("5.2 all keys present",
      all(k in s for k in [
          "total_papers","total_neutral","reviewed",
          "skipped","flagged","pending","pct_complete"
      ]))
check("5.3 pct_complete is float",
      isinstance(s["pct_complete"], float))

# After some reviews
df = apply_override(df, "R001", "Bad", "")
df = apply_skip(df, "R002")
s2 = get_review_stats(df)
check("5.4 reviewed count increments",
      s2["reviewed"] >= 1, str(s2))

# Empty df
s_empty = get_review_stats(pd.DataFrame())
check("5.5 empty df → all zeros",
      s_empty["total_papers"] == 0)

# None
s_none = get_review_stats(None)
check("5.6 None → all zeros",
      s_none["total_papers"] == 0)


# ===========================================================================
# GROUP 6: save_results
# ===========================================================================
print("\n── GROUP 6: save_results ──")

df = make_df()
path = save_results(df)
check("6.1 save_results returns Path",
      path is not None)
check("6.2 results.csv exists",
      Path("data/processed/results.csv").exists())

df_loaded = pd.read_csv("data/processed/results.csv")
check("6.3 row count preserved",
      len(df_loaded) == len(df), str(len(df_loaded)))


# ===========================================================================
# SUMMARY
# ===========================================================================
print(f"\n{'='*50}")
print(f"PASSED : {len(PASS)}")
print(f"FAILED : {len(FAIL)}")
if FAIL:
    print("\nFailed checks:")
    for f in FAIL:
        print(f"  ❌ {f}")
    print("\n❌ STEP 26 VERIFICATION FAILED")
    sys.exit(1)
else:
    print("\n✅ ALL CHECKS PASSED — Step 26 complete")