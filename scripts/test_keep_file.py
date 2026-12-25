""""Other video, keep file" (v0.272.0): the download is a video no provider knows -- kept under the data entered in Stash, blocklisted, scene wanted again."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
TMP = tempfile.mkdtemp()
os.environ["DATA_DIR"] = TMP
import file_importer as fi, release_repo, history, library_organize  # noqa: E402
from db import Database  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

history._db = None
db = Database(os.path.join(TMP, "t.sqlite3"))
OLD = "/data/scenes/Studio A/Wanted - 2020-01-01/Wanted - 2020-01-01 WEBDL-1440p.mp4"
NEW = "/data/scenes/Studio A/Own Title - 2021-02-03/Own Title - 2021-02-03 WEBDL-1440p.mp4"
local = lambda p: TMP + p
os.makedirs(os.path.dirname(local(OLD)))
open(local(OLD), "w").write("video")

def add(sid, status, **kw):
    with db.connect() as conn:
        conn.execute("""INSERT INTO release (provider, scene_stashdb_id, entity_type, entity_stashdb_id, title, scene_created, scene_date, studio_name, status,
                        discovered_at, pending_import_path, import_error_code, grabbed_title) VALUES ('stashdb', ?, 'studio', 'e', ?, '2020-01-01T00:00:00Z', '2020-01-01',
                        'Studio A', ?, datetime('now'), ?, ?, ?)""", (sid, sid, status, kw.get("path"), kw.get("code"), kw.get("grabbed")))

add("A", "import_failed", path=OLD, code="fingerprint_mismatch", grabbed="Other.Video.1080p")
add("B", "sent_to_whisparr")
release_repo.set_review_candidate_for_scene(db, "stashdb", "B", {"title": "Other.Video.1080p"})
release_repo.set_search_result_for_scene(db, "stashdb", "A", "duplicate_download")  # the stale outcome of an earlier search

class Stash:
    title, stash_ids = "Own Title", []
    def find_scene_by_path(self, path):
        return {"id": "7", "stash_ids": self.stash_ids, "files": [{"path": OLD, "fingerprints": [{"type": "oshash", "value": "ab"}]}]}
    def other_files_with_oshash(self, *a, **k): return []
    def scan_paths(self, paths): return "1"
    def wait_for_job(self, *a, **k): pass
    def _graphql(self, query, variables):
        if "jobQueue" in query:
            return {"jobQueue": []}
        return {"findScene": {"id": "7", "title": self.title, "date": "2021-02-03", "studio": None, "performers": [], "tags": [],
                              "files": [{"path": OLD, "width": 2560, "height": 1440}]}}

settings = {"whisparr_root_folder_path": "/data", "scene_folder_format": "scenes/{Studio Title}/{Scene Title} - {Release Date}",
            "scene_naming_format": "{Scene Title} - {Release Date} {Quality Full}"}
stash = Stash()
org = library_organize.Organizer(db, stash, None, None, local, settings.get)
org.renamer_guard = lambda ignore=False: None
org._scan_then_confirm = org._watch_drift = lambda *a, **k: None
fi.move_by_own_data_hook = org.move_by_own_data
fi.duplicate_of = lambda *a: None
fi._trigger_generate = lambda *a, **k: None
row = lambda sid: release_repo.list_rows_for_scene(db, "stashdb", sid)[0]

stash.title = ""
check("without a title: refused, nothing changed", "error" in fi.keep_as_other_video(db, stash, "stashdb", "A")
      and os.path.exists(local(OLD)) and row("A")["status"] == "import_failed")
stash.title, stash.stash_ids = "Own Title", [{"stash_id": "A"}]
check("tagged with the release's own id: refused", "error" in fi.keep_as_other_video(db, stash, "stashdb", "A") and os.path.exists(local(OLD)))
stash.stash_ids = []
res = fi.keep_as_other_video(db, stash, "stashdb", "A")
check("kept: ok", res.get("ok") and res["new_path"] == NEW)
check("the file is moved after the Stash data (studio from the release)", os.path.exists(local(NEW)) and not os.path.exists(local(OLD)))
a = row("A")
check("back on the wishlist, nothing pending", a["status"] == "sent_to_whisparr" and a["pending_import_path"] is None and a["import_error_code"] is None)
check("the old search outcome is forgotten (searched again, then listed under what that finds)",
      a["last_search_result"] is None and a["last_search_at"] is None)
check("blocklisted", "Other.Video.1080p" in release_repo.get_review_rejected_titles(db, "stashdb", "A"))
check("the same release waiting for review elsewhere is removed", not row("B")["review_candidate"]
      and release_repo.get_review_rejected_titles(db, "stashdb", "B") == ["exact:Other.Video.1080p"])
check("a second click refuses", "error" in fi.keep_as_other_video(db, stash, "stashdb", "A"))
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
