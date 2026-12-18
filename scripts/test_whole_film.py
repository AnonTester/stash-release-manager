"""Tests (v0.271.0): Maintenance > Duration: movie scenes, "This is the whole film" -- the scene that carries the id of ONE scene of a film file is
reset (id, metadata, review tag), the Group is made (ThePornDB movie or a name), the scene leaves the duration check. Fakes, no network.
Run:  venv/bin/python scripts/test_whole_film.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

import duration_check  # noqa: E402
import history  # noqa: E402
import scene_compare  # noqa: E402
from db import Database  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

history.add = lambda *a, **k: None
db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
with db.connect() as conn:
    conn.execute("INSERT INTO duration_check (scene_id, file_path, provider, provider_scene_id, status) VALUES ('5', '/m/F.avi', 'stashdb', 'abc', 'checked')")

updates, groups = [], []
state = {"groups": []}
class Stash:
    def _graphql(self, query, variables=None):
        if "sceneUpdate" in query: updates.append(variables["i"]); return {}
        if "groups { group" in query: return {"findScene": {"groups": state["groups"]}}
        if "findScene" in query and "tags { id }" in query: return {"findScene": {"tags": [{"id": "9"}]}}
        return {}
    def find_tag_id(self, name): return "9"  # noqa: E704
linked = []
class Movies:
    def local_studio_index(self): return {}  # noqa: E704
    def create_from_tpdb(self, movie, ids, index): groups.append(("tpdb", movie["title"], ids)); return {"group_id": "77", "name": movie["title"]}  # noqa: E704
    def link_group_to_tpdb(self, movie, gid): linked.append(gid)  # noqa: E704
    def create_group(self, name, ids): groups.append(("name", name, ids)); return {"group_id": "78", "title": name}  # noqa: E704
class Client:
    def _get(self, path):
        class R:
            def json(self_): return {"data": {"title": "P.O.V. Punx 2"}}  # noqa: E306
        return R()

sc = object.__new__(scene_compare.SceneCompare)
sc.db, sc.data_dir = db, os.environ["DATA_DIR"]
sc.get_stash = lambda: Stash()
sc.get_provider = lambda p: Client()
sc.scene = lambda sid, with_provider=True: {"id": sid, "title": "Part", "files": [{"path": "/m/F (2009)/F.avi"}], "stash_ids": [{"stash_id": "abc"}]}
sc._folder_scenes = lambda sid: ("/m/F (2009)", [{"id": "5"}, {"id": "6"}])
sc._movies = lambda: Movies()

r = sc.whole_film("5", tpdb_id="t1")
check("a ThePornDB movie makes the Group and puts every ungrouped part in it", r["ok"] and groups[-1] == ("tpdb", "P.O.V. Punx 2", ["5", "6"]) and r["group_id"] == "77")
reset = [u for u in updates if u.get("stash_ids") == []]
check("only THIS scene is reset: id, metadata and ALL tags (the review tag too) go", len(reset) == 1 and reset[0]["id"] == "5" and reset[0]["title"] == "" and reset[0]["tag_ids"] == []
      and reset[0]["performer_ids"] == [] and reset[0]["studio_id"] is None)
check("the scene leaves the duration check", duration_check.get_row(db, "5") is None)

r = sc.whole_film("5", name="  My Film ")
check("without a movie: a Group from the name", r["ok"] and groups[-1] == ("name", "My Film", ["5", "6"]))
check("neither movie nor name: refused, nothing changed", "required" in sc.whole_film("5")["error"])
sc._folder_scenes = lambda sid: (None, [])
n = len(updates)
check("a scene that is in a Group already: refused, nothing changed", "nothing was changed" in sc.whole_film("5", tpdb_id="t1")["error"] and len(updates) == n)

# the scene sits in the film's Group already (only the id of a part is wrong)
n_groups = len(groups)
state["groups"] = [{"group": {"id": "708", "name": "DNA", "urls": ["https://wicked.com/x"], "scene_count": 1}}]
sc._folder_scenes = lambda sid: (_ for _ in ()).throw(AssertionError("must not look for ungrouped parts"))
before = len(updates)
r = sc.whole_film("5", tpdb_id="t1")
check("a scene in the film's Group: no second Group, only the reset (and the missing movie link)",
      r["ok"] and r["reused"] and r["group_id"] == "708" and len(groups) == n_groups and linked == ["708"]
      and any(u.get("stash_ids") == [] for u in updates[before:]))
state["groups"] = [{"group": {"id": "1", "name": "A", "urls": [], "scene_count": 1}}, {"group": {"id": "2", "name": "B", "urls": [], "scene_count": 1}}]
n = len(updates)
check("in two groups: refused, nothing changed", "2 groups" in sc.whole_film("5", tpdb_id="t1")["error"] and len(updates) == n)
print("\nFAILED: " + ", ".join(FAILS) if FAILS else "\nall ok")
sys.exit(1 if FAILS else 0)
