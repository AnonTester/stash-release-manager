"""Manual search (v0.297.3): every result is marked with what makes it a bad pick -- the scene's running download, a decision made before, a release the
download client already holds, a release another scene holds -- plus the per-call timeout and the search-context answer. THROWAWAY database, stub source.
Run:  venv/bin/python scripts/test_manual_search_states.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

import requests  # noqa: E402
from fastapi import HTTPException  # noqa: E402

import indexer_search as ix  # noqa: E402
import release_repo  # noqa: E402
from db import Database  # noqa: E402
from routers import releases as rel  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

H = lambda c: c * 40  # noqa: E731
def res(title, h=None, protocol="torrent", **kw):  # noqa: E302
    return {"title": title, "protocol": protocol, "infoHash": h, "indexer": "X", "indexerId": 1, "age": 5, "size": 1000, "seeders": 3, **kw}

# ---- the pure marking
rs = [res("Running.Release.720p", H("a")), res("Declined.One.720p", H("b"), tried="declined in Needs review on 2026-12-20"),
      res("Failed.One.720p", H("c"), tried="download failed or blocklisted on 2026-12-21"), res("Dead.Torrent", H("d"), tried="this torrent was given up before (no progress)"),
      res("Held.By.Client", H("e")), res("Usenet.In.Queue", None, protocol="usenet"), res("Taken.Elsewhere.1080p", H("f")), res("Plain.Release", H("1"))]
ix.annotate_result_states(rs, active_hashes={H("a")}, active_titles=[], held_hashes={H("e"), H("a")},
                          held_names={ix._norm_release("Usenet.In.Queue"): "in the SABnzbd queue"}, taken_titles=["Taken.Elsewhere.1080p"])
st = {r["title"]: r.get("state") for r in rs}
check("running download: downloading (wins over 'the client has it')", st["Running.Release.720p"] == "downloading")
check("declined / failed / dead are told apart", (st["Declined.One.720p"], st["Failed.One.720p"], st["Dead.Torrent"]) == ("rejected", "failed", "dead"))
check("the tried text is the state text", rs[1]["state_text"].startswith("declined in Needs review"))
check("torrent held by qBittorrent / usenet release in the SABnzbd queue: in_client", st["Held.By.Client"] == "in_client" and st["Usenet.In.Queue"] == "in_client"
      and "queue" in rs[5]["state_text"])
check("a release another scene holds: other_scene", st["Taken.Elsewhere.1080p"] == "other_scene")
check("a plain result has no state", st["Plain.Release"] is None and "state" not in rs[7])
r2 = ix.annotate_result_states([res("Grabbed.By.Title", None, protocol="usenet")], active_titles=["Grabbed.By.Title"])
check("usenet download found by its grabbed title", r2[0]["state"] == "downloading")

# ---- the route
db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
rel._db = db
with db.connect() as conn:
    release_repo.insert_release(db, conn, {"id": "s1", "title": "My Scene", "date": "2026-01-02", "created": "2026-01-02", "performers": []},
                                "stashdb", "studio", "e1", status="sent_to_whisparr")
    conn.execute("UPDATE release SET studio_name = 'Some Studio', cast_names = '|Ann|Bea|', download_job_id = ?, grabbed_title = 'Running.Release.720p' WHERE scene_stashdb_id = 's1'", (H("a"),))

class Src:
    asked = None
    def search(self, query, timeout=None):
        Src.asked = (query, timeout)
        if timeout == 99:
            raise requests.Timeout("slow")
        return [res("Running.Release.720p", H("a")), res("Other.Release.720p", H("9"))]
    def indexer_priorities(self): return {}
rel._get_manual_search_sources = lambda: {"prowlarr": Src()}
ix.scene_duration = lambda p, s: None
ix.client_holdings = lambda _db: (set(), {})
out = rel.manual_search("stashdb", "s1", {"query": "q"})
by = {r["title"]: r for r in out["results"]}
check("route: the scene's running release is marked downloading", by["Running.Release.720p"].get("state") == "downloading" and "state" not in by["Other.Release.720p"])
check("route: no timeout given -> the source's own", Src.asked == ("q", None))
rel.manual_search("stashdb", "s1", {"query": "q", "timeout": 60})
check("route: timeout reaches the source", Src.asked == ("q", 60.0))
rel.manual_search("stashdb", "s1", {"query": "q", "timeout": 5000})
check("route: timeout clamped to 120 s", Src.asked[1] == 120.0)
class Slow(Src):
    def search(self, query, timeout=None): raise requests.Timeout("slow")
rel._get_manual_search_sources = lambda: {"prowlarr": Slow()}
try:
    rel.manual_search("stashdb", "s1", {"query": "q"}); check("a timeout answers 504", False)
except HTTPException as e:
    check("a timeout answers 504 with a short text", e.status_code == 504 and e.detail == "Timed out after 30 s")
try:
    rel.manual_search("stashdb", "s1", {"query": "q", "timeout": 60}); check("a retry timeout answers 504", False)
except HTTPException as e:
    check("the retry's text names its own seconds", e.detail == "Timed out after 60 s")

# ---- search context
ctx = rel.search_context("stashdb", "s1")
check("search-context: title, studio, date, performers", ctx["title"] == "My Scene" and ctx["studio"] == "Some Studio" and ctx["date"] == "2026-01-02" and ctx["performers"] == ["Ann", "Bea"])
nope = rel.search_context("stashdb", "nope")
check("search-context: unknown scene gives empty parts", nope["title"] is None and nope["performers"] == [] and nope["cast"] == [] and nope["upgrade"] is None)
check("search-context: a new scene has no upgrade part; performers come as links list", ctx["upgrade"] is None and [c["name"] for c in ctx["cast"]] == ["Ann", "Bea"])
rel._local_lookups = lambda: (({"sid-1": 7}, {"somestudio": 8}), ({}, {"ann": 3}))
with rel._db.connect() as conn:
    conn.execute("UPDATE release SET studio_id = 'sid-1' WHERE scene_stashdb_id = 's1'")
    conn.execute("INSERT INTO upgrade_candidate (scene_id, file_path, scene_title, provider, provider_scene_id, reason, cur_width, cur_height, cur_duration, provider_duration, status) "
                 "VALUES ('42', '/x/f.mp4', 'My Scene', 'stashdb', 's1', 'duration', 854, 480, 1692.0, 1900.0, 'wanted')")
ctx = rel.search_context("stashdb", "s1")
check("search-context: performers / studio are linked to this Stash where known", ctx["cast"] == [{"name": "Ann", "local_id": 3}, {"name": "Bea", "local_id": None}] and ctx["studio_local_id"] == 7)
check("search-context: an upgrade carries the file's height and both lengths + the local scene",
      ctx["upgrade"] == {"scene_id": "42", "width": 854, "height": 480, "duration": 1692.0, "provider_duration": 1900.0, "is_vr": False})
with rel._db.connect() as conn:
    conn.execute("UPDATE upgrade_candidate SET status = 'done'")
check("search-context: a finished upgrade is not shown", rel.search_context("stashdb", "s1")["upgrade"] is None)

print("\nALL OK" if not FAILS else "\nFAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
