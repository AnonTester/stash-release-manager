"""Tests (v0.337.0): "Complete this group" from any page a group scraper reads, the confirmation for the import, the preview of Organized.
Fake Stash, no network.   Run:  venv/bin/python scripts/test_complete_group.py"""
import atexit, os, shutil, sys, tempfile  # noqa: E401

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
TMP = os.environ["DATA_DIR"] = tempfile.mkdtemp()
atexit.register(shutil.rmtree, TMP, True)

from db import Database  # noqa: E402
import film_names  # noqa: E402
import library_movies  # noqa: E402
from library_import import Importer  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

SHOP = "https://shop.example/1/some-film.html"
PAGE = {"name": "Some Film", "aliases": None, "duration": "1:19:00", "date": "2001-12-14", "director": "D", "urls": [SHOP], "synopsis": "S",
        "studio": {"stored_id": "37", "name": "St"}, "tags": [{"stored_id": "7", "name": "t"}], "front_image": "data:front", "back_image": "data:back"}
class Stash:
    stashdb_endpoint, theporndb_endpoint = "https://stashdb.org/graphql", "https://theporndb.net/graphql"
    def __init__(self, group=None, scene=None): self.group, self.scene, self.updates = group, scene, []
    def _graphql(self, q, v):
        if "listScrapers" in q: return {"listScrapers": [{"id": "Shop", "name": "Shop", "group": {"urls": ["shop.example"], "supported_scrapes": ["URL"]}}]}
        if "scrapeGroupURL" in q: return {"scrapeGroupURL": PAGE}
        if "groupUpdate" in q: self.updates.append(v["i"]); return {"groupUpdate": {"id": "5"}}
        if "groupCreate" in q: return {"groupCreate": {"id": "9"}}
        if "sceneUpdate" in q: return {"sceneUpdate": {"id": "1"}}
        if "findGroup(" in q: return {"findGroup": self.group}
        if "findScene(" in q: return {"findScene": {"groups": []}}
        if "findScenes" in q: return {"findScenes": {"scenes": [self.scene]}}
        raise AssertionError(q)
def group(**k):  # noqa: E302
    return {"id": "5", "name": "Mine", "aliases": "", "date": None, "duration": None, "director": "", "synopsis": "", "urls": [SHOP + "/"], "studio": None, "tags": [],
            "front_image_path": "http://s/group/5/frontimage?default=true", "back_image_path": None, **k}

s = Stash(group()); m = library_movies.Movies(s, lambda k: "")
p = m.group_pages("5")
check("the page the group already has is offered, with its scraper", p["pages"] == [{"url": SHOP + "/", "scraper": "Shop"}] and "date" in p["missing"] and "cover" in p["missing"])
r = m.complete_group_from_page("5", SHOP + "/"); u = s.updates[0]
check("everything empty is filled", (u["date"], u["duration"], u["studio_id"], u["tag_ids"], u["front_image"], u["back_image"]) == ("2001-12-14", 4740, "37", ["7"], "data:front", "data:back"))
check("the name stays and the page is not added twice", "name" not in u and u["urls"] == [SHOP + "/"] and r["link"] == SHOP + "/")
s.group = group(date="1999-01-01", duration=5, director="X", synopsis="x", studio={"id": "1"}, tags=[{"id": "1"}], aliases="A", urls=[],
                front_image_path="http://s/group/5/frontimage?t=1", back_image_path="http://s/b")
r = m.complete_group_from_page("5", SHOP)
check("what is set is never touched, only the link is new", s.updates[-1] == {"id": "5", "urls": [SHOP]} and r["filled"] == [])
s.group = None
try: m.complete_group_from_page("5", SHOP); ok = False
except ValueError: ok = True
check("an unknown group is refused", ok)
check("a group made from a page names it", m.create_group("", ["1"], scrape_url=SHOP).get("page") == SHOP and "page" not in m.create_group("T", ["1"]))

db = Database(os.path.join(TMP, "t.sqlite3")) if Database.__init__.__code__.co_argcount > 1 else Database()
getattr(db, "init", getattr(db, "init_schema", lambda: None))()
g = {"id": "5", "name": "Some Film", "date": "2001-12-14", "scene_count": 1, "urls": [SHOP], "studio": None}
check("not confirmed before", not library_movies.is_confirmed(db, g) and not library_movies.is_confirmed(None, g))
library_movies.confirm_group(db, "5", SHOP + "/")
check("confirmed by the chosen page, until the link is gone", library_movies.is_confirmed(db, g) and not library_movies.is_confirmed(db, {**g, "urls": []})
      and not library_movies.is_confirmed(db, {**g, "id": "6"}))

def importer(db_, organized=False):
    path = "/data/Scenes/a/x.mp4"
    sc = {"id": "1", "title": "T", "date": None, "organized": organized, "studio": None, "tags": [], "stash_ids": [], "groups": [{"scene_index": None, "group": g}],
          "files": [{"id": "f", "path": path, "width": 640, "height": 480, "duration": 4740, "mod_time": "2020-01-01", "fingerprints": []}]}
    i = object.__new__(Importer)
    i.db, i.stashdb, i.theporndb, i.get_whisparr, i.extra_providers, i.stash = db_, None, None, None, [], Stash(scene=sc)
    i._root, i.roots, i.to_local = (lambda: "/data"), (lambda: ["/data/Scenes"]), (lambda p: p.replace("/data", TMP, 1))
    i._is_vr, i._identify, i._verify, i.renamer_guard = (lambda s, f, r: False), (lambda s: {}), (lambda p: {}), (lambda force: None)
    conf = {"movie_folder_format": film_names.DEFAULT_FOLDER_FORMAT, "movie_naming_format": film_names.DEFAULT_FILE_FORMAT, "organized_hook": "on"}
    i.setting = lambda key: conf.get(key, "")
    return i
it = importer(db)._analyse_scenes("/data/Scenes", [importer(db).stash.scene], identify=False)["items"][0]
check("import: the chosen page confirms the movie", it["kind"] == "movie" and "page you chose" in it["how"] and it["new_path"].startswith("/data/Movies/Some Film (2001)/"))
with db.connect() as conn: conn.execute("DELETE FROM group_confirmed")
it = importer(db)._analyse_scenes("/data/Scenes", [importer(db).stash.scene], identify=False)["items"][0]
check("import: a link alone does not", it["kind"] == "unknown" and "no ThePornDB movie link" in it["how"])
plan = importer(db).organized_plan("1")
check("preview of Organized: the move of a movie is shown", plan["new"] and plan["new"].startswith("Movies/Some Film (2001)/"))
check("... and the scene without the mark is not moved", importer(db).organized_scene("1", "on") == {"skipped": "not organized"})
print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
