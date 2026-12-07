"""Tests (v0.263.1): the pairing filter of the entity page's Releases tab -- the server filters, counts per pairing, and the cast of 'new'
releases is read on demand. No network, throw-away database. Run:  venv/bin/python scripts/test_pairing_filter.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

import release_repo as rr  # noqa: E402
from db import Database  # noqa: E402
from routers import backlog, releases  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

DB = Database(os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
G = [{"performer": {"gender": "FEMALE", "name": "Ann"}}]
BG = G + [{"performer": {"gender": "MALE", "name": "Ben"}}]
def scene(i, perfs): return {"id": i, "title": f"t{i}", "created": "2026-09-15", "date": "2026-09-15", **({"performers": perfs} if perfs is not None else {})}  # noqa: E704
with DB.connect() as c:
    for sid, perfs, status in (("s1", BG, "new"), ("s2", G, "new"), ("s3", G, "new"), ("s4", [], "new"), ("s5", None, "new"), ("s6", G, "dismissed")):
        rr.insert_release(DB, c, scene(sid, perfs), "stashdb", "performer", "p1", status=status)
    rr.insert_release(DB, c, scene("s1", BG), "stashdb", "studio", "st1")  # a second row of the same scene
    rr.insert_release(DB, c, scene("s7", G), "stashdb", "performer", "p2")  # another performer

E = [("performer", "p1"), ("studio", "st1")]
ids = lambda **kw: sorted({r["scene_stashdb_id"] for r in rr.query_releases(DB, statuses=("new",), entities=E, **kw)["rows"]})  # noqa: E731
check("no filter: everything new", ids() == ["s1", "s2", "s3", "s4", "s5"])
check("one pairing", ids(pairing="G") == ["s2", "s3"] and ids(pairing="B/G") == ["s1"])
check("no cast listed", ids(pairing=rr.PAIRING_NONE) == ["s4"])
check("cast not read", ids(pairing=rr.PAIRING_UNREAD) == ["s5"])
check("'dismiss all matching' (ids_only) obeys the filter", sorted(x["scene_stashdb_id"] for x in rr.query_releases(DB, statuses=("new",), entities=E, pairing="G", ids_only=True)["scenes"]) == ["s2", "s3"])
counts = rr.pairing_counts(DB, ["new"], E)
check("counts per scene, only these entities and statuses", counts == {"B/G": 1, "G": 2, rr.PAIRING_NONE: 1, rr.PAIRING_UNREAD: 1})
check("no entities -> no counts", rr.pairing_counts(DB, ["new"], []) == {})

releases._db = DB
releases._add_studio_local_ids = lambda result: result
r = releases.query({"statuses": ["new", "dismissed"], "entities": [list(e) for e in E], "pairing": "G", "with_pairings": True})
check("route filters", sorted(x["scene_stashdb_id"] for x in r["rows"]) == ["s2", "s3", "s6"])
check("route counts ignore the filter and the dismissed", r["pairings"] == counts)
check("route without with_pairings: no counts", "pairings" not in releases.query({"statuses": ["new"], "entities": [list(e) for e in E]}))

class Client:
    def get_scenes_cast_batch(self, ids_):
        return {"s5": BG}
backlog._db = DB
backlog._get_stashdb_client = lambda provider: Client()
check("cast of a new release is read on demand", backlog.pairings("stashdb", "performer", "p1") == {"filled": 1, "remaining": 0} and ids(pairing="B/G") == ["s1", "s5"])

print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
