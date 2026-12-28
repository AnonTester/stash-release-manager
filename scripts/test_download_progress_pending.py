"""Test (v0.294.1, AnonTester 0.286.1): a download that is in the library but still waits for Stash's scan / the verification is listed as
"verifying" by /releases/download-progress. The answer used to fail with NameError ("verification" was not imported) for as long as such a
download waited, and with it the live progress of every other download.  No network.
Run:  venv/bin/python scripts/test_download_progress_pending.py"""
import os, shutil, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
TMP = tempfile.mkdtemp()
os.environ["DATA_DIR"] = TMP
from routers import releases  # noqa: E402
import release_repo, verification  # noqa: E402
from db import Database  # noqa: E402

releases._db = Database(os.path.join(TMP, "t.sqlite3"))

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

row = {"scene_stashdb_id": "scene-1", "provider": "stashdb", "pending_import_at": 1700000000, "pending_import_path": "/library/some/file.mp4"}
release_repo.list_pending_sidecar_verifications = lambda db: [row]
release_repo.list_grabbed_awaiting_import = lambda db: []

try:
    out = releases.download_progress()
except Exception as e:  # noqa: BLE001
    out = e
check("the answer is built (no NameError)", isinstance(out, dict))
check("the waiting download is 'verifying' with its start time", isinstance(out, dict) and out.get("scene-1", {}).get("phase") == "verifying"
      and out["scene-1"].get("since") == 1700000000)
check("no reason known yet: reason is None", isinstance(out, dict) and out["scene-1"].get("reason") is None)
verification.wait_reasons["/library/some/file.mp4"] = "Stash has not scanned the file yet"
out = releases.download_progress()
check("a known reason is passed on", out["scene-1"]["reason"] == "Stash has not scanned the file yet")
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if fails else 0)
