"""The indexer's API key never reaches the browser (v0.297.2 / .3): mask_keys() on the SABnzbd passthroughs, an upgrade's grab record without the
download link, the migration that cleans rows written before. THROWAWAY database. Run:  venv/bin/python scripts/test_key_leak_guard.py"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

import indexer_search as ix  # noqa: E402
from db import Database  # noqa: E402
from routers import connections as conn_router  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

KEY = "SECRETKEY123"
URL = f"http://prowlarr:9696/40/download?apikey={KEY}&link=ENCRYPTEDBLOB&file=x.nzb"

# ---- mask_keys
m = ix.mask_keys({"name": "job", "url": URL, "stage_log": [{"actions": [URL, "plain text"]}], "size": 5, "nested": ({"u": f"https://x/y?api_key={KEY}"},), "none": None})
text = json.dumps(m)
check("no key and no encrypted link left", KEY not in text and "ENCRYPTEDBLOB" not in text)
check("host, path and other parameters stay readable", m["url"] == "http://prowlarr:9696/40/download?apikey=***&link=***&file=x.nzb")
check("lists, tuples, numbers and None are kept", m["size"] == 5 and m["none"] is None and m["stage_log"][0]["actions"][1] == "plain text" and m["nested"][0]["u"].endswith("api_key=***"))
check("the input is not changed", KEY in json.dumps({"url": URL}) and ix.mask_keys(URL) != URL)
check("passkey / token parameters too", ix.mask_keys("http://t/announce?passkey=abc123&x=1 and token=zzz") == "http://t/announce?passkey=***&x=1 and token=***")

# ---- the SABnzbd passthroughs
class Sab:
    def get_history(self, search=None, limit=50): return [{"name": "a", "url": URL, "stage_log": [{"name": "Source", "actions": [URL]}]}]
    def get_queue(self): return [{"filename": "b", "url": URL}]
conn_router._factories = {"sabnzbd": lambda: Sab()}
check("/connections/sabnzbd/history is masked", KEY not in json.dumps(conn_router.sabnzbd_history()))
check("/connections/sabnzbd/queue is masked", KEY not in json.dumps(conn_router.sabnzbd_queue()))

# ---- upgrade grab record
grab = {"title": "T", "indexer": "I", "protocol": "usenet", "downloadUrl": URL, "magnetUrl": URL, "age": 3}
check("an upgrade's grab record is stored without the links", KEY not in json.dumps(ix.public_candidate(grab)) and ix.public_candidate(grab)["title"] == "T")

# ---- migration of the rows written before
db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
with db.connect() as conn:
    conn.execute("INSERT INTO upgrade_candidate (scene_id, file_path, reason, detail) VALUES ('1', '/a', 'r', ?)", (json.dumps(grab),))
    conn.execute("INSERT INTO upgrade_candidate (scene_id, file_path, reason, detail) VALUES ('2', '/b', 'r', ?)", (json.dumps({"new_path": "/x", "note": "n"}),))
    conn.execute("INSERT INTO upgrade_candidate (scene_id, file_path, reason, detail) VALUES ('3', '/c', 'r', 'not json downloadUrl')")
    db._migrate_upgrade_detail_links(conn)
    db._migrate_upgrade_detail_links(conn)  # idempotent
    rows = {r["scene_id"]: r["detail"] for r in conn.execute("SELECT scene_id, detail FROM upgrade_candidate")}
check("migration: links gone, the rest of the record kept", KEY not in rows["1"] and json.loads(rows["1"])["title"] == "T" and "downloadUrl" not in json.loads(rows["1"]))
check("migration: other detail shapes and non-JSON are untouched", json.loads(rows["2"]) == {"new_path": "/x", "note": "n"} and rows["3"] == "not json downloadUrl")

# ---- GET /maintenance/upgrades carries the stored review candidate of an upgrade (a JSON string): no links in it
from routers import maintenance as mr  # noqa: E402
mr._db = db
mr._add_scene_info = lambda rows: None
cand_json = json.dumps({"title": "T", "indexer": "I", "downloadUrl": URL, "magnetUrl": URL, "infoUrl": "https://t.example/d?id=1", "size": 5})
with db.connect() as conn:
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(upgrade_candidate)")]
    if "review_candidate" in cols:
        conn.execute("UPDATE upgrade_candidate SET review_candidate = ?, status = 'wanted' WHERE scene_id = '2'", (cand_json,))
out = mr.upgrades_list()
text = json.dumps(out)
row = next(c for c in out["candidates"] if c["scene_id"] == "2")
check("/maintenance/upgrades: no key, no download or magnet link in the candidate", KEY not in text and "downloadUrl" not in row["review_candidate"] and "magnetUrl" not in row["review_candidate"])
check("/maintenance/upgrades: the candidate is still described (as before, a JSON string)", isinstance(row["review_candidate"], str) and json.loads(row["review_candidate"])["title"] == "T")
one = mr.upgrades_get(int(row["id"]))
check("/maintenance/upgrades/{id}: same", KEY not in json.dumps(one) and "downloadUrl" not in json.dumps(one))
with db.connect() as conn:
    stored = conn.execute("SELECT review_candidate FROM upgrade_candidate WHERE scene_id = '2'").fetchone()[0]
check("the stored candidate keeps its links for Accept", "downloadUrl" in stored)

print("\nALL OK" if not FAILS else "\nFAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
