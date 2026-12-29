"""Tests (v0.308.0): "Compare with…" -- adding a pair from a scene page returns its id and opens a finished one again. Fake Stash, no network.
Run: venv/bin/python scripts/test_compare_add.py"""
import atexit
import shutil
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
TMP = tempfile.mkdtemp()
atexit.register(shutil.rmtree, TMP, True)
os.environ["DATA_DIR"] = TMP
import scene_compare
from db import Database
from fastapi import HTTPException
from routers import compare

FAILS = []
def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

db = Database(os.path.join(TMP, "t.sqlite3"))
class Stash:
    def _graphql(self, q, v): return {"findScene": {"id": v["id"]} if v["id"] in ("1", "2") else None}
class Comp:
    def get_stash(self): return Stash()
compare._db = db
compare._compare = lambda: Comp()

r = compare.add_pairs({"a": "#1", "b": "2"})
check("a new pair: added, with its id", r["added"] == 1 and r["id"])
check("the same two in the other order: the same pair", compare.add_pairs({"a": "2", "b": "1"}) == {"added": 0, "id": r["id"]})
with db.connect() as conn:
    conn.execute("UPDATE compare_pair SET status = 'done', resolved_at = datetime('now') WHERE id = ?", (r["id"],))
compare.add_pairs({"a": "1", "b": "2"})
check("a finished pair is opened again", scene_compare.get_pair(db, r["id"])["status"] == "pending")
for bad, why in ((("1", "1"), "twice the same scene"), (("1", "99"), "a scene that does not exist"), (("1", "abc"), "not a number")):
    try:
        compare.add_pairs({"a": bad[0], "b": bad[1]})
        check(f"refused: {why}", False)
    except HTTPException:
        check(f"refused: {why}", True)
check("no pair was left behind", len(scene_compare.list_pairs(db)) == 1)

print("\nFAILED:" if FAILS else "\nall ok", FAILS if FAILS else "")
sys.exit(1 if FAILS else 0)
