"""What the compare dialog of a failed import is given (v0.285.0)."""
import os, sys, tempfile, json
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import file_importer as fi, release_repo, history  # noqa: E402
from db import Database  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
history.init(db)
NEW, OLD = "/data/scenes/S/New.mp4", "/data/scenes/S/Old.mp4"
def make(upgrade_of=None, found=None):
    with db.connect() as c:
        c.execute("DELETE FROM release")
        c.execute("""INSERT INTO release (provider, scene_stashdb_id, entity_type, entity_stashdb_id, title, scene_created, discovered_at, status,
                     pending_import_path, import_error_code, upgrade_of, mismatch_found, grabbed_title) VALUES
                     ('stashdb','A','studio','e','Wanted','2020-01-01','2020-01-01','import_failed',?, 'fingerprint_mismatch', ?, ?, 'Some.Release')""",
                  (NEW, upgrade_of, json.dumps(found) if found else None))

class Stash:
    stashdb_endpoint = theporndb_endpoint = "x"
    in_library = {}
    def find_scene_by_path(self, p):
        return {"id": {NEW: "2", OLD: "1"}[p], "files": [{"id": "f" + p[-7], "path": p}]} if p in (NEW, OLD) else None
    def scene_of_file_id(self, fid): return None
    def scene_card(self, sid):
        dur = {"1": 1100, "2": 600}[str(sid)]
        return {"id": str(sid), "title": f"scene {sid}", "date": "", "studio": "", "performers": [], "files": 1,
                "file": {"id": "f", "path": "p", "width": 1920, "height": 1080, "duration": dur, "size": 1, "codec": "h264", "bit_rate": 1}}
    def stash_ids_in_library(self, endpoint, ids): return self.in_library
class Provider:
    def get_scene_detail(self, i):
        return {"title": "Other", "date": "2019-02-03", "studio": {"name": "Studio X"}, "performers": [{"performer": {"name": "Jane"}}]}
fi._provider_client = lambda *a: Provider()
fi._provider_endpoint = lambda *a: "ep"

make()
v = fi.wrong_file_view(db, Stash(), None, "stashdb", "A")
check("plain wishlist scene: no local scene, downloaded card", v["local"] is None and v["downloaded"]["id"] == "2" and v["downloaded"]["release_name"] == "Some.Release")
check("not looked up yet: says so", v["verdict"]["tone"] == "info" and "not known yet" in v["verdict"]["text"] and not v["checked"])
make(found={"id": None, "checked": "2026-12-28 10:00", "name_fits": True})
v = fi.wrong_file_view(db, Stash(), None, "stashdb", "A")
check("nothing found, name fits: probably an unregistered encode", "No other scene" in v["verdict"]["text"] and "encode" in v["verdict"]["text"] and v["checked"])
make(found={"id": "B", "title": "Other", "studio": "Studio X", "date": "2019-02-03", "list": "wishlist", "source": "provider"})
v = fi.wrong_file_view(db, Stash(), None, "stashdb", "A")
check("found on the wishlist: a different video, usable for it", v["verdict"]["tone"] == "bad" and "wishlist" in v["verdict"]["text"] and v["can_use_for_found"] and v["wanted_elsewhere"])
check("found scene carries its performers", v["found"]["performers"] == ["Jane"])
make(found={"id": "B", "title": "Other", "list": None, "source": "name"})
v = fi.wrong_file_view(db, Stash(), None, "stashdb", "A")
check("found by name only: not usable automatically", not v["can_use_for_found"] and v["verdict"]["tone"] == "warn")
make(found={"id": "B", "title": "Other", "list": None, "source": "provider", "duplicate_of": {"title": "Twin", "path": "p"}})
v = fi.wrong_file_view(db, Stash(), None, "stashdb", "A")
check("a copy of a library file", "copy" in v["verdict"]["text"] and not v["can_use_for_found"])
make(upgrade_of=OLD)
v = fi.wrong_file_view(db, Stash(), None, "stashdb", "A")
check("upgrade: the file it would replace is shown, and the shorter length said", v["is_upgrade"] and v["local"]["id"] == "1" and "8:20 min shorter" in v["verdict"]["text"])
make()
s = Stash(); s.in_library = {"A": "9"}
s.scene_card = lambda sid: {"id": str(sid), "file": {"duration": 600}, "title": "t"}
v = fi.wrong_file_view(db, s, None, "stashdb", "A")
check("scene already in the library under this id is the local one", v["local"] and v["local"]["id"] == "9")
make(found={"id": "B", "title": "Other", "list": None, "source": "provider"})
s = Stash(); s.in_library = {"B": "9"}
_card = s.scene_card
s.scene_card = lambda sid: {"id": "9", "title": "lib", "files": 1, "file": {"duration": 1}} if str(sid) == "9" else _card(sid)
v = fi.wrong_file_view(db, s, None, "stashdb", "A")
check("found scene is in the library already: the dialog is told and gets that scene's file to compare", v["found"].get("in_library") == "9" and v["can_use_for_found"]
      and v["found_local"] and v["found_local"]["id"] == "9")
v = fi.wrong_file_view(db, Stash(), None, "stashdb", "A")
check("found scene is not in the library: no in_library, no library card", "in_library" not in v["found"] and v["found_local"] is None)
check("no failed import: error", "error" in fi.wrong_file_view(db, Stash(), None, "stashdb", "ZZZ"))
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
