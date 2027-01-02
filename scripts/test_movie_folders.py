"""Videos without a group (v0.334.0): "Dismiss" (no film) with its way back, covers, and no wishlist by accident. No network.
Run:  venv/bin/python scripts/test_movie_folders.py"""
import os
import re
import sys
import tempfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import film_groups  # noqa: E402
import library_movies  # noqa: E402
import routers.maintenance as m  # noqa: E402
from db import Database  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

COVER, NONE = "http://s/group/1/frontimage?t=1", "http://s/group/2/frontimage?default=true"
GROUPS = [{"id": "1", "name": "Big Film", "date": "2015-01-01", "scene_count": 0, "front_image_path": COVER, "scenes": []},
          {"id": "2", "name": "Other Movie", "date": None, "scene_count": 0, "front_image_path": NONE, "scenes": []}]
SCENES = [{"id": str(i), "title": t, "date": None, "files": [{"id": "f", "path": p, "duration": 3600, "width": 1, "height": 1}]} for i, t, p in (
    (1, "", "/data/Movies/Big Film (2015)/Big Film cd1.mp4"), (2, "", "/data/Movies/Big Film (2015)/Big Film cd2.mp4"), (3, "Clip", "/data/Movies/Just A Clip (2020)/clip.mp4"))]
reads = []


class Stash:
    def _graphql(self, query, variables=None):
        reads.append(query)
        return {"findScenes": {"scenes": SCENES}} if "findScenes" in query else {"findGroups": {"groups": GROUPS}}


class Movies(library_movies.Movies):
    def __init__(self):
        self.stash, self.setting = Stash(), None

    def movie_roots(self):
        return ("/data/Movies/",)


m._db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
m._movies = Movies
keys = lambda part="folders": [f["key"] for f in m.movies_no_group()[part]]  # noqa: E731
BIG, CLIP = "/data/Movies/Big Film (2015)", "/data/Movies/Just A Clip (2020)"
check("both are listed, with a key", keys() == [BIG, CLIP] and keys("dismissed") == [])
big = m.movies_no_group()["folders"][0]
check("the group of the same name carries its cover", big["existing_group"]["cover"] is True and big["groups"][0]["cover"] is True and len(big["videos"]) == 2)
check("the stand-in picture of Stash is no cover", [g["cover"] for g in Movies().groups_without_files()] == [True, False])
check("the pair is suggested", [p["key"] for p in m.movies_compare_groups()["pairs"]] == [BIG])

n = len(reads)
out = m.movies_no_group_dismiss({"keys": [BIG, BIG, CLIP]})
check("dismissed, each once", out["changed"] == 2 and keys() == [] and keys("dismissed") == [BIG, CLIP])
check("... and not suggested for an empty group", m.movies_compare_groups()["pairs"] == [])
check("... twice changes nothing", m.movies_no_group_dismiss({"keys": [BIG]})["changed"] == 0)
m.movies_no_group_dismiss({"keys": [r["key"] for r in out["previous"]], "undo": True})
check("the undo brings them back", keys() == [BIG, CLIP] and keys("dismissed") == [])
check("none of it reads Stash again", len(reads) == n)
g = {**GROUPS[0], "scenes": [{"id": "1", "title": "", "stash_ids": [], "files": SCENES[0]["files"]}]}
check("a multi-file group says whether it has a cover", film_groups._entry(g)["cover"] is True)

panel = open(os.path.join(here, "..", "plugin", "stash-release-manager-group-panel.js"), encoding="utf8").read()
page = open(os.path.join(here, "..", "plugin", "stash-release-manager-maintenance.js"), encoding="utf8").read()
tool = page[page.index("function buildCompleteGroup"):page.index('// "This is the whole film" --')]  # "Complete this group" asks nothing of the wishlist (films_*)
part = panel[panel.index("const mayWant"):panel.index("// 4) the ThePornDB data")]
check("the window offers what puts a movie on the wishlist only for a group without files", "!(inWindow && hasFiles)" in part and len(re.findall(r"if \(mayWant && ", part)) == 2
      and "films_" not in tool and "buildCompleteGroup(" in panel)
print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
