"""Tests (v0.338.0, api/metadata_repair.py): the list of scenes with a provider id but no real title / studio / date, and the fill-only re-scrape (nothing anybody
chose is replaced). No network. Run: venv/bin/python scripts/test_metadata_repair.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import metadata_repair as mr  # noqa: E402
import stash_client as sc  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

SB, PD = "https://stash-box/graphql", "https://porndb/graphql"
def scene(i, title, basename="Some Scene - 2020-01-01 WEBDL-1080p.mp4", studio="S", date="2020-01-01", ids=((SB, "x"),), details="d", performers=1, tags=1):
    return {"id": str(i), "title": title, "date": date, "details": details, "studio": {"id": "1", "name": studio} if studio else None,
            "performers": [{"id": "p"}] * performers, "tags": [{"id": "t"}] * tags, "stash_ids": [{"endpoint": e, "stash_id": v} for e, v in ids],
            "files": [{"basename": basename, "path": "/data/" + basename}]}

SCENES = [scene(1, "Some Scene - 2020-01-01 WEBDL-"),                 # file-name title
          scene(2, "A Real Title"),                                   # complete
          scene(3, "A Real Title", studio=None),                      # no studio
          scene(4, "A Real Title", date=None),                        # no date
          scene(5, "Some Scene - 2020-01-01 WEBDL-", ids=()),         # nothing to scrape with
          scene(6, "Some Scene - 2020-01-01 WEBDL-", studio=None, ids=((PD, "y"),)),  # ThePornDB id only
          scene(7, "Some Scene - 2020-01-01", date="2020-01-01")]     # a title someone wrote (shorter than the name by more than the resolution)

class Stash(sc.StashClient):
    def __init__(self):
        self.stashdb_endpoint, self.theporndb_endpoint = SB, PD
        self.by_id = {s["id"]: dict(s) for s in SCENES}
        self.retag_calls, self.scrape_calls = [], []
    def _graphql(self, q, v):
        if "findScenes" in q:
            page, per = v["f"]["page"], v["f"]["per_page"]
            allscenes = [s for s in self.by_id.values() if s["stash_ids"]]
            return {"findScenes": {"count": len(allscenes), "scenes": allscenes[(page - 1) * per: page * per]}}
        return {"findScene": self.by_id.get(v["id"])}
    def scrape_scene_by_stashdb_id(self, stash_id, endpoint=None):
        self.scrape_calls.append((stash_id, endpoint))
        return None if stash_id == "gone" else {"title": "Scraped Title", "date": "2020-01-01", "studio": {"name": "S"}, "performers": []}
    def retag_scene(self, scene_id, scraped, stash_id, **kw):
        self.retag_calls.append((scene_id, kw))
        if kw["fill_only"].get("title_is_auto"):
            self.by_id[scene_id]["title"] = scraped["title"]
        if not kw["fill_only"]["has_studio"]:
            self.by_id[scene_id]["studio"] = {"id": "9", "name": "S"}

st = Stash()
found = {x["id"]: x for x in mr.scan(st)}
check("listed: file-name title, no studio, no date, ThePornDB-only", set(found) == {"1", "3", "4", "6"})
check("complete scene, scene without a provider id and a hand-written title are left out", not ({"2", "5", "7"} & set(found)))
check("reasons are named", found["1"]["reasons"] == ["the title is the file name"] and found["3"]["reasons"] == ["no studio"] and found["4"]["reasons"] == ["no date"])
check("the provider of each is known", found["1"]["provider"] == "stashdb" and found["6"]["provider"] == "theporndb")

r = mr.repair(st, ["1"])["results"][0]
check("repair: fill only, with the facts of the scene", r["ok"] and st.retag_calls[0][1]["fill_only"] == {
    "title_is_auto": True, "date": "2020-01-01", "details": "d", "has_studio": True, "has_performers": True, "has_tags": True})
check("repair: studios may be created, performers too, other ids are kept", st.retag_calls[0][1]["create_missing_studios"] and st.retag_calls[0][1]["keep_other_endpoints"])
check("repair: the scene now carries the scraped title", st.by_id["1"]["title"] == "Scraped Title" and r["title"] == "Scraped Title")
r = mr.repair(st, ["6"])["results"][0]
check("repair: ThePornDB id is scraped at its own endpoint", st.scrape_calls[-1] == ("y", PD) and r["ok"])
r = mr.repair(st, ["99", "5"])["results"]
check("repair: unknown scene and scene without an id are reported, not raised", "no scene" in r[0]["error"] and "no StashDB" in r[1]["error"])
st.by_id["8"] = scene(8, "Some Scene - 2020-01-01 WEBDL-", ids=((SB, "gone"),))
check("repair: a scene the provider no longer has is reported and the rest goes on", "no longer" in mr.repair(st, ["8", "3"])["results"][0]["error"])
check("repair: still-missing things are reported", mr.repair(st, ["4"])["results"][0]["remaining"] == ["no date"])

# ---- retag_scene's fill_only: what is there stays
class Client(sc.StashClient):
    def __init__(self): self.stashdb_endpoint, self.sent = SB, []
    def _graphql(self, q, v):
        if "SceneUpdateInput" in q or "sceneUpdate" in q:
            self.sent.append(dict(v["input"])); return {"sceneUpdate": {"id": "1"}}
        return {"findScene": {"stash_ids": []}}
    def _studio_ids_by_name(self, n): return {"4"}
    def add_studio_stash_id(self, *a): return True
SCR = {"title": "New", "date": "2021-01-01", "details": "new text", "studio": {"name": "S", "stored_id": "4"}, "performers": [{"name": "P", "stored_id": "9"}],
       "tags": [{"name": "T", "stored_id": "8"}], "image": "http://i/c.jpg"}
c = Client(); c.retag_scene("1", SCR, "x", fill_only={"title_is_auto": False, "date": "2020-05-05", "details": "mine", "has_studio": True, "has_performers": True, "has_tags": True})
u = c.sent[-1]
check("fill only: a chosen title, date, description, studio, performers, tags and cover are kept", not ({"title", "date", "details", "studio_id", "performer_ids", "tag_ids", "cover_image"} & set(u)))
c = Client(); c.retag_scene("1", SCR, "x", fill_only={"title_is_auto": True, "date": None, "details": None, "has_studio": False, "has_performers": False, "has_tags": False})
u = c.sent[-1]
check("fill only: what is missing is set (title, date, description, studio, performers, tags, cover)", u["title"] == "New" and u["date"] == "2021-01-01" and u["details"] == "new text"
      and u["studio_id"] == "4" and u["performer_ids"] == ["9"] and u["tag_ids"] == ["8"] and u["cover_image"] == "http://i/c.jpg")
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
