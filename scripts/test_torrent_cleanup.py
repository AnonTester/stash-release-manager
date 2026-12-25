"""Tests (v0.273.1): "Remove completed downloads" also takes out a force-started torrent once its seed goal is met (qBittorrent never pauses it).
No network, throw-away DB. Run:  venv/bin/python scripts/test_torrent_cleanup.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import qbittorrent_client as q
import torrent_cleanup, download_jobs, download_client_repo, history
from db import Database

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

G = {"ratio": 0.1, "minutes": 60}
check("global ratio reached", q.seed_goal_met({"ratio": 2.9, "seeding_time": 0, "ratio_limit": -2, "seeding_time_limit": -2}, G))
check("global time reached", q.seed_goal_met({"ratio": 0, "seeding_time": 3700, "ratio_limit": -2, "seeding_time_limit": -2}, G))
check("not yet", not q.seed_goal_met({"ratio": 0.05, "seeding_time": 100, "ratio_limit": -2, "seeding_time_limit": -2}, G))
check("own limit -1 = none, the global one is not used for it", not q.seed_goal_met({"ratio": 5, "seeding_time": 99999, "ratio_limit": -1, "seeding_time_limit": -1}, G))
check("own ratio limit wins over the global one", not q.seed_goal_met({"ratio": 1.5, "seeding_time": 0, "ratio_limit": 2.0, "seeding_time_limit": -1}, G))
check("no limits anywhere: never met", not q.seed_goal_met({"ratio": 9, "seeding_time": 99999, "ratio_limit": -2, "seeding_time_limit": -2}, {"ratio": None, "minutes": None}))

history._db = None
db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
with db.connect() as conn:
    conn.execute("INSERT INTO setting (key, value) VALUES ('remove_completed_downloads', 'true')")
    for sid, h in (("A", "aaa"), ("B", "bbb"), ("C", "ccc")):
        conn.execute("""INSERT INTO release (provider, scene_stashdb_id, entity_type, entity_stashdb_id, title, scene_created, scene_date, studio_name, status,
                        discovered_at, download_job_id) VALUES ('stashdb', ?, 'studio', 'e', ?, '2020-01-01T00:00:00Z', '2020-01-01', 'S', 'imported', datetime('now'), ?)""", (sid, sid, h))
deleted = []
class Client:
    def get_torrents(self, *a, **k):
        base = {"progress": 1, "ratio_limit": -2, "seeding_time_limit": -2, "seeding_time": 0}
        return [{**base, "hash": "aaa", "name": "forced, goal met", "state": "forcedUP", "ratio": 2.9},
                {**base, "hash": "bbb", "name": "forced, still seeding", "state": "forcedUP", "ratio": 0.01},
                {**base, "hash": "ccc", "name": "normal seeding", "state": "uploading", "ratio": 5},
                {**base, "hash": "ddd", "name": "not ours", "state": "forcedUP", "ratio": 5}]
    def global_share_limits(self): return G
    def delete(self, h, delete_files=False): deleted.append((h, delete_files))
download_jobs.torrent_client = lambda row: Client()
download_client_repo.list_all = lambda d: [{"type": "qbittorrent", "enabled": 1, "name": "qB"}]
res = torrent_cleanup.run(db)
check("only the force-started torrent with its goal met is removed, with its files", deleted == [("aaa", True)] and res["removed"] == ["forced, goal met"])
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
