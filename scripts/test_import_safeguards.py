"""Tests (v0.273.4 / v0.274.0): the post-import Generate also fills a missing phash; "Run file import now" runs in the background and a second
click is told so; finish_replacements() retires an old file a finished upgrade left behind.  No network.
Run:  venv/bin/python scripts/test_import_safeguards.py"""
import atexit
import shutil
import json, os, sys, tempfile, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import history, upgrades  # noqa: E402
from db import Database  # noqa: E402
import stash_client  # noqa: E402
from routers import file_import as router  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)

sent = []
c = stash_client.StashClient.__new__(stash_client.StashClient)
c._graphql = lambda q, v=None: (sent.append(v), {"metadataGenerate": "7"})[1]
c.generate_metadata_for_scenes([5])
inp = sent[0]["input"]
check("Generate asks for the missing phashes, without overwriting", inp.get("phashes") is True and not inp.get("overwrite") and inp["sceneIDs"] == ["5"])

gate, calls = threading.Event(), []
def slow_import():
    calls.append(1); gate.wait(5); return {"checked": 2, "imported": [], "import_failed": []}
router.init_file_import_router(slow_import)
first = router.run_now()
time.sleep(0.2)
second = router.run_now()
check("the run starts in the background and answers at once", first == {"started": True, "running": True})
check("a second click while it runs is told so, and starts nothing", second == {"started": False, "running": True} and len(calls) == 1)
check("status says it is running", router.status()["running"] is True)
gate.set(); time.sleep(0.4)
st = router.status()
check("afterwards: not running, the result is kept for the page that loads next", st["running"] is False and st["last_result"]["checked"] == 2)

busy = {"v": True}
router.init_file_import_router(lambda: {"skipped": True}, is_running=lambda: busy["v"])
check("a run of the schedule counts as running too", router.run_now() == {"started": False, "running": True})
busy["v"] = False

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3")); history.init(db)
LOCAL = tempfile.mkdtemp()
atexit.register(shutil.rmtree, LOCAL, True)  # test files can be large, /tmp is a RAM disk
OLD2, NEW2 = "/data/S/T.720p.2.mp4", "/data/S/T.1080p.mp4"
os.makedirs(LOCAL + "/data/S")
import file_identity
OLD_DATA = os.urandom(200 * 1024)  # real bytes: a file is confirmed by its size and hash
with open(LOCAL + OLD2, "wb") as _f: _f.write(OLD_DATA)
OLD_HASH = file_identity.oshash(LOCAL + OLD2)
with db.connect() as conn:
    conn.execute("""INSERT INTO upgrade_candidate (scene_id, file_path, scene_title, provider, provider_scene_id, reason, status, cur_size, detail, file_id)
                    VALUES ('1','/data/S/T.720p.mp4','T','stashdb','A','duration','done',?,?,'f1')""", (len(OLD_DATA), json.dumps({"scene_id": "1", "new_path": NEW2})))
class S:
    def __init__(self): self.log = []; self.files = [{"id": "f1", "path": OLD2, "size": len(OLD_DATA), "fingerprints": [("oshash", OLD_HASH)]}, {"id": "f2", "path": NEW2, "size": 900, "fingerprints": []}]
    def scene_files_detail(self, sid): return list(self.files)
    def set_primary_file(self, s_, f): self.log.append(("primary", f))
    def destroy_files(self, ids): self.log.append(("destroy", tuple(ids))); self.files = [f for f in self.files if f["id"] not in ids]; return True
moved = []
s = S()
res = upgrades.finish_replacements(db, s, lambda p: LOCAL + p, lambda local, info=None: (moved.append(local[len(LOCAL):]), os.remove(local)))
check("the leftover old file is found by its recorded Stash file id and hash, moved to the bin, its entry dropped", moved == [OLD2] and s.log == [("primary", "f2"), ("destroy", ("f1",))] and res["retired"][0]["recycled"])
res = upgrades.finish_replacements(db, s, lambda p: LOCAL + p, lambda *a, **k: moved.append("again"))
check("a second run finds nothing to do", not res["retired"] and moved == [OLD2])

print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
