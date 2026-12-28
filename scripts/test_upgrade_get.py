"""One candidate of Upgrade wanted (GET /maintenance/upgrades/{id}, v0.285.1) equals its entry in the full list.
Run:  venv/bin/python scripts/test_upgrade_get.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

from db import Database  # noqa: E402
from routers import maintenance as mt  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
mt._db = db
mt._cutoff_resolution = lambda: 1080
with db.connect() as conn:
    for n, status in ((1, "wanted"), (2, "done"), (3, "dismissed")):
        conn.execute("""INSERT INTO upgrade_candidate (scene_id, file_path, scene_title, provider, provider_scene_id, reason, status,
                        cur_width, cur_height, cur_size) VALUES (?, ?, ?, 'stashdb', ?, 'below_cutoff', ?, 1280, 720, 1000)""",
                     (str(n), f"/data/{n}.mp4", f"Scene {n}", f"s{n}", status))
    conn.execute("INSERT INTO release (provider, scene_stashdb_id, entity_type, entity_stashdb_id, title, studio_name, scene_date, scene_created) "
                 "VALUES ('stashdb', 's1', 'studio', 'e1', 'x', 'Studio A', '2024-05-06', '2024-05-06')")

whole = {c["id"]: c for c in mt.upgrades_list()["candidates"]}
ids = sorted(whole)
check("the list has the three candidates", len(ids) == 3)
for i in ids:
    one = mt.upgrades_get(i)
    check(f"candidate {i}: same as in the list", one.get("candidate") == whole[i])
check("studio and date are joined in", mt.upgrades_get(ids[0])["candidate"]["studio_name"] == "Studio A"
      and mt.upgrades_get(ids[0])["candidate"]["scene_date"] == "2024-05-06")
check("an unknown id answers not_found", mt.upgrades_get(99999) == {"not_found": True})
print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL OK")
sys.exit(1 if FAILS else 0)
