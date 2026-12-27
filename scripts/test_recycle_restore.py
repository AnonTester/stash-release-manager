"""Tests (v0.274.0): the recycle bin remembers where a file came from and puts it back -- into its old Stash scene, or as a re-created one.
No network, throw-away DB.  Run:  venv/bin/python scripts/test_recycle_restore.py"""
import atexit
import shutil
import os, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import file_importer as fi, recycle_bin  # noqa: E402
from db import Database  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
MEDIA = tempfile.mkdtemp()
atexit.register(shutil.rmtree, MEDIA, True)  # test files can be large, /tmp is a RAM disk
BIN = ".recycle-bin"
to_stash = lambda p: "/data" + p[len(MEDIA):]
fi.recycle_record_hook = lambda orig, dest, info: recycle_bin.record(db, orig, dest, info)

def make(rel, text="x"):
    p = os.path.join(MEDIA, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").write(text); return p

class Stash:
    stashdb_endpoint, theporndb_endpoint = "sb", "tp"
    def __init__(self, scenes=None, by_provider=None):
        self.scenes = scenes or {}          # id -> [file dicts]
        self.by_provider, self.log, self.next = by_provider or {}, [], 100
    def scan_paths(self, paths):
        for p in paths:
            sid = str(self.next); self.next += 1
            self.scenes[sid] = [{"id": f"nf{sid}", "path": p, "fingerprints": []}]
        return "job"
    def wait_for_job(self, j, **k): pass
    def find_scene_by_path(self, p):
        for sid, fs in self.scenes.items():
            if any(f["path"] == p for f in fs): return {"id": sid, "files": fs}
    def scene_files_detail(self, sid): return list(self.scenes[sid]) if sid in self.scenes else None
    def find_scene_by_stashdb_id(self, pid, endpoint):
        sid = self.by_provider.get(pid); return {"id": sid} if sid in self.scenes else None
    def assign_file(self, scene, file):
        for sid, fs in self.scenes.items():
            for f in list(fs):
                if f["id"] == file: fs.remove(f); self.scenes[scene].append(f)
        self.log.append(("assign", scene, file)); return True
    def destroy_scene(self, sid, delete_file=False): self.scenes.pop(sid); self.log.append(("destroy_scene", sid))
    def other_files_with_oshash(self, h): return []

def recycle(rel, info):
    p = make(rel); fi._recycle_existing_target(p, MEDIA, BIN, info); return p

orig = recycle("S/T (2012).720p.mp4", {"stash_scene_id": "1", "stash_file_id": "f1", "provider": "stashdb", "provider_scene_id": "P1",
                                         "fingerprints": [("oshash", "aa")]})
rows = recycle_bin.list_records(db)
check("a recycled file is recorded and listed", len(rows) == 1 and rows[0]["name"] == "T (2012).720p.mp4" and rows[0]["provider_scene_id"] == "P1" and not os.path.exists(orig))

st = Stash(scenes={"1": [{"id": "f2", "path": "/data/S/T (2012).1080p.mp4"}]})
res = recycle_bin.restore(db, st, rows[0]["id"], to_stash)
check("restored into its old scene: file back, assigned to scene 1, the scan's scene dropped",
      res["ok"] and res["joined"] and res["scene_id"] == "1" and os.path.exists(orig) and ("assign", "1", "nf100") in st.log and ("destroy_scene", "100") in st.log)
check("... and gone from the list; restoring twice is refused", not recycle_bin.list_records(db) and "error" in recycle_bin.restore(db, st, rows[0]["id"], to_stash))

orig = recycle("S/U.mp4", {"stash_scene_id": "9", "provider": "stashdb", "provider_scene_id": "P2"})
tagged = []
st = Stash(scenes={})
res = recycle_bin.restore(db, st, recycle_bin.list_records(db)[0]["id"], to_stash, tag=lambda *a: tagged.append(a))
check("its scene is gone: the scan's scene stays and is tagged with the provider's scene", res["ok"] and not res["joined"] and tagged == [("/data/S/U.mp4", "P2", "stashdb")] and ("assign", "9", "nf100") not in st.log)

orig = recycle("S/V.mp4", {"stash_scene_id": "9", "provider": "stashdb", "provider_scene_id": "P3"})
st = Stash(scenes={"5": [{"id": "f9", "path": "/data/S/V other.mp4"}]}, by_provider={"P3": "5"})
res = recycle_bin.restore(db, st, recycle_bin.list_records(db)[0]["id"], to_stash)
check("scene id gone but the provider's scene id still finds the scene: joined there", res["joined"] and res["scene_id"] == "5")

orig = recycle("S/W.mp4", {})
make("S/W.mp4", "new file in the old place")
st = Stash()
res = recycle_bin.restore(db, st, recycle_bin.list_records(db)[0]["id"], to_stash)
check("the old place is taken: the file comes back under a free name, the other file is untouched",
      res["ok"] and res["path"].endswith("W (restored).mp4") and open(os.path.join(MEDIA, "S/W.mp4")).read() == "new file in the old place")

orig = recycle("S/X.mp4", {"stash_scene_id": "1"})
st = Stash(scenes={"1": [{"id": "fz", "path": "/data/S/other.mp4"}]})
class Busy(Stash):
    def scan_paths(self, paths):
        sid = str(self.next); self.next += 1
        self.scenes[sid] = [{"id": f"nf{sid}", "path": paths[0], "fingerprints": []}, {"id": "other", "path": "/data/S/more.mp4"}]
        return "job"
st = Busy(scenes={"1": [{"id": "fz", "path": "/data/S/other.mp4"}]})
recycle_bin.restore(db, st, recycle_bin.list_records(db)[0]["id"], to_stash)
check("the scan's scene holds other files too: it is NOT dropped", ("destroy_scene", "100") not in st.log and ("assign", "1", "nf100") in st.log)

# cleanup removes the record together with the file
old = recycle("S/Y.mp4", {})
rec = recycle_bin.list_records(db)[0]
binfile = [os.path.join(d, f) for d, _x, fs in os.walk(os.path.join(MEDIA, BIN)) for f in fs if f.startswith("Y.mp4")][0]
res = recycle_bin.cleanup_recycle_bin(MEDIA, BIN, -1, db=db)  # (a negative age: everything in the bin is old enough)
check("cleanup deletes the old file and its record", binfile in res["deleted"] and not any(r["name"] == "Y.mp4" for r in recycle_bin.list_records(db)))
with db.connect() as c: left = c.execute("SELECT COUNT(*) n FROM recycled_file WHERE recycled_path = ?", (binfile,)).fetchone()["n"]
check("... no row left", left == 0)

print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
