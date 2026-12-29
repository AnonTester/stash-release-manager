"""Test (v0.250.6, extended v0.297.1): the safety net of the import for a moved file Stash does not list at its path.
  - a file Stash never scanned (scan job lost in a Stash restart) gets ONE new scan job from the retry run, at once;
  - no scan while Stash's queue still has one waiting/running (the file's own scan is most likely queued behind others), unless the
    file has waited more than an hour;
  - a file another plugin moved is followed by its Stash file id, not scanned again;
  - a file Stash still does not list after two scans is reported (Queue line + History) and not scanned again.
Run:  venv/bin/python scripts/test_rescan_lost_scan.py"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

import file_importer as fi  # noqa: E402
import release_repo  # noqa: E402
import verification  # noqa: E402
from db import Database  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
HISTORY = []
fi.history.scene = lambda *a, **k: HISTORY.append((a, k))

ADDED = set()

def add_pending(sid, path):
    if sid not in ADDED:
        ADDED.add(sid)
        with db.connect() as conn:
            release_repo.insert_release(db, conn, {"id": sid, "title": sid, "date": "2026-01-01", "created": "2026-01-01", "performers": []},
                                        "stashdb", "studio", "e1", status="sent_to_whisparr")
    release_repo.set_pending_import_path_for_scene(db, "stashdb", sid, path)

def waited(sid, seconds):
    with db.connect() as conn:
        conn.execute("UPDATE release SET pending_import_at = ? WHERE scene_stashdb_id = ?", (int(time.time()) - seconds, sid))

class Stash:
    def __init__(self, known=(), busy=False, moved=None):
        self.scans, self.known, self.busy, self.moved = [], set(known), busy, moved or {}
    def find_scene_by_path(self, path):
        return {"id": "1", "files": [{"id": "9", "path": path}]} if path in self.known else None
    def scan_paths(self, paths): self.scans.append(list(paths)); return "77"
    def scan_jobs_active(self): return self.busy
    def scene_of_file_id(self, file_id):  # a file a rename plugin moved: {file id: new path}
        new = self.moved.get(str(file_id))
        return {"scene": self.find_scene_by_path(new), "file": {"id": str(file_id), "path": new}} if new else None

fi._provider_client = lambda provider, stashdb, getter: stashdb
fi._finalize_verification = lambda *a: None  # still not verifiable

def fresh():
    with db.connect() as conn:  # no pending file of an earlier case
        conn.execute("UPDATE release SET pending_import_path = NULL, pending_import_file_id = NULL, pending_import_at = NULL")
    fi._rescan_last.clear()
    fi._rescan_count.clear()
    verification.wait_reasons.clear()
    HISTORY.clear()

# --- the original behaviour: a file Stash does not know gets one scan; a known one does not; 20 minutes between scans
fresh()
PATHS = {"a": "/data/scenes/x/a.mp4", "b": "/data/scenes/x/b.mp4"}
for sid, path in PATHS.items():
    add_pending(sid, path)
st = Stash(known={PATHS["b"]})  # b is in Stash (verification just not ready), a is not
fi.retry_pending_verifications(db, st, None)
check("one scan job, only for the unknown file", st.scans == [[PATHS["a"]]])
fi.retry_pending_verifications(db, st, None)
check("not stacked again within 20 minutes", len(st.scans) == 1)
fi._rescan_last[PATHS["a"]] -= 21 * 60
fi.retry_pending_verifications(db, st, None)
check("scanned again after 20 minutes", len(st.scans) == 2)
check("pending path kept", len(release_repo.list_pending_sidecar_verifications(db)) == 2)

# --- a scan is waiting/running in Stash's queue: the file's own scan is most likely one of them
fresh()
add_pending("q", "/data/scenes/x/q.mp4")
st = Stash(busy=True)
fi.retry_pending_verifications(db, st, None)
check("no scan while Stash's queue has one", st.scans == [])
st.busy = False
fi.retry_pending_verifications(db, st, None)
check("scan at once when the queue has none (lost or failed)", st.scans == [["/data/scenes/x/q.mp4"]])

fresh()
add_pending("q", "/data/scenes/x/q.mp4")
waited("q", 61 * 60)
st = Stash(busy=True)
fi.retry_pending_verifications(db, st, None)
check("scan although the queue has one when the file waited over an hour", st.scans == [["/data/scenes/x/q.mp4"]])

fresh()
add_pending("q", "/data/scenes/x/q.mp4")
waited("q", 5)
class NoQueue(Stash):
    def scan_jobs_active(self): raise RuntimeError("Stash did not answer")
st = NoQueue()
fi.retry_pending_verifications(db, st, None)
check("Stash's queue unreadable: acts as before (scan)", st.scans == [["/data/scenes/x/q.mp4"]])

# --- a rename plugin moved the file: followed by its Stash file id, verified at the new place, no scan
fresh()
add_pending("m", "/data/scenes/x/m-old.mp4")
release_repo.set_pending_import_file(db, "stashdb", "m", "/data/scenes/x/m-old.mp4", "42")
NEW = "/data/scenes/Studio/m-new.mp4"
def finalize(db_, stash_, client, provider, stash_id, path):
    if stash_id == "m" and path == NEW:
        release_repo.set_pending_import_path_for_scene(db_, provider, stash_id, None)
        return {"stash_id": stash_id, "status": "imported", "path": path}
    return None
fi._finalize_verification = finalize
st = Stash(known={NEW}, moved={"42": NEW})
result = fi.retry_pending_verifications(db, st, None)
check("moved file: verified at its new path", [r["path"] for r in result["imported"]] == [NEW])
check("moved file: no scan", st.scans == [])
check("moved file: the move is in History", any("moved by another plugin" in a[0][2] for a in HISTORY if len(a[0]) > 2))
fi._finalize_verification = lambda *a: None

# --- a file Stash never lists: two scans, then it is reported and left alone
fresh()
add_pending("g", "/data/scenes/x/g.mp4")
G = "/data/scenes/x/g.mp4"
st = Stash()
fi.retry_pending_verifications(db, st, None)
fi._rescan_last[G] -= 21 * 60
fi.retry_pending_verifications(db, st, None)
check("two scans for a file Stash does not list", st.scans == [[G], [G]])
check("not reported before the second scan has had its chance", G not in verification.wait_reasons)
fi._rescan_last[G] -= 21 * 60
fi.retry_pending_verifications(db, st, None)
check("no third scan", len(st.scans) == 2)
check("reported in the Queue's verifying line", "does not list the file" in verification.wait_reasons.get(G, ""))
check("reported in History", sum(1 for a in HISTORY if a[0][0] == "warning") == 1)
check("pending path kept", any(r["pending_import_path"] == G for r in release_repo.list_pending_sidecar_verifications(db)))

sys.exit(1 if FAILS else 0)
