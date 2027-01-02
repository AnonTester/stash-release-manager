"""Tests (v0.338.0): a freshly imported scene is read back after the tag and compared with the scrape (34 of 62 scenes kept the title Stash made of the file
name while History said "Imported and verified"); the provider's cover is sent, a cover that cannot be fetched does not cost the rest of the update, and a studio
the provider knows and Stash does not is created -- but never when several local studios match. No network. Run: venv/bin/python scripts/test_tag_readback.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import file_importer as fi, history, library_check  # noqa: E402
import stash_client as sc  # noqa: E402
from db import Database  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
history._db = None
history.init(db)
fi.TAG_READBACK_DELAY = 0
SCRAPED = {"title": "Proper Title", "date": "2020-01-02", "studio": {"name": "Some Studio", "remote_site_id": "s1"}, "performers": [{"name": "A"}, {"name": "B"}], "image": "http://img/c.jpg"}

class Stash:
    """What Stash holds about scene 7; `states` = what successive read-backs see."""
    def __init__(self, states): self.states, self.reads = list(states), 0
    def find_scene_by_path(self, path): return {"id": "7"}
    def _graphql(self, q, v):
        self.reads += 1
        return {"findScene": self.states.pop(0) if len(self.states) > 1 else self.states[0]}
GOOD = {"title": "Proper Title", "date": "2020-01-02", "studio": {"id": "1"}, "performers": [{"id": "1"}, {"id": "2"}]}
REVERTED = {**GOOD, "title": "Proper Title - 2020-01-02 WEBDL-"}
applied = []
def fake_apply(stash, scene_id, target, **kw):
    applied.append(kw.get("create_missing_studios"))
    return {"id": scene_id, "title": "Proper Title", "scraped": SCRAPED}
library_check.apply_fix = fake_apply
def warnings():
    with db.connect() as conn:
        return [r["message"] for r in conn.execute("SELECT message FROM history WHERE level = 'warning' ORDER BY id")]

r = fi._tag_imported_scene(Stash([GOOD]), "sid", "/p.mp4", provider="stashdb")
check("complete: one apply, no warning, studios may be created", r == "7" and applied == [True] and not warnings())
applied.clear()
r = fi._tag_imported_scene(Stash([REVERTED, GOOD]), "sid", "/p.mp4", provider="stashdb")
check("the title was put back by something: applied once more, no warning when it holds", r == "7" and len(applied) == 2 and not warnings())
applied.clear()
fi._tag_imported_scene(Stash([REVERTED]), "sid", "/p.mp4", provider="stashdb")
w = warnings()
check("still wrong after the second try: History says what is missing", len(applied) == 2 and len(w) == 1 and "metadata is incomplete" in w[0] and "title is still" in w[0])
partial = {**GOOD, "studio": None, "performers": [{"id": "1"}], "date": None}
fi._tag_imported_scene(Stash([partial]), "sid", "/p.mp4", provider="stashdb")
w = warnings()[-1]
check("studio, date and performers are compared too", "studio 'Some Studio' is not linked" in w and "date is missing" in w and "1 of 2 performers" in w)
before = len(warnings())
def boom(*a, **k): raise RuntimeError("scrape failed")
library_check.apply_fix = boom
r = fi._tag_imported_scene(Stash([GOOD]), "sid", "/p.mp4", provider="stashdb")
check("a tag that fails is no longer silent (the file is still imported)", r == "7" and "could not be applied" in warnings()[-1] and len(warnings()) == before + 1)
library_check.apply_fix = lambda *a, **k: {"id": "7", "title": "x"}  # a result without the scrape (older stubs): no read-back, no error
check("no scrape in the result: nothing to compare", fi._tag_imported_scene(Stash([GOOD]), "sid", "/p.mp4", provider="stashdb") == "7")

# ---- retag_scene: cover + studio creation
class Client(sc.StashClient):
    def __init__(self, matches=(), fail_cover=False):
        self.stashdb_endpoint = "https://stash-box/graphql"
        self.matches, self.fail_cover, self.sent, self.created = set(matches), fail_cover, [], []
    def _graphql(self, q, v):
        inp = v.get("input") or {}
        if "title" in inp or "cover_image" in inp:
            self.sent.append(dict(inp))
            if self.fail_cover and "cover_image" in inp:
                raise RuntimeError("could not read the image")
            return {"sceneUpdate": {"id": inp["id"], "title": inp.get("title")}}
        return {"findScene": {"stash_ids": []}}
    def _studio_ids_by_name(self, name): return set(self.matches)
    def create_studio(self, name, endpoint, stash_id=None):
        self.created.append((name, endpoint, stash_id)); return "99"
    def add_studio_stash_id(self, *a): return True
SC = {"title": "T", "date": "2020-01-02", "studio": {"name": "Some Studio", "remote_site_id": "s1"}, "performers": [], "image": "http://img/c.jpg"}
c = Client()
c.retag_scene("7", SC, "sid", create_missing_studios=True)
check("cover: the provider's image goes in as cover_image", c.sent[-1].get("cover_image") == "http://img/c.jpg")
check("studio: none known in Stash -> created with the provider's id and linked", c.created == [("Some Studio", "https://stash-box/graphql", "s1")] and c.sent[-1]["studio_id"] == "99")
c = Client()
c.retag_scene("7", SC, "sid")
check("studio: not created unless asked for (Fingerprint check etc.)", not c.created and "studio_id" not in c.sent[-1])
c = Client(matches={"4", "5"})
c.retag_scene("7", SC, "sid", create_missing_studios=True)
check("studio: several local matches = ambiguous: neither linked nor created", not c.created and "studio_id" not in c.sent[-1])
c = Client(matches={"4"})
c.retag_scene("7", SC, "sid", create_missing_studios=True)
check("studio: one local match is used, none created", not c.created and c.sent[-1]["studio_id"] == "4")
c = Client(fail_cover=True)
c.retag_scene("7", SC, "sid", create_missing_studios=True)
check("a cover that cannot be read: updated again without it, title kept", len(c.sent) == 2 and "cover_image" not in c.sent[-1] and c.sent[-1]["title"] == "T")
c = Client()
c.retag_scene("7", {**SC, "image": None}, "sid")
check("no image in the scrape: no cover sent", "cover_image" not in c.sent[-1])
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
