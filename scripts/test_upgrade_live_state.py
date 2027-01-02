"""Tests (v0.339.1): the Upgrade wanted list flags what is true now: `in_pipeline` (a download for the scene runs at this moment, not what an old search wrote
down) and `scene_gone` (Stash has no scene with that id any more). No network, throw-away DB.  Run: venv/bin/python scripts/test_upgrade_live_state.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import history  # noqa: E402
from db import Database  # noqa: E402
from routers import maintenance as m  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
history.init(db)
with db.connect() as c:
    for sid, status, job in (("s-run", "sent_to_whisparr", "job1"), ("s-done", "imported", "job2"), ("s-wish", "sent_to_whisparr", None)):
        c.execute("INSERT INTO release (provider, scene_stashdb_id, entity_type, entity_stashdb_id, title, scene_created, status, download_job_id) VALUES ('stashdb', ?, 'studio', 'e', 't', '2026-01-01', ?, ?)",
                  (sid, status, job))

class Stash:
    down = False
    def existing_scene_ids(self, ids):
        if self.down: raise RuntimeError("Stash is down")
        return {"1", "2"} & {str(i) for i in ids}
stash = Stash()
m._db, m._get_stash_client = db, lambda: stash
rows = lambda: [{"status": "wanted", "provider": "stashdb", "provider_scene_id": p, "scene_id": s} for p, s in
                (("s-run", "1"), ("s-done", "2"), ("s-wish", "3"))] + [{"status": "done", "provider": "stashdb", "provider_scene_id": "x", "scene_id": "99"}]

r = rows(); m._add_live_state(r)
check("a running download is in the pipeline; an imported one and a wishlist row without a job are not", [x.get("in_pipeline") for x in r[:3]] == [True, False, False])
check("a scene Stash does not have is flagged, the others are not", [x.get("scene_gone") for x in r[:3]] == [False, False, True])
check("finished entries are not touched", "in_pipeline" not in r[3] and "scene_gone" not in r[3])
stash.down = True
r = rows(); m._add_live_state(r)
check("Stash down: nothing is flagged gone (the pipeline state is still known)", all("scene_gone" not in x for x in r) and r[0]["in_pipeline"] is True)
m._add_live_state([])
print("ALL OK" if not fails else "FAILED: " + ", ".join(fails)); sys.exit(1 if fails else 0)
