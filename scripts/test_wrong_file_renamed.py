"""A failed import's file is followed by its Stash file id when a rename plugin moved it (v0.285.0): the actions find it, and "Fix wrong download"
recycles it where it is now."""
import os, sys, tempfile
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
RECORDED, NOW = "/data/scenes/Dl/raw.mp4", "/data/scenes/Studio/Renamed.mp4"
with db.connect() as c:
    c.execute("""INSERT INTO release (provider, scene_stashdb_id, entity_type, entity_stashdb_id, title, scene_created, discovered_at, status,
                 pending_import_path, import_error_code) VALUES ('stashdb','A','studio','e','T','2020-01-01','2020-01-01','import_failed',?, 'fingerprint_mismatch')""", (RECORDED,))
row = lambda: release_repo.list_rows_for_scene(db, "stashdb", "A")[0]

class Stash:
    stashdb_endpoint = theporndb_endpoint = "x"
    def __init__(self, at):
        self.at, self.destroyed = at, []
    def find_scene_by_path(self, p):
        return {"id": "7", "files": [{"id": "f9", "path": self.at}]} if p == self.at else None
    def scene_of_file_id(self, fid):
        return {"scene": {"id": "7", "files": [{"id": "f9", "path": self.at}]}, "file": {"id": "f9", "path": self.at}} if fid == "f9" else None
    def destroy_scene(self, sid, delete_file=False, delete_generated=True): self.destroyed.append(sid)

# 1. path still current: the file id is recorded
fi.failed_import_row(db, Stash(RECORDED), "stashdb", "A")
check("file id recorded when the file is found", row()["pending_import_file_id"] == "f9")
# 2. a rename plugin moved it: followed by id, row healed
r = fi.failed_import_row(db, Stash(NOW), "stashdb", "A")
check("moved file followed by its id", r["pending_import_path"] == NOW)
check("row healed in the database", row()["pending_import_path"] == NOW and row()["pending_import_file_id"] == "f9")
# 3. gone for good: the row comes back as it is (no crash)
r = fi.failed_import_row(db, Stash("/somewhere/else.mp4"), "stashdb", "A")
check("file Stash does not know under either: row unchanged", r is not None and r["pending_import_path"] in (NOW, "/somewhere/else.mp4"))
# 4. fix_wrong_download recycles the CURRENT path
release_repo.set_pending_import_file(db, "stashdb", "A", RECORDED, "f9")  # stale again
recycled = []
fi._recycle_existing_target = lambda local, mount, bin_, info=None: recycled.append(local)
fi.blocklist_download = lambda *a, **k: None
fi.known_release.record = lambda *a, **k: None
class W:
    def find_by_stash_id(self, i): return None
stash = Stash(NOW)
fi.fix_wrong_download(db, stash, W(), "stashdb", "A", "studio", "e", "/data", "/media", "/media/.bin", discard=True)
check("recycled where the file is now", recycled == ["/media/scenes/Studio/Renamed.mp4"])
check("its Stash scene dropped", stash.destroyed == ["7"])
check("row back on the wishlist, nothing pending", row()["status"] == "sent_to_whisparr" and row()["pending_import_path"] is None and row()["pending_import_file_id"] is None)
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
