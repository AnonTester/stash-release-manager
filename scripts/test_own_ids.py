"""Tests (v0.322.1): ids the user chose by hand are not questioned by the Fingerprint check and "Several matches", unless asked for.
Run: venv/bin/python scripts/test_own_ids.py"""
import atexit
import json
import os
import shutil
import sys
import tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
TMP = tempfile.mkdtemp()
atexit.register(shutil.rmtree, TMP, True)
os.environ["DATA_DIR"] = TMP
import library_check_repo
import own_ids
import shared_fingerprint
from db import Database

FAILS = []


def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        FAILS.append(name)


db = Database(os.path.join(TMP, "t.sqlite3"))
run = library_check_repo.create_run(db, [])
library_check_repo.insert_finding(db, run, "1", "mine", "mismatch", expected_stashdb_id="aaa", candidates=[])
library_check_repo.insert_finding(db, run, "2", "not mine", "mismatch", expected_stashdb_id="bbb", candidates=[])
library_check_repo.insert_finding(db, run, "3", "mine, no match", "unverifiable")
shared_fingerprint.upsert(db, "1", "mine", "/data/scenes/a.mp4", 60, "stashdb", "aaa", "also_fits", "x", [])
shared_fingerprint.upsert(db, "2", "not mine", "/data/scenes/b.mp4", 60, "stashdb", "bbb", "also_fits", "x", [])


def listed():
    return sorted(f["scene_id"] for f in library_check_repo.list_findings(db))


check("everything listed while nothing is recorded", listed() == ["1", "2", "3"] and shared_fingerprint.open_count(db) == 2)
own_ids.record(db, "1", "aaa", "test")
own_ids.record(db, "3", "ccc", "test")
check("own ids leave the findings", listed() == ["2"])
check("own ids leave the shared list and its count", [r["scene_id"] for r in shared_fingerprint.rows(db)] == ["2"] and shared_fingerprint.counts(db)["open"] == 1)
own_ids.set_included(db, True)
check("asked for: listed again", listed() == ["1", "2", "3"] and shared_fingerprint.open_count(db) == 2)
own_ids.set_included(db, False)
own_ids.record(db, "2", "other", "test")
check("another id than the one on the scene hides nothing", listed() == ["2"])

# what was chosen before it was recorded: settled shared entries and History
with db.connect() as conn:
    conn.execute("DELETE FROM user_assigned_id")
    conn.execute("INSERT INTO history (level, kind, category, message, details, scene_id) VALUES ('info', 'history', 'compare', ?, ?, '7')",
                 ("Scene identified after a side-by-side comparison: stashdb abc", json.dumps({"provider_id": "h-id"})))
    conn.execute("INSERT INTO history (level, kind, category, message, details, scene_id) VALUES ('info', 'history', 'compare', ?, ?, '8')",
                 ("Scene identified by StashDB exact fingerprint: abc", json.dumps({"provider_id": "auto-id"})))
shared_fingerprint.set_status(db, "2", "kept")
db2 = Database(os.path.join(TMP, "t.sqlite3"))
with db2.connect() as conn:
    got = sorted((r["scene_id"], r["stash_id"]) for r in conn.execute("SELECT scene_id, stash_id FROM user_assigned_id"))
check("earlier choices are taken over, automatic ones are not", got == [("2", "bbb"), ("7", "h-id")])

# a run the sidecar did not finish is not shown as running for ever
stale = library_check_repo.create_run(db, [])
check("an interrupted run is closed at start", library_check_repo.fail_interrupted_runs(db) >= 1 and library_check_repo.get_run(db, stale)["status"] == "failed")

print("ALL OK" if not FAILS else f"FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
