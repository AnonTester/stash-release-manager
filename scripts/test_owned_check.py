"""Tests (v0.274.1): a scene tagged only at another provider counts as owned by date + file fingerprint; the path lookup ignores Stash's
case-insensitive matches; a waiting verification keeps its start time.  No network.
Run:  venv/bin/python scripts/test_owned_check.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import history, handoff, owned_check, release_repo  # noqa: E402
from db import Database  # noqa: E402
import stash_client  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)

c = stash_client.StashClient.__new__(stash_client.StashClient)
c._graphql = lambda q, v=None: {"findScenes": {"scenes": [{"id": "1", "files": [{"path": "/d/A for B.mp4"}]}, {"id": "2", "files": [{"path": "/d/A For B.mp4"}]}]}}
check("of two paths that differ only in case, the exact one is taken", c.find_scene_by_path("/d/A For B.mp4")["id"] == "2")
check("no exact path: not scanned yet", c.find_scene_by_path("/d/a for b.mp4") is None)

def library(**over):
    scene = {"id": "7", "title": "Sample Title", "stash_ids": [{"endpoint": "T", "stash_id": "t1"}], "studio": {"name": "Example Studio"},
             "files": [{"duration": 2000.0, "fingerprints": [{"type": "oshash", "value": "aa"}, {"type": "phash", "value": "bb"}]}]}
    scene.update(over); return scene

class Stash:
    stashdb_endpoint, theporndb_endpoint = "S", "T"
    def __init__(self, scene): self.scene, self.added = scene, []
    def scenes_by_dates(self, dates): return {d: [self.scene] for d in dates}
    def add_scene_stash_id(self, *a): self.added.append(a)

class Provider:
    def __init__(self, fps): self.fps, self.asked = fps, 0
    def get_scene_fingerprints(self, sid): self.asked += 1; return self.fps

release = {"provider": "stashdb", "scene_stashdb_id": "s1", "title": "sample title", "scene_date": "2023-06-21", "studio_name": "ExampleStudio"}
def run(scene, fps):
    owned_check._cache.clear(); p = Provider(fps)
    return owned_check.check(Stash(scene), lambda prov: p, [release]).get("s1"), p

hit = {"algorithm": "OSHASH", "hash": "aa", "duration": 2001}
check("same fingerprint and length: owned", run(library(), [hit])[0]["match"] == "owned")
check("other title, same studio and fingerprint: owned", run(library(title="Different"), [hit])[0]["match"] == "owned")
check("fingerprint of another length is no proof", run(library(title="Different"), [dict(hit, duration=900)])[0] is None)
check("no fingerprint, same title and studio: maybe", run(library(), [])[0]["match"] == "maybe")
check("no fingerprint, other title: nothing", run(library(title="Different"), [])[0] is None)
got, p = run(library(stash_ids=[{"endpoint": "S", "stash_id": "other"}]), [hit])
check("a scene identified as another one of this provider is left alone, nothing asked", got is None and p.asked == 0)
got, p = run(library(title="x", studio={"name": "Elsewhere"}), [hit])
check("other studio and title: the provider is not asked", got is None and p.asked == 0)

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3")); history.init(db)
with db.connect() as conn:
    conn.execute("""INSERT INTO release (provider, scene_stashdb_id, entity_type, entity_stashdb_id, title, scene_date, scene_created, studio_name, status)
                    VALUES ('stashdb','s1','studio','x','Sample Title','2023-06-21','2023-06-21','Example Studio','sent_to_whisparr')""")
def row(): return release_repo.list_rows_for_scene(db, "stashdb", "s1")[0]
release_repo.set_pending_import_path_for_scene(db, "stashdb", "s1", "/d/x.mp4")
since = row()["pending_import_at"]
release_repo.set_pending_import_path_for_scene(db, "stashdb", "s1", "/d/x.mp4")
check("the waiting time starts once", since and row()["pending_import_at"] == since)
release_repo.set_pending_import_path_for_scene(db, "stashdb", "s1", None)
check("and ends with the path", row()["pending_import_at"] is None)
owned_check._cache.clear()
stash = Stash(library())
handoff.check_library(db, None, [release], lambda: stash, lambda prov: Provider([hit]))
check("a proven one gets the id and is marked imported", stash.added == [("7", "S", "s1")] and row()["status"] == "imported")
# the real client (v0.277.4): the stand-in above hid that scenes_by_dates() called _graphql() without its variables, so the check never ran
from stash_client import StashClient
real = StashClient("http://stash.invalid", "")
real.session.post = lambda *a, **k: type("R", (), {"status_code": 200, "raise_for_status": lambda s: None, "json": lambda s: {"data": {"d0": {"scenes": []}}}})()
check("the real client can ask for the scenes of a date", real.scenes_by_dates(["2023-06-21"]) == {"2023-06-21": []})
sys.exit(1 if fails else 0)
