"""Tests (v0.309.0): Fingerprint check -- the details of a finding and "That's it" on one of its candidates. Fake Stash and provider, no network.
Run: venv/bin/python scripts/test_library_check_choose.py"""
import atexit
import shutil
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
TMP = tempfile.mkdtemp()
atexit.register(shutil.rmtree, TMP, True)
os.environ["DATA_DIR"] = TMP
import library_check
import library_check_repo
from db import Database
from fastapi import HTTPException
from routers import maintenance

FAILS = []
def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

END = "https://stashdb.org/graphql"
IDS = [{"endpoint": END, "stash_id": "aaa"}]
db = Database(os.path.join(TMP, "t.sqlite3"))
class Stash:
    stashdb_endpoint = END
    def _graphql(self, q, v): return {"findScene": {"date": "2020-01-02", "studio": {"name": "Studio"}, "files": [{"duration": 1500}], "stash_ids": IDS}}
    def scene_for_fingerprint_check(self, i): return {"stash_ids": IDS}
    def find_scene_by_stashdb_id(self, pid, endpoint=None): return {"id": "99", "title": "x"} if pid == "bbb" else None
class Provider:
    def get_scene_detail(self, pid):
        return {"title": pid.upper(), "duration": 600, "images": [{"url": "http://img/" + pid}],
                "performers": [{"performer": {"name": "Jane Roe"}}, {"performer": {"name": "John Doe", "gender": "MALE"}}, {"performer": None}] if pid == "ccc" else []}
applied = []
def fake_apply(stash, scene_id, target, **kw):
    applied.append(target)
    if target == "bbb": raise RuntimeError("already claimed")
    return {"title": target.upper()}
library_check.apply_fix = fake_apply
maintenance._db = db
maintenance._movie_folder_roots = lambda: []
maintenance._get_stash_client = lambda: Stash()
maintenance._resolve_provider = lambda key: (Provider(), {"endpoint": END, "name": "StashDB"})

run = library_check_repo.create_run(db, [])
def finding(scene):
    library_check_repo.insert_finding(db, run, scene, "Title", "ambiguous", expected_stashdb_id="aaa", candidates=[{"id": "aaa"}, {"id": "bbb"}, {"id": "ccc"}])
    return library_check_repo.list_findings(db)[0]["id"]
status = lambda i: library_check_repo.get_finding(db, i)["status"]

f = finding("1")
class Many(Stash):
    def _graphql(self, q, v): return {"s1": {"date": "2020-01-02", "details": "text", "studio": {"name": "Studio"}, "tags": [{"name": "A"}, {"name": "B"}], "groups": [{"group": {"name": "Set"}}], "files": [{"path": "/m/x.mp4", "duration": 5400}]}}
maintenance._get_stash_client = lambda: Many()
row = maintenance.findings()["findings"][0]
check("the list carries what the filters work on", row["scene_studio"] == "Studio" and row["scene_date"] == "2020-01-02" and row["scene_tags"] == "A, B")
check("a scene with a group is a movie scene", row["movie"] and row["groups"] == ["Set"] and row["seconds"] == 5400)
maintenance._get_stash_client = lambda: Stash()
d = maintenance.finding_details(f)
check("scene and candidates are described", d["minutes"] == 25 and d["candidates"][0]["current"] and d["candidates"][1]["held_by"] == "99" and d["candidates"][2]["image_url"] == "http://img/ccc")
check("every candidate carries its cast (the card showed '-' before v0.325.6); none known: an empty list", d["candidates"][2]["performers"] == ["Jane Roe", "John Doe"] and d["candidates"][0]["performers"] == [])
check("the id it has: closed, nothing written", maintenance.choose_candidate(f, {"candidate_id": "aaa"}) == {"ok": True, "changed": False} and status(f) == "applied" and not applied)
f = finding("2")
for cand, why in (("zzz", "not a candidate"), ("bbb", "another scene has it")):
    try:
        maintenance.choose_candidate(f, {"candidate_id": cand})
        check(f"refused: {why}", False)
    except HTTPException:
        check(f"refused and still open: {why}", status(f) == "pending")
check("another candidate is taken over", maintenance.choose_candidate(f, {"candidate_id": "ccc"})["title"] == "CCC" and status(f) == "applied")

import library_movies
groups = [{"id": str(i), "name": n, "date": d, "scene_count": 1} for i, (n, d) in enumerate([("Big Film", None), ("Big Film 2", "2015-01-01"), ("Film Big", None), ("Big", None)])]
fit = library_movies.Movies.fitting_groups("Big Film 2 A Parody", "2015", groups)
check("the groups that fit the folder name, the longest first", [x["name"] for x in fit] == ["Big Film 2", "Big Film"])
class Tool:
    def videos_without_group(self): return [{"folder": "f", "videos": [{"scene_id": "2"}], "groups": fit}]
maintenance._movies_tool = lambda: Tool()
check("the movie folder of the scene", maintenance.finding_group(f)["folder"] == "f")
check("a scene that is grouped by now", "error" in maintenance.finding_group(finding("7")))

f = finding("9")
library_check_repo.close_for_scene(db, "9", "Whole film")
check("a finding settled elsewhere is closed", status(f) == "applied")

print("\nFAILED:" if FAILS else "\nall ok", FAILS if FAILS else "")
sys.exit(1 if FAILS else 0)
