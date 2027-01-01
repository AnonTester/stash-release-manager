"""Tests (v0.305.0): Library > Convert on the sidecar itself (setting `convert_target`), separate from where the downloads are encoded.
Run: venv/bin/python scripts/test_convert_local.py"""
import atexit
import shutil
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
TMP = tempfile.mkdtemp()
atexit.register(shutil.rmtree, TMP, True)
os.environ["DATA_DIR"] = TMP
import convert
import encode_queue
import history
from db import Database
from routers import convert_api, encode_worker, settings

FAILS = []
def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

history._db = None
db = Database(os.path.join(TMP, "t.sqlite3"))
settings._db = db
def setting(key, value):
    with db.connect() as conn:
        conn.execute("INSERT OR REPLACE INTO setting (key, value) VALUES (?, ?)", (key, value))
src = os.path.join(TMP, "a.avi"); open(src, "w").write("x")
convert_api.init_convert_router(db, lambda: None, lambda p: p, lambda p: None)
encode_worker.init_encode_worker_router(db)
finished = []
convert_api.finish_row = lambda row: finished.append(row["id"])

def add(path):
    with db.connect() as conn:
        return conn.execute("INSERT INTO convert_candidate (scene_id, file_id, file_path, scene_title, container, video_codec, mode, status, duration) "
                            "VALUES ('1', ?, ?, 'T', 'avi', 'mpeg4', 'reencode', 'wanted', 10)", (path, path)).lastrowid
def row(i):
    with db.connect() as conn:
        return dict(conn.execute("SELECT * FROM convert_candidate WHERE id = ?", (i,)).fetchone())

a = add(src)
convert.queue(db, [a])
transcode = convert.transcode
transcode.probe = lambda p: {"width": 640, "height": 352, "duration": 10.0}
def good(s, d, mode, progress=None, info=None, **_k):
    progress(50, 2.0, 5); open(d, "w").write("y"); return {"ok": True}
transcode.convert = good

check("default: Convert belongs to an encode worker, the sidecar leaves it", convert_api.target() == "worker" and convert_api.local_step() is False and row(a)["status"] == "queued")
setting("convert_target", "nas")
check("set to this sidecar: a worker is not offered the job, even when downloads go to a worker",
      (setting("encode_target", "worker"), encode_worker.next_job("w1")["job"])[1] is None and row(a)["status"] == "queued")
encode_queue.add(db, "stashdb", "d1", src, {"width": 3840, "height": 2160})
setting("encode_target", "nas")
check("a waiting download goes first", convert_api.local_step() is False and row(a)["status"] == "queued")
setting("encode_target", "worker")
check("a download that belongs to a worker does not hold Convert up", convert_api.local_step() is True)
import time; time.sleep(0.2)
check("converted: handed to the check and swap step", row(a)["status"] == "verifying" and finished == [a])
encode_queue.clear()

b = add(os.path.join(TMP, "b.avi")); open(os.path.join(TMP, "b.avi"), "w").write("x")
convert.queue(db, [b])
def cancelled(s, d, mode, progress=None, info=None, **_k):
    open(d, "w").write("half")
    convert.cancel(db, [b])
    try:
        progress(10, 1.0, 9)
    except transcode.StopEncode:
        return {"ok": False, "error": "stopped"}
    return {"ok": True}
transcode.convert = cancelled
convert_api.local_step()
check("cancel stops the encode, removes the half file and leaves the row wanted", row(b)["status"] == "wanted" and not os.path.exists(os.path.join(TMP, "b.mp4")))

convert.queue(db, [b])
def crash(*a_, **k): raise RuntimeError("boom")
transcode.convert = crash
convert_api.local_step()
check("a crash marks the row failed", row(b)["status"] == "failed" and "boom" in row(b)["error"])

convert.queue(db, [b])
convert.claim_next(db, convert.LOCAL_WORKER, lambda p: p)
with db.connect() as conn:
    conn.execute("UPDATE convert_candidate SET beat_at = 1 WHERE id = ?", (b,))
convert.claim_next(db, "w1", lambda p: p)
check("the sidecar's own job does not expire while it is silent", row(b)["worker"] == convert.LOCAL_WORKER and row(b)["status"] == "running")
check("after a restart it is queued again", convert.requeue_local(db) == 1 and row(b)["status"] == "queued")
setting("convert_target", "worker")
job = encode_worker.next_job("w1")["job"]
check("set back to a worker: the worker gets it", job is not None and job["job_id"] == b)

# ---- the master switch
import file_importer
setting("encoder_enabled", "false")
check("off: Convert has no target and a worker gets nothing", convert_api.target() == "off" and encode_worker.next_job("w1")["job"] is None)
encode_queue.clear()
encode_queue.add(db, "stashdb", "d2", src, {"width": 3840, "height": 2160})
check("off: a waiting download encode is dropped and the download goes on as it is",
      file_importer._maybe_reencode(db, "stashdb", "d2", src) is None and encode_queue.get("stashdb", "d2") is None)

print("\nFAILED:" if FAILS else "\nall ok", FAILS if FAILS else "")
sys.exit(1 if FAILS else 0)
