"""Tests (v0.273.3): the search of an upgrade scene keeps the releases the upgrade rule refused in its log (it logged "no results" before).
No network, throw-away DB.  Run:  venv/bin/python scripts/test_upgrade_search_log.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import indexer_search as ix
import release_repo
import upgrades
from db import Database

FAILS = []
def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

DB = Database(os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
PATH = "/m/Katerina - A Date With Herself (2012-09-24).720p.mp4"
with DB.connect() as c:
    release_repo.insert_release(DB, c, {"id": "s1", "title": "A Date With Herself", "created": "2026-10-26T10:00:00Z", "date": "2012-09-24",
                                        "studio": {"id": "st", "name": "WowGirls"}}, "stashdb", "studio", "st1")
    c.execute("UPDATE release SET upgrade_of = ? WHERE scene_stashdb_id = 's1'", (PATH,))
    c.execute("""INSERT INTO upgrade_candidate (scene_id, file_path, scene_title, provider, provider_scene_id, reason, status, cur_width, cur_height, cur_size,
                                                cur_duration, provider_duration)
                 VALUES ('1', ?, 'A Date With Herself', 'stashdb', 's1', 'duration', 'wanted', 1280, 720, 109320520, 670.78, 1102)""", (PATH,))
GOOD = "WowGirls.2012.09.24.A.Date.With.Herself.1080p.AAC.H264"
HUGE = "WowGirls.2012.09.24.A.Date.With.Herself.1080p.AAC.H264.Pack"
OTHER = "Tara.Tainton.Pack_Tara.Tainton.Your.Sultry.Date.Reveals.Herself.to.Be.a.Witch"
def r(title, size, res, url):
    return {"title": title, "downloadUrl": url, "size": size, "age": 800, "indexer": "NZBFinder", "indexerId": 1, "protocol": "usenet",
            "quality": {"quality": {"resolution": res}}}
class Src:
    name, available = "fake", True
    def __init__(self, releases): self.releases = releases
    def search(self, query): return list(self.releases)
    def indexer_priorities(self): return {1: 25}
def run(releases, **kw):
    return ix.search_and_grab(DB, None, 1, "stashdb", "s1", "A Date With Herself", "2012-09-24", ["Monroe Sweet"], {"resolutions": [1080, 720]},
                              search_source=Src(releases), studio_name="WowGirls", dry_run=True,
                              candidate_filter=upgrades.filter_for_scene(DB, "stashdb", "s1"), **kw)

res = run([r(GOOD, 742e6, 1080, "u1"), r(OTHER, 300e6, 480, "u2")])
check("the 742 MB 1080p release is taken now", (res.get("would_grab") or {}).get("title") == GOOD)
check("the log lists both results, the other scene's one as a title mismatch",
      {c["title"]: c["verdict"] for c in res["candidates"]} == {GOOD: "grabbed", OTHER: "title_mismatch"})

res = run([r(HUGE, 3000e6, 1080, "u3"), r(OTHER, 300e6, 480, "u2")])
check("a release too big even for 1080p is not taken", res["result"] == "not_better" and "would_grab" not in res)
verdicts = {c["title"]: c["verdict"] for c in res["candidates"]}
check("... but it is in the log, with the reason", verdicts.get(HUGE) == "length_mismatch" and verdicts.get(OTHER) == "title_mismatch")

res = run([r(OTHER, 3000e6, 480, "u2")])
check("only results of other scenes, refused by the rule: still 'no_candidates', and they are logged",
      res["result"] == "no_candidates" and [c["verdict"] for c in res["candidates"]] == ["title_mismatch"])

res = run([])
check("no results at all: no_candidates, empty log", res["result"] == "no_candidates" and res["candidates"] == [])

res = run([r(OTHER, 300e6, 480, "u2")])
check("only another scene's result that passes the rule: title_mismatch_only as before", res["result"] == "title_mismatch_only")

# the stored log of a real (not dry) run counts every result
real = ix.search_and_grab(DB, None, 1, "stashdb", "s1", "A Date With Herself", "2012-09-24", ["Monroe Sweet"], {"resolutions": [1080, 720]},
                          search_source=Src([r(HUGE, 3000e6, 1080, "u3"), r(OTHER, 300e6, 480, "u2")]), studio_name="WowGirls",
                          candidate_filter=upgrades.filter_for_scene(DB, "stashdb", "s1"))
log = release_repo.get_search_details_for_scene(DB, "stashdb", "s1")
check("stored log: total counts all results, the refused one is listed", real["result"] == "not_better" and log["total"] == 2
      and any(c["verdict"] == "length_mismatch" for c in log["candidates"]))

import stuck_reasons
group, text, _ = stuck_reasons.classify("not_better", log, "2012-09-24", 30)
check("Stuck: group quality, the text names the size rule", group == "quality" and "size does not fit" in text and "Grab" in text)

print("\nALL OK" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
