"""\"Single scene\" on Videos without a group (v0.336.0): a movie-folder video that is one scene goes to its studio's folder, marked Organized; the
Organized hook alone still moves nothing out of a movie folder. Throwaway files and fakes.
Run:  venv/bin/python scripts/test_single_scene.py"""
import atexit
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import kept_lists  # noqa: E402
import library_import  # noqa: E402
import routers.maintenance as m  # noqa: E402
from db import Database  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)


mount = tempfile.mkdtemp()
atexit.register(shutil.rmtree, mount, True)
local = lambda p: mount + p[len("/data"):]  # noqa: E731
BOX = "https://stashdb.org/graphql"


def scene(i, folder, sid="sid-1", organized=False, **more):
    path = f"/data/Movies/{folder}/{folder} WEBDL-1080p.mp4"
    os.makedirs(os.path.dirname(local(path)), exist_ok=True)
    open(local(path), "wb").write(b"x")
    return {"id": str(i), "title": "Old", "date": "2020-01-02", "organized": organized, "studio": {"id": "5", "name": "studio", "stash_ids": [{"endpoint": BOX, "stash_id": "stu"}]}, "tags": [],
            "stash_ids": [{"endpoint": BOX, "stash_id": sid}] if sid else [], "groups": [],
            "files": [{"id": f"f{i}", "path": path, "width": 1920, "height": 1080, "duration": 1500, "mod_time": "2024-02-01T00:00:00Z", "fingerprints": [{"type": "phash", "value": "ff"}, {"type": "oshash", "value": sid or "0"}]}], **more}


S = {"1": scene(1, "Some Film (2025)"), "2": scene(2, "Other Film (2020)", sid="wrong"), "3": scene(3, "Third (2020)", sid=None),
     "4": scene(4, "Fourth (2020)", groups=[{"group": {"id": "9", "name": "G"}, "scene_index": 1}]), "5": scene(5, "Fifth (2020)", sid="sid-5", organized=True)}


class Stash:
    stashdb_endpoint, theporndb_endpoint = BOX, "https://theporndb.net/graphql"
    marked, busy = [], []

    def _graphql(self, q, v=None):
        if "jobQueue" in q: return {"jobQueue": self.busy}  # noqa: E701
        if "plugins" in q: return {"plugins": []}  # noqa: E701
        if "sceneUpdate" in q:
            if v["i"].get("organized"):
                here = S[v["i"]["id"]]["files"][0]["path"]
                self.marked.append((v["i"]["id"], os.path.exists(local(here))))
            return {"sceneUpdate": {"id": v["i"]["id"]}}
        hit = S.get(str(((v or {}).get("s") or {}).get("id", {}).get("value")))
        return {"findScenes": {"scenes": [hit] if hit else []}}

    def scan_paths(self, paths): return "job"  # noqa: E704
    def wait_for_job(self, *a, **k): return None  # noqa: E704,E301
    def find_scene_by_path(self, path): return next(({"id": k} for k, n in (("1", "Title sid-1"), ("5", "Title sid-5")) if n in path), None)  # noqa: E704,E301


class StashDB:
    def find_scenes_by_fingerprints(self, sets):
        """A file's oshash is its scene id here; "wrong" is registered at another scene."""
        return [[{"id": "sid-9" if "wrong" in str(x) else ("sid-5" if "sid-5" in str(x) else "sid-1"), "title": "T"}] for x in sets]

    def get_scene_detail(self, sid): return {"title": f"Title {sid}", "date": "2024-04-14", "studio": {"id": "stu", "name": "Real Studio"}}  # noqa: E704,E301
    def get_studio_name(self, sid): return "Real Studio"  # noqa: E704,E301


SETTINGS = {"organized_hook": "on", "whisparr_root_folder_path": "/data", "import_sources": "/data/Import", "scene_folder_format": "scenes/{Studio Title}", "scene_naming_format": "{Scene Title} {Quality Full}",
            "movie_folder_format": "Movies/{Movie Title}", "movie_naming_format": "{Movie Title} {Quality Full}"}
db, stash = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3")), Stash()
m._db = db


def importer():
    imp = library_import.Importer(db, stash, StashDB(), None, local, lambda k: SETTINGS.get(k, ""), recycle=os.remove)
    imp.DRIFT_WATCH_SECONDS = 0
    imp._adopt, imp.sync_whisparr = lambda item: None, lambda item: "-"
    return imp


m._importer = importer
files = lambda: sorted(os.path.relpath(os.path.join(d, f), mount) for d, _, fs in os.walk(mount) for f in fs)  # noqa: E731
before = files()
plan = m.movies_single_scene_preview({"scene_ids": ["1", "2", "3", "4", "5", "77"]})["results"]
check("planned: the studio's folder, title from the provider", plan["1"]["new"] == "scenes/Real Studio/Title sid-1 WEBDL-1080p.mp4" and plan["5"]["new"] and plan["1"]["old"].startswith("Movies/Some Film"))
check("a wrong fingerprint, no id, a group, a gone scene: each stays and says why", all(plan[i]["new"] is None and plan[i]["note"] for i in ("2", "3", "4", "77"))
      and "provider id" in plan["3"]["note"] and "group" in plan["4"]["note"])
check("the preview changes nothing", files() == before and stash.marked == [])
note = importer().organized_scene("5", "on")
check("Organized alone still moves nothing out of a movie folder, and names the button", "Single scene" in note["note"] and files() == before)
stash.busy = [{"id": "1", "status": "RUNNING", "description": "Generating...", "progress": 0}]
check("a busy Stash queue holds it back", "error" in m.movies_single_scene({"scene_ids": ["1"]}) and files() == before)
stash.busy = []
entry = lambda i: {"root": "/data/Movies", "folder": f"f{i}", "videos": [{"scene_id": str(i), "has_id": True}]}  # noqa: E731
kept_lists.get(db, "movies_no_group4", lambda: [entry(1), entry(2), entry(5)])
open(local("/data/Movies/Some Film (2025)/x.url"), "w").write("")
r = m.movies_single_scene({"scene_ids": ["1", "2", "5"]})
check("the verified ones are moved, the other stays with its reason", sorted(r["done"]) == ["1", "5"] and list(r["failed"]) == ["2"]
      and os.path.exists(local("/data/scenes/Real Studio/Title sid-1 WEBDL-1080p.mp4")) and os.path.exists(local(S["2"]["files"][0]["path"])))
check("the emptied movie folder is gone, the movie folder itself stays", not os.path.exists(local("/data/Movies/Some Film (2025)")) and os.path.isdir(local("/data/Movies/Other Film (2020)")))
check("marked Organized after the move, one that was marked is left alone", stash.marked == [("1", False)])
check("they left the list", [f["folder"] for f in kept_lists.get(db, "movies_no_group4", list)[0]] == ["f2"])
print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
