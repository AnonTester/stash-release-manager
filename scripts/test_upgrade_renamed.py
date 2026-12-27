"""Tests (v0.273.4): an upgrade whose files a rename plugin moves between the scan and the merge. The old file is found by its Stash file id (not
by the path recorded before), goes to the recycle bin from where it is now, its Stash entry is dropped, and nothing is claimed that did not happen.
No network, throw-away DB.  Run:  venv/bin/python scripts/test_upgrade_renamed.py"""
import atexit
import shutil
import json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import history, upgrades  # noqa: E402
from db import Database  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
history.init(db)
LOCAL = tempfile.mkdtemp()
atexit.register(shutil.rmtree, LOCAL, True)  # test files can be large, /tmp is a RAM disk
OLD, NEW = "/data/scenes/S/T (2012-09-24).720p.mp4", "/data/scenes/S/T/T - WEBDL-1080p.mp4"
OLD2, NEW2 = "/data/scenes/S/T (2012-09-24).720p.2.mp4", "/data/scenes/S/T (2012-09-24).1080p.mp4"
def touch(p):
    os.makedirs(os.path.dirname(LOCAL + p), exist_ok=True); open(LOCAL + p, "w").close()
def rename(a, b):
    os.makedirs(os.path.dirname(LOCAL + b), exist_ok=True); os.rename(LOCAL + a, LOCAL + b)

class Stash:
    """Scene 1 holds the old file, scene 2 the fresh one. A merge moves both files into scene 1 and the rename plugin renames both on disk."""
    stashdb_endpoint = theporndb_endpoint = "x"
    def __init__(self, rename_on_merge=True, old_on_disk=True, new_known=True):
        self.files = {"1": [{"id": "f1", "path": OLD, "size": 100, "fingerprints": [("oshash", "aa")]}],
                      "2": [{"id": "f2", "path": NEW, "size": 900, "fingerprints": []}]}
        self.rename, self.log, self.new_known = rename_on_merge, [], new_known
        touch(NEW)
        if old_on_disk: touch(OLD)
    def find_scene_by_path(self, p):
        for sid, fs in self.files.items():
            if any(f["path"] == p for f in fs) and (p != NEW or self.new_known): return {"id": sid, "files": [dict(f) for f in fs]}
        return None
    def scene_files_detail(self, sid): return [dict(f) for f in self.files[sid]] if sid in self.files else None
    def merge_scene_into(self, src, dst):
        self.files[dst] += self.files.pop(src)
        self.log.append(("merge", src, dst))
        if self.rename:
            for f in self.files[dst]:
                if f["id"] == "f1": rename(OLD, OLD2) if os.path.exists(LOCAL + OLD) else None; f["path"] = OLD2
                if f["id"] == "f2": rename(NEW, NEW2); f["path"] = NEW2
    def set_primary_file(self, s, f): self.log.append(("primary", s, f))
    def destroy_files(self, ids):
        self.log.append(("destroy", tuple(ids)))
        self.files["1"] = [f for f in self.files["1"] if f["id"] not in ids]; return True
    def clean_paths(self, p): self.log.append(("clean",))

def fresh(stash_kwargs):
    with db.connect() as c:
        for t in ("release", "upgrade_candidate"): c.execute(f"DELETE FROM {t}")
        c.execute("""INSERT INTO release (provider, scene_stashdb_id, entity_type, entity_stashdb_id, title, scene_created, discovered_at, status, upgrade_of)
                     VALUES ('stashdb','A','studio','upgrade:1','T','2020-01-01','2020-01-01','sent_to_whisparr',?)""", (OLD,))
        c.execute("INSERT INTO upgrade_candidate (scene_id, file_path, provider, provider_scene_id, reason, status) VALUES ('1',?,'stashdb','A','duration','grabbed')", (OLD,))
    for root, _d, fs in os.walk(LOCAL):
        for f in fs: os.remove(os.path.join(root, f))
    return Stash(**stash_kwargs)

recycled, after = [], []
def recycle(local, info=None): recycled.append((local[len(LOCAL):], info)); os.remove(local)
def run(stash):
    recycled.clear(); after.clear()
    return upgrades.on_upgrade_imported(db, stash, lambda p: LOCAL + p, recycle, "stashdb", "A", NEW, True, after_import=lambda t, p: after.append((t, p)))
def cand():
    with db.connect() as c: return dict(c.execute("SELECT * FROM upgrade_candidate").fetchone())
def last_history():
    with db.connect() as c: return [dict(r) for r in c.execute("SELECT level, message FROM history ORDER BY rowid")]

s = fresh({})
target = run(s)
check("merged into the old scene", target == "1" and ("merge", "2", "1") in s.log)
check("the old file went to the recycle bin from where it is NOW", [r[0] for r in recycled] == [OLD2])
info = recycled[0][1]
check("... with what the bin needs to put it back (scene, file id, provider id, hashes)",
      info["stash_scene_id"] == "1" and info["stash_file_id"] == "f1" and info["provider_scene_id"] == "A" and ("oshash", "aa") in info["fingerprints"])
check("the new file is primary before the old entry is dropped", s.log.index(("primary", "1", "f2")) < s.log.index(("destroy", ("f1",))))
check("the entry of the old file is gone from the scene (no clean needed)", [f["id"] for f in s.files["1"]] == ["f2"] and ("clean",) not in s.log)
check("the follow-up steps get the NEW file's current path", after == [("1", NEW2)])
check("candidate done, recorded with the current paths", cand()["status"] == "done" and json.loads(cand()["detail"])["new_path"] == NEW2 and json.loads(cand()["detail"])["recycled"] == [OLD2])
check("history says the old file is in the recycle bin", any("recycle bin" in h["message"] and h["level"] == "info" for h in last_history()))

s = fresh({"rename_on_merge": False})
run(s)
check("no rename: the same, by the recorded path", [r[0] for r in recycled] == [OLD] and after == [("1", NEW)])

s = fresh({"old_on_disk": False})
with db.connect() as c: c.execute("DELETE FROM history")
run(s)
check("old file really gone from disk: nothing recycled, no false claim, the dead entry is dropped anyway",
      not recycled and ("destroy", ("f1",)) in s.log and not any("old file in the recycle bin" in h["message"] for h in last_history())
      and any(h["level"] == "warning" for h in last_history()))

s = fresh({"new_known": False})
res = run(s)
check("new file not in Stash under its path: the old file is NOT retired, candidate waits for review",
      not recycled and ("merge", "2", "1") not in s.log and cand()["status"] == "review")

print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
