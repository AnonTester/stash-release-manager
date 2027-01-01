"""Ordinary 2D scenes of mostly-VR studios are no VR findings and no upgrades; "Fix wrong download" only for what looks wrong (v0.333.0). No network.
Run:  venv/bin/python scripts/test_vr_plain_2d.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import routers.maintenance as m  # noqa: E402
import upgrades  # noqa: E402
import vr_check  # noqa: E402
from db import Database  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
# scene: 1 untagged, 2D for StashDB | 2 tagged, 2D for StashDB | 3 untagged, VR for StashDB | 4 unknown to StashDB | 5 no id | 6 other provider
TAGGED = {"2"}
REMOTE = {"p1": [], "p2": ["Blonde"], "p3": ["Virtual Reality"]}
ROWS = [("1", "stashdb", "p1", 1), ("2", "stashdb", "p2", 1), ("3", "stashdb", "p3", 1), ("4", "stashdb", "p4", 1), ("5", None, None, None), ("6", "theporndb", "p1", 0)]
with db.connect() as c:
    for sid, prov, pid, phash in ROWS:
        c.execute("INSERT INTO vr_file_check (scene_id, file_path, scene_title, verdict, finding_status, provider, provider_scene_id, phash_match) "
                  "VALUES (?, ?, ?, 'mono', 'pending', ?, ?, ?)", (sid, f"/p/{sid}.mp4", f"S{sid}", prov, pid, phash))


class Stash:
    stashdb_endpoint, theporndb_endpoint = "s", "t"

    def find_tag_id(self, name):
        return "9"

    def _graphql(self, query, variables=None):
        ids = variables.get("ids") if variables else None
        pick = [str(i) for i in ids] if ids is not None else sorted(TAGGED)
        return {"findScenes": {"scenes": [{"id": i, "title": f"S{i}", "tags": [], "stash_ids": [],
                                            "files": [{"path": f"/p/{i}.mp4", "width": 1, "height": 1, "size": 1, "duration": 1}]} for i in pick]}}


class Provider:
    asked, down = [], False

    def get_scenes_tags_batch(self, ids):
        Provider.asked.append(list(ids))
        if Provider.down:
            raise RuntimeError("down")
        return {i: {"tags": REMOTE[i]} for i in ids if i in REMOTE}


vr_check.configure(lambda p: Provider())
vr_check.prune_stale = lambda *a: []
m._db, m._get_stash_client = db, Stash
listed = lambda: sorted(f["scene_id"] for f in m.vr_check_findings("pending")["findings"])  # noqa: E731

Provider.down = True
check("StashDB silent: nothing is left out", listed() == ["1", "2", "3", "4", "5", "6"])
listed()
check("... and it is not asked again on every load", len(Provider.asked) == 1)
Provider.down, vr_check._ask_again_after = False, 0
check("the untagged 2D scene is left out, everything uncertain stays", listed() == ["2", "3", "4", "5", "6"])
check("... and counted", m.vr_check_findings("pending")["plain_2d"] == 1)
check("only scenes with a StashDB id are asked, each once", Provider.asked[1:] == [["p1", "p2", "p3", "p4"]])
TAGGED.add("1"); check("given the VR tag in Stash, it is a finding", "1" in listed()); TAGGED.discard("1")

with db.connect() as c:
    c.execute("UPDATE vr_file_check SET verdict_manual = 1")
upgrades.refresh_candidates(db, Stash(), lambda k, d=None: d)
def wanted():  # noqa: E302
    with db.connect() as c:
        return sorted(r[0] for r in c.execute("SELECT scene_id FROM upgrade_candidate WHERE status = 'wanted'"))
check("confirmed as 2D: all but the ordinary 2D scene are upgrades", wanted() == ["2", "3", "4", "5", "6"])
with db.connect() as c:
    c.execute("UPDATE upgrade_candidate SET scene_id = '1', file_path = '/p/1.mp4' WHERE scene_id = '5'")
upgrades.refresh_candidates(db, Stash(), lambda k, d=None: d)
check("one already in the list leaves it", wanted() == ["2", "3", "4", "5", "6"])

with db.connect() as c:
    for pid in ("p1", "p3", "p4"):
        c.execute("INSERT INTO release (provider, scene_stashdb_id, entity_type, entity_stashdb_id, title, scene_created, status, download_client_id) "
                  "VALUES ('stashdb', ?, 'studio', 'x', 't', '2026-01-01', 'imported', 1)", (pid,))
def offered(pid, vr, phash):  # noqa: E302
    return m._sidecar_release({"provider": "stashdb", "provider_scene_id": pid, "provider_vr": vr, "phash_match": phash}) is not None
check("Fix wrong download: a VR scene or a foreign fingerprint", offered("p3", 1, 1) and offered("p1", 0, 0))
check("... not for the right file of a 2D scene, not when nothing is known", not offered("p1", 0, 1) and not offered("p4", -1, 1) and not offered("p4", None, None))
check("... and only for our own downloads", not offered("p2", 1, 0))

file = {"path": "/p/1.mp4", "size": 1, "mod_time": "x"}
def after(pid):  # noqa: E302
    vr_check._save(db, {"id": "1", "title": "S1"}, file, {"verdict": "mono"}, True, "stashdb", pid)
    with db.connect() as c:
        return c.execute("SELECT provider_vr FROM vr_file_check WHERE scene_id = '1'").fetchone()[0]
check("checked again: the answer stays for the same scene, is dropped for another", after("p1") == 0 and after("p3") is None)
print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
