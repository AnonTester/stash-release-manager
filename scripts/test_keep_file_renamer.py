"""'Other video, keep file' with another renamer plugin enabled, and honest messages (v0.285.0)."""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import file_importer as fi, release_repo, history, library_organize  # noqa: E402
from db import Database  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
history.init(db)
PATH = "/data/scenes/Dl/raw.mp4"
def reset():
    with db.connect() as c:
        c.execute("DELETE FROM release")
        c.execute("""INSERT INTO release (provider, scene_stashdb_id, entity_type, entity_stashdb_id, title, scene_created, discovered_at, status,
                     pending_import_path, import_error_code, studio_name) VALUES ('stashdb','A','studio','e','T','2020-01-01','2020-01-01','import_failed',?, 'fingerprint_mismatch','S')""", (PATH,))
row = lambda: release_repo.list_rows_for_scene(db, "stashdb", "A")[0]

class Stash:
    stashdb_endpoint = theporndb_endpoint = "x"
    def __init__(self, path=PATH): self.path = path
    def find_scene_by_path(self, p):
        return {"id": "7", "stash_ids": [], "files": [{"id": "f9", "path": self.path}]} if p == self.path else None
    def scene_of_file_id(self, fid): return {"scene": self.find_scene_by_path(self.path), "file": {"id": "f9", "path": self.path}}

fi._trigger_generate = lambda *a, **k: None
fi.duplicate_of = lambda *a, **k: None
fi.blocklist_download = lambda *a, **k: "Some.Release"
fi._remove_download_now = lambda *a, **k: False
fi.known_release.record = lambda *a, **k: None
fi.identify_wrong_file = lambda *a, **k: None
fi._provider_client = lambda *a: None

# 1. another renamer is enabled: the file stays, the row is resolved, nothing is refused
reset()
fi.move_by_own_data_hook = lambda sid, path, studio: {"new_path": path, "left_to_renamer": ["renamerOnUpdate"]}
res = fi.keep_as_other_video(db, Stash(), None, "stashdb", "A")
check("kept although a renamer is active", res.get("ok") and res["left_to_renamer"] == ["renamerOnUpdate"])
check("row back on the wishlist, nothing pending", row()["status"] == "sent_to_whisparr" and row()["pending_import_path"] is None)

# 2. the file was moved by the renamer meanwhile (user edited the scene): still found
reset()
seen = []
release_repo.set_pending_import_file(db, "stashdb", "A", PATH, "f9")  # the id recorded when the mismatch was found
fi.move_by_own_data_hook = lambda sid, path, studio: (seen.append(path), {"new_path": path, "left_to_renamer": ["renamerOnUpdate"]})[1]
res = fi.keep_as_other_video(db, Stash("/data/scenes/S/Renamed.mp4"), None, "stashdb", "A")
check("moved file followed", res.get("ok") and seen == ["/data/scenes/S/Renamed.mp4"])

# 3. a real blocker is worded alone: nothing about 'no scene is known'
reset()
fi.move_by_own_data_hook = lambda sid, path, studio: {"error": "enter a title and a date for the scene in Stash first"}
res = fi.keep_as_other_video(db, Stash(), None, "stashdb", "A")
check("blocker: only its own sentence", res.get("error") == "enter a title and a date for the scene in Stash first")
check("nothing changed after a refusal", row()["status"] == "import_failed" and row()["pending_import_path"] == PATH)

# 4. Stash does not list the file at all
reset()
fi._scene_of_file = lambda c, p: None
res = fi.keep_as_other_video(db, Stash("/gone.mp4"), None, "stashdb", "A")
check("file gone from Stash: says so", res.get("error") == fi.GONE_FROM_STASH)

# 5. the organizer: with a renamer active the own-data move leaves the file alone
class Org(library_organize.Organizer):
    def __init__(self): pass
    stash = type("S", (), {"_graphql": lambda self, q, v: {"findScene": {"id": "7", "title": "T", "date": "2020-01-01", "studio": None, "performers": [], "tags": [],
                                                                         "files": [{"path": "/data/scenes/S/Now.mp4", "width": 1, "height": 1}]}}})()
    setting = staticmethod(lambda k: "")
    def renamer_guard(self): return {"error": "x", "renamers": ["renamerOnUpdate"]}
out = Org().move_by_own_data("7", "/data/scenes/Dl/old.mp4", "S")
check("organizer: renamer active -> no move, current path returned", out == {"new_path": "/data/scenes/S/Now.mp4", "left_to_renamer": ["renamerOnUpdate"]})
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
