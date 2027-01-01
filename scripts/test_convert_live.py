"""Tests (v0.328.0): what Convert tells open pages while a file is converted (events "convert"), and the steps transcode.convert() reports.
Run: venv/bin/python scripts/test_convert_live.py"""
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
import events
import history
import transcode
from db import Database

FAILS = []
def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

history._db = None
sent = []
events.publish = lambda kind, **data: sent.append({"type": kind, **data})
def taken():
    out = [e for e in sent if e["type"] == "convert"]
    sent.clear()
    return out

db = Database(os.path.join(TMP, "t.sqlite3"))
with db.connect() as conn:
    for i in (1, 2):
        conn.execute("INSERT INTO convert_candidate (id, scene_id, file_path, scene_title, mode, status, queued_at) VALUES (?, ?, ?, 'x', 'reencode', 'queued', ?)",
                     (i, str(i), f"/data/{i}.avi", f"2026-01-01 00:00:0{i}"))
row = lambda i: next((r for r in convert.rows(db) if r["id"] == i), None)
to_local = lambda p: TMP + p

job = convert.claim_next(db, "pc", to_local)
check("taking a job tells the pages to read the list again", {"type": "convert", "changed": True} in taken())
convert.progress(db, 1, "pc", 42, 35.4, 95, "encode")
last = taken()[-1]
check("a progress report carries the numbers and the step", last["id"] == 1 and last["percentage"] == 42 and last["seconds_left"] == 95 and last["phase"]["step"] == "encode" and last["worker"] == "pc")
check("the list carries the step of a running file", row(1)["phase"]["step"] == "encode")
convert.progress(db, 1, "pc", 43, 35.4, 90)
check("a worker that names no step keeps the last one", taken()[-1]["phase"]["step"] == "encode")
convert.progress(db, 1, "pc", 43, 35.4, 90, "<b>nonsense</b>")
check("an unknown step is not taken over", taken()[-1]["phase"]["step"] == "encode")
check("a worker without the job tells nobody anything", convert.progress(db, 1, "other", 5, 1, 1, "check") is False and taken() == [])
convert.worker_done(db, 1, "pc", False, "broken", lambda r: None)
check("the end of a job: read the list again, the step is gone", taken() == [{"type": "convert", "changed": True}] and not row(1).get("phase"))
convert.set_phase(1, "Stash scans the converted file", 10)
convert.set_phase(1, "Stash scans the converted file", 10)
check("the finishing steps are told once per change", len(taken()) == 1)
convert.clear_phase(1)

# ---- the steps of transcode.convert()
steps = []
results = iter(["Invalid data found", None])
transcode._run = lambda *a, **k: next(results)
transcode.verify_convert = lambda dst, info: None
transcode.sound_problem = lambda path, info: None
transcode.probe = lambda p, timeout=60: {"width": 1, "height": 1, "duration": 1, "vcodec": "h264", "acodec": "mp3"}
res = transcode.convert("/a.avi", TMP + "/a.mp4", "reencode", on_step=steps.append)
check("first try, reading the sound, repair, check", res["ok"] and steps == ["encode", "source", "audio", "check"])
check("every step is a known one", set(steps) <= set(transcode.CONVERT_STEPS))
results = iter([None])
check("without on_step it works as before", transcode.convert("/a.avi", TMP + "/a.mp4", "reencode")["ok"])

print("\nALL OK" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
