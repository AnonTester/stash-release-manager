"""The daily grab limit message names the limit as it is set and where to change it (v0.285.0)."""
import datetime, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import indexer_search, stuck_reasons, release_repo, history  # noqa: E402
from db import Database  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
history.init(db)
today = datetime.date.today().isoformat()
with db.connect() as c:
    c.execute("INSERT OR REPLACE INTO setting (key, value) VALUES ('max_grabs_per_day', '7')")
    c.execute("INSERT OR REPLACE INTO setting (key, value) VALUES ('grab_count_day', ?)", (f"{today}:7",))
    c.execute("""INSERT INTO release (provider, scene_stashdb_id, entity_type, entity_stashdb_id, title, scene_created, discovered_at, status,
                 last_search_result, last_search_at) VALUES ('stashdb','A','studio','e','T','2020-01-01','2020-01-01','sent_to_whisparr','daily_grab_cap', datetime('now'))""")
text = indexer_search.grab_cap_text(db)
check("names the limit and today's count", "7 of 7" in text)
check("says where to raise it", "Settings > Search & Quality" in text and "Maximum grabs per day" in text)
r = stuck_reasons.reasons(db, [{"provider": "stashdb", "scene_stashdb_id": "A"}])["stashdb:A"]
check("the Stuck list shows the same sentence", r["group"] == "problem" and "7 of 7" in r["detail"])
check("without the number (browser label) it still says where", "Settings > Search & Quality" in stuck_reasons._PROBLEMS["daily_grab_cap"])
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
