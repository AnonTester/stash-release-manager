"""Tests (v0.325.0): choosing a provider scene field by field (take_over.py).
Run: venv/bin/python scripts/test_take_over.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
import take_over

FAILS = []
def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

SD, TP = "https://stashdb.example/graphql", "https://tpdb.example/graphql"


class Stash:
    stashdb_endpoint, theporndb_endpoint = SD, TP

    def __init__(self):
        self.updates, self.created, self.holder = [], [], None
        self.scene = {"id": "5", "title": "Old Title", "date": "", "details": "my note", "studio": {"id": "1", "name": "Old Studio", "stash_ids": []},
                      "performers": [{"id": "10", "name": "Ann"}, {"id": "11", "name": "Mine Only"}], "tags": [{"id": "20", "name": "my tag"}],
                      "stash_ids": [{"endpoint": SD, "stash_id": "old-id"}, {"endpoint": TP, "stash_id": "tp-id"}],
                      "files": [{"id": "7", "path": "/lib/scenes/Old Studio/x.mp4", "width": 1920, "height": 1080, "duration": 60}]}
        self.scraped = {"title": "New Title", "date": "2020-01-02", "details": None, "studio": {"stored_id": None, "name": "New Studio", "remote_site_id": "st"},
                        "performers": [{"stored_id": "10", "name": "Ann"}, {"stored_id": None, "name": "Bea", "remote_site_id": "p2"}],
                        "tags": [{"stored_id": "21", "name": "their tag"}, {"stored_id": None, "name": "unknown tag"}], "image": "data:image/jpeg;base64,AA"}

    def _graphql(self, q, v):
        return {"findScene": self.scene}

    def scrape_scene_by_stashdb_id(self, sid, endpoint=None):
        return self.scraped

    def find_studio_id_by_name(self, name):
        return None

    def find_scene_by_stashdb_id(self, sid, endpoint=None):
        return self.holder

    def create_studio(self, name, endpoint, stash_id=None):
        self.created.append(("studio", name)); return "90"

    def create_performer_from_scraped(self, p, endpoint=None):
        self.created.append(("performer", p["name"], endpoint)); return "91"

    def ensure_tag(self, name):
        self.created.append(("tag", name)); return "92"

    def update_scene(self, fields):
        self.updates.append(fields)


class Organizer:
    def _root(self): return "/lib"
    def _studio_folder_name(self, studio): return studio["name"]
    def expected_path(self, scene, file, studio): return f"/lib/scenes/{studio}/{scene['title']} - {scene['date']}.mp4"


s, o = Stash(), Organizer()
data = take_over.preview(s, o, "5", SD, "new-id")
by = lambda key: {e["name"]: e for e in data[key]}
check("performers: own ones stay ticked, unknown ones of the provider are not", [e["checked"] for e in (by("performers")["Ann"], by("performers")["Mine Only"], by("performers")["Bea"])] == [True, True, False])
check("tags: own tag stays, the known new one is added, the unknown one is not", [by("tags")[n]["checked"] for n in ("my tag", "their tag", "unknown tag")] == [True, True, False])
choice = take_over.default_choice(data)
check("a value the provider lacks stays as it is", choice["details"] == "my note" and choice["title"] == "New Title")
check("an unknown studio is not preselected", choice["studio"] == "current")
check("the new id replaces the old one of the same provider, other providers' ids stay", set(choice["ids"]) == {f"{SD}|new-id", f"{TP}|tp-id"})
check("the name follows the chosen values", data["filename"]["new"] == "scenes/Old Studio/New Title - 2020-01-02.mp4" and data["filename"]["possible"])
check("nothing is written or created by looking", not s.updates and not s.created)

backups = []
res = take_over.apply(s, o, "5", SD, "new-id", choice, backup=lambda: backups.append(1))
u = s.updates[-1]
check("the preselection is written: own tag and performer kept", u["performer_ids"] == ["10", "11"] and sorted(u["tag_ids"]) == ["20", "21"] and "studio_id" not in u)
check("cover taken, scene saved first, nothing created", u["cover_image"].startswith("data:") and backups == [1] and not s.created and res["took_id"] and not res["renamed"])

res = take_over.apply(s, o, "5", SD, "new-id", {**choice, "studio": "new", "cover": "current", "performers": ["new:p2"], "tags": [], "ids": [f"{SD}|old-id"]})
u = s.updates[-1]
check("what is ticked is created and written, nothing else", u["studio_id"] == "90" and u["performer_ids"] == ["91"] and u["tag_ids"] == [] and "cover_image" not in u)
check("a new performer gets the provider's endpoint", ("performer", "Bea", SD) in s.created)
check("the old id can be kept", not res["took_id"] and u["stash_ids"] == [{"endpoint": SD, "stash_id": "old-id"}])


def refused(**change):
    n = len(s.updates)
    try:
        take_over.apply(s, o, "5", SD, "new-id", {**choice, **change})
    except RuntimeError:
        return len(s.updates) == n
    return False


check("two ids of one provider are refused", refused(ids=[f"{SD}|new-id", f"{SD}|old-id"]))
check("a wrong date is refused", refused(date="yesterday"))
s.holder = {"id": "99", "title": "other"}
check("an id another scene holds is refused", refused())
s.holder = None
s.scene["files"][0]["path"] = "/lib/Movies/Film/x.mp4"
check("a film file is not renamed", not take_over.preview(s, o, "5", SD, "new-id")["filename"]["possible"])

# the routes: the finding closes, the choice reaches Stash
import tempfile, shutil, atexit
tmp = tempfile.mkdtemp(); atexit.register(shutil.rmtree, tmp, True)
from db import Database
import library_check_repo, own_ids
from routers import maintenance as m
db = Database(os.path.join(tmp, "t.sqlite3"))
library_check_repo.get_finding = lambda _db, i: {"id": i, "status": "pending", "scene_id": "5", "scene_title": "Old Title", "kind": "mismatch", "candidates": [{"id": "new-id"}]}
closed = []
library_check_repo.set_finding_status = lambda _db, i, status, **kw: closed.append((i, status))
s.scene["files"][0]["path"] = "/lib/scenes/Old Studio/x.mp4"
class Importer:
    def _backup_scene(self, *a): backups.append(a)
m._db, m._get_stash_client, m._organizer, m._importer = db, lambda: s, lambda: o, lambda: Importer()
m._finding_provider = lambda finding: (None, None, None)
body = {"kind": "finding", "ref": 3, "candidate_id": "new-id"}
check("route: preview", m.take_over_preview(body)["scene_id"] == "5")
check("route: name", m.take_over_name({**body, "choice": choice})["possible"])
res = m.take_over_apply({**body, "choice": choice})
check("route: apply closes the finding and remembers the id as yours", res["took_id"] and closed == [(3, "applied")] and ("5", "new-id") in own_ids.hidden(db))

print("\nALL OK" if not FAILS else f"\n{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
