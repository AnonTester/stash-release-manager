"""Queue > Stuck, "a scene with the same title, date and studio is in the library" (v0.315.8): owned_check.describe() names the Stash scene and what can
(not) prove it is the wanted one, and the stuck-reasons answer carries it as `library`. No network.
Run:  venv/bin/python scripts/test_library_match_describe.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import history, owned_check, release_repo  # noqa: E402
from db import Database  # noqa: E402
from routers import releases as rel  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)

def library(**over):
    scene = {"id": "7", "title": "Sample Title", "stash_ids": [{"endpoint": "T", "stash_id": "t1"}], "studio": {"name": "Example Studio"},
             "files": [{"path": "/data/x/Sample Title.mp4", "height": 1080, "duration": 2000.0, "fingerprints": [{"type": "oshash", "value": "aa"}]}]}
    scene.update(over); return scene

class Stash:
    stashdb_endpoint, theporndb_endpoint = "S", "T"
    def __init__(self, scene): self.scene = scene
    def scenes_by_dates(self, dates): return {d: [self.scene] for d in dates}

class Provider:
    def __init__(self, fps): self.fps = fps
    def get_scene_fingerprints(self, sid): return self.fps

release = {"provider": "stashdb", "scene_stashdb_id": "s1", "title": "sample title", "scene_date": "2023-06-21", "studio_name": "ExampleStudio"}
def run(scene, fps):
    owned_check._cache.clear()
    return owned_check.describe(Stash(scene), lambda prov: Provider(fps), [release]).get("s1")

d = run(library(), [{"algorithm": "PHASH", "hash": "pp", "duration": 2001}, {"algorithm": "OSHASH", "hash": "zz", "duration": 2001}])
check("the library scene is named: id, title, studio", d and (d["scene_id"], d["title"], d["studio"]) == ("7", "Sample Title", "Example Studio"))
check("its stash-box ids are named (only ThePornDB here)", d["ids"] == ["ThePornDB"] and "tagged only with ThePornDB" in d["text"])
check("its file is described with name, length, height and hash types", d["files"] == [{"name": "Sample Title.mp4", "duration": 2000.0, "height": 1080, "hashes": ["oshash"]}]
      and "Sample Title.mp4" in d["text"] and "33:20, 1080p" in d["text"] and "hashes: oshash" in d["text"])
check("what the provider has is named, with the length", d["provider_hashes"] == ["oshash", "phash"] and "StashDB has oshash, phash" in d["text"] and "(length 33:21)" in d["text"])
check("different oshash values: nothing in common, not proven", d["common"] == [] and "No fingerprint in common" in d["text"])
check("no path in the text (only the file name)", "/data" not in d["text"])

d = run(library(), [{"algorithm": "PHASH", "hash": "pp", "duration": 2001}])
check("the provider has only phash, the file only oshash: says nothing can be compared", "nothing can be compared" in d["text"])
d = run(library(), [{"algorithm": "OSHASH", "hash": "aa", "duration": 900}])
check("same oshash but another length: named as in common, still not proven", d["common"] == ["oshash"] and "length does not fit" in d["text"])
d = run(library(stash_ids=[]), [])
check("no ids, no provider fingerprints: says so", "not tagged with any stash-box id" in d["text"] and "has no fingerprints" in d["text"])
check("another title and studio: nothing described", run(library(title="Other", studio={"name": "Elsewhere"}), []) is None)
check("a scene already carrying this provider's id is left to the ordinary check", run(library(stash_ids=[{"endpoint": "S", "stash_id": "other"}]), []) is None)

# the route adds it to a stuck scene whose last result is maybe_in_library, cached
db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3")); history.init(db)
with db.connect() as conn:
    conn.execute("""INSERT INTO release (provider, scene_stashdb_id, entity_type, entity_stashdb_id, title, scene_date, scene_created, studio_name, status)
                    VALUES ('stashdb','s1','studio','x','Sample Title','2023-06-21','2023-06-21','Example Studio','sent_to_whisparr')""")
release_repo.set_search_result_for_scene(db, "stashdb", "s1", "maybe_in_library")
rel._db = db
owned_check._cache.clear()
asked = []
class CountingStash(Stash):
    def scenes_by_dates(self, dates): asked.append(dates); return super().scenes_by_dates(dates)
rel._get_stash_client = lambda: CountingStash(library())
rel._get_provider_client = lambda prov: Provider([])
rel._library_match_cache.clear()
out = rel.stuck_reasons({"scenes": [{"provider": "stashdb", "scene_stashdb_id": "s1"}]})
entry = out["reasons"]["stashdb:s1"]
check("stuck-reasons: group handled, with the library scene attached", entry["group"] == "handled" and entry["library"]["scene_id"] == "7")
rel.stuck_reasons({"scenes": [{"provider": "stashdb", "scene_stashdb_id": "s1"}]})
check("a second visit does not ask Stash again (cached)", len(asked) == 1)
release_repo.set_search_result_for_scene(db, "stashdb", "s1", "no_candidates")
check("another result code gets no library part", "library" not in rel.stuck_reasons({"scenes": [{"provider": "stashdb", "scene_stashdb_id": "s1"}]})["reasons"]["stashdb:s1"])

print("\nALL OK" if not fails else "\nFAILED: %s" % fails)
sys.exit(1 if fails else 0)
