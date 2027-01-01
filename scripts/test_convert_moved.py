"""Tests (v0.327.1): a file that was moved after the Convert list was made is found again by its file id.
Run: venv/bin/python scripts/test_convert_moved.py"""
import atexit
import os
import shutil
import sys
import tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
TMP = tempfile.mkdtemp()
atexit.register(shutil.rmtree, TMP, True)
os.environ["DATA_DIR"] = TMP
import convert
import history
from db import Database

FAILS = []
def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

history._db = None
LIB = os.path.join(TMP, "lib")
os.makedirs(LIB + "/new")
to_local = lambda p: LIB + p[len("/data"):]
GONE = "pc: /media/old/a.avi is not visible on this machine (set the folder ...)"

def f(id, path, v="mpeg4", fmt="avi"):
    return {"id": id, "path": path, "format": fmt, "video_codec": v, "audio_codec": "mp3", "width": 640, "height": 480, "size": 1, "duration": 10.0, "bit_rate": 1}

class Stash:
    def __init__(self, scenes): self.scenes, self.asked, self.down = scenes, 0, False
    def _graphql(self, q, v): return {"findScenes": {"scenes": [{"id": i, "title": "T" + i, "files": fs} for i, fs in self.scenes.items()]}}
    def scene_files(self, sid):
        self.asked += 1
        if self.down: raise OSError("down")
        return self.scenes.get(str(sid))

def setup(name, rows):
    db = Database(os.path.join(TMP, name + ".sqlite3"))
    with db.connect() as conn:
        for i, (scene, file_id, path, status, error) in enumerate(rows, 1):
            conn.execute("INSERT INTO convert_candidate (id, scene_id, file_id, file_path, scene_title, mode, status, error, queued_at) VALUES (?, ?, ?, ?, 'x', 'reencode', ?, ?, ?)",
                         (i, scene, file_id, path, status, error, f"2026-01-01 00:00:0{i}"))
    return db

def row(db, i):
    with db.connect() as conn:
        r = conn.execute("SELECT * FROM convert_candidate WHERE id = ?", (i,)).fetchone()
    return dict(r) if r else None

# ---- taking a job
for name in ("a.avi", "still.avi"):
    open(f"{LIB}/new/{name}", "w").close()
st = Stash({"1": [f("f1", "/data/new/a.avi")], "2": [f("other", "/data/new/b.mp4", "h264", "mp4")], "4": [f("f4", "/data/new/still.avi")]})
db = setup("claim", [("1", "f1", "/data/old/a.avi", "queued", None), ("2", "f2", "/data/old/b.avi", "queued", None),
                     ("3", "f3", "/data/old/c.avi", "queued", None), ("4", "f4", "/data/new/still.avi", "queued", None)])
job = convert.claim_next(db, "pc", to_local, stash_client=st)
check("a moved file: the worker gets the place where it is now", job["job_id"] == 1 and job["source"] == LIB + "/new/a.avi" and job["dest"] == LIB + "/new/a.mp4")
check("the row carries the new path and runs", row(db, 1)["file_path"] == "/data/new/a.avi" and row(db, 1)["status"] == "running")
job = convert.claim_next(db, "pc", to_local, stash_client=st)
check("a file gone from its scene: failed with the reason", row(db, 2)["status"] == "failed" and "no longer has this file" in row(db, 2)["error"])
check("a scene that is gone: failed with the reason", row(db, 3)["status"] == "failed" and "no longer in Stash" in row(db, 3)["error"])
check("the next file is taken instead, and Stash is not asked about a file that is where it was", job["job_id"] == 4 and st.asked == 3)
check("nothing left", convert.claim_next(db, "pc", to_local, stash_client=st) is None)
st.down = True
db = setup("down", [("1", "f1", "/data/old/a.avi", "queued", None)])
check("Stash not reachable: the noted path is used", convert.claim_next(db, "pc", to_local, stash_client=st)["source"] == LIB + "/old/a.avi")

# ---- Find candidates
st = Stash({"1": [f("f1", "/data/new/a.avi")], "2": [f("other", "/data/new/b.mp4", "h264", "mp4")], "9": [f("f5", "/data/new/e.avi")],
            "6": [f("f6", "/data/new/d.avi")], "7": [f("f7", "/data/old/g.avi")], "8": [f("f8", "/data/new/h.avi")]})
db = setup("refresh", [("1", "f1", "/data/old/a.avi", "failed", GONE), ("2", "f2", "/data/old/b.avi", "failed", GONE), ("5", "f5", "/data/old/e.avi", "failed", GONE),
                       ("6", "f6", "/data/old/d.avi", "dismissed", None), ("7", "f7", "/data/old/g.avi", "running", None),
                       ("8", "f8", "/data/old/h.avi", "failed", "pc: not repaired: only 1 of 2 s")])
r = convert.refresh(db, st)
check("a moved file that failed as 'not visible' is offered again", row(db, 1)["status"] == "wanted" and row(db, 1)["file_path"] == "/data/new/a.avi" and row(db, 1)["error"] is None)
check("a failed file Stash no longer has leaves the list", row(db, 2) is None and r["removed"] == 1)
check("a file that belongs to another scene now: the row follows", row(db, 3)["scene_id"] == "9" and row(db, 3)["status"] == "wanted")
check("a dismissed file stays dismissed after a move", row(db, 4)["status"] == "dismissed" and row(db, 4)["file_path"] == "/data/new/d.avi")
check("a running job is left alone", row(db, 5)["status"] == "running" and row(db, 5)["file_path"] == "/data/old/g.avi")
check("another failure stays failed, with the new path", row(db, 6)["status"] == "failed" and row(db, 6)["file_path"] == "/data/new/h.avi")
check("the moves are counted, nothing is listed twice", r["moved"] == 4 and r["added"] == 0)

db = setup("double", [("1", "f1", "/data/old/a.avi", "failed", GONE), ("1", "f1", "/data/new/a.avi", "wanted", None)])
convert.refresh(db, st)
with db.connect() as conn:
    left = [dict(x) for x in conn.execute("SELECT * FROM convert_candidate WHERE scene_id = '1'")]
check("old and new place both listed: one entry stays", len(left) == 1 and left[0]["file_path"] == "/data/new/a.avi" and left[0]["status"] == "wanted")

db = setup("empty", [("1", "f1", "/data/new/a.avi", "failed", "pc: broken")])
convert.refresh(db, Stash({}))
check("an empty answer from Stash deletes no failed row", row(db, 1) is not None)

print("\nALL OK" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
