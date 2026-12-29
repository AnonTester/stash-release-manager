"""Tests: a stored review candidate reaches the browser WITHOUT its download / magnet link (they carry the indexer's API key), and the
Needs review lists keep their order when a search changes nothing visible. THROWAWAY database.
Run:  venv/bin/python scripts/test_review_candidate_public.py"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

import film_repo  # noqa: E402
import indexer_search  # noqa: E402
import release_repo  # noqa: E402
from db import Database  # noqa: E402
from routers import films as fr  # noqa: E402
from routers import releases as rel  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

KEY = "SECRETKEY123"
def cand(title, **kw):  # noqa: E302
    return {"title": title, "indexer": "X", "protocol": "torrent", "size": 1000, "age": 15, "seeders": 5, "infoHash": "ab" * 20,
            "downloadUrl": f"http://prowlarr/9/download?apikey={KEY}&link=abc", "magnetUrl": f"http://prowlarr/9/download?apikey={KEY}&link=def",
            "infoUrl": "https://tracker.example/details?id=1", **kw}

# ---- the helper
c = cand("A")
c["infoUrl"] = f"http://prowlarr/details?apikey={KEY}"
p = indexer_search.public_candidate(c)
check("helper: both links gone, a details link with a key gone, the rest kept",
      "downloadUrl" not in p and "magnetUrl" not in p and p["infoUrl"] is None and p["title"] == "A" and p["infoHash"] == "ab" * 20 and p["seeders"] == 5)
check("helper: the stored dict is not touched", "downloadUrl" in c and "magnetUrl" in c)
check("helper: a clean details link stays", indexer_search.public_candidate(cand("B"))["infoUrl"] == "https://tracker.example/details?id=1")
check("helper: None / non-dict come back as they are", indexer_search.public_candidate(None) is None and indexer_search.public_candidate("x") == "x")

# ---- scenes: /releases/reviews
db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
rel._db = db
fr._db = db
SCENES = ["s1", "s2", "s3"]
with db.connect() as conn:
    for sid in SCENES:
        release_repo.insert_release(db, conn, {"id": sid, "title": f"Scene {sid}", "date": "2026-01-01", "created": "2026-01-01", "performers": []},
                                    "stashdb", "studio", "e1", status="sent_to_whisparr")
for sid in SCENES:
    release_repo.set_review_candidate_for_scene(db, "stashdb", sid, cand(f"Rel {sid}"))
    release_repo.set_search_result_for_scene(db, "stashdb", sid, "needs_review")
out = rel.reviews()
text = json.dumps(out)
check("reviews: no API key, magnet or download link in the answer", KEY not in text and "magnetUrl" not in text and "downloadUrl" not in text)
check("reviews: the candidate is still described", [r["review_candidate"]["title"] for r in out["wishlist"]] and out["wishlist"][0]["review_candidate"]["infoHash"] == "ab" * 20)
check("reviews: the stored candidate keeps its links for Accept", "magnetUrl" in release_repo.get_review_candidate_for_scene(db, "stashdb", "s1"))

order = [r["scene_stashdb_id"] for r in rel.reviews()["wishlist"]]
check("reviews: sorted by the internal id, newest row first", order == ["s3", "s2", "s1"])
with db.connect() as conn:  # the oldest scene is searched again (a newer last_search_at), the newest one long ago
    conn.execute("UPDATE release SET last_search_at = '2030-01-01 00:00:00' WHERE scene_stashdb_id = 's1'")
    conn.execute("UPDATE release SET last_search_at = '2001-01-01 00:00:00' WHERE scene_stashdb_id = 's3'")
check("reviews: a new search does not move a row", [r["scene_stashdb_id"] for r in rel.reviews()["wishlist"]] == order)

# ---- movies
ids = []
for t in ("F1", "F2"):
    fid, _ = film_repo.add(db, title=t, year=2001, tpdb_id="t-" + t, duration_min=90, status="wanted")
    film_repo.update(db, fid, review_candidate=cand("Film " + t), last_search_result="needs_review")
    ids.append(fid)
act = fr.activity()
check("movies activity: no links, candidate described", KEY not in json.dumps(act) and "magnetUrl" not in json.dumps(act)
      and all(r["review_candidate"]["title"].startswith("Film") for r in act["rows"]))
check("movies activity: sorted by id, a change does not move a row", [r["id"] for r in act["rows"]] == [ids[1], ids[0]])
film_repo.update(db, ids[0], last_search_at="2031-01-01 00:00:00")  # touches updated_at
check("movies activity: order unchanged after an update of the older movie", [r["id"] for r in fr.activity()["rows"]] == [ids[1], ids[0]])
check("movies list: no links", KEY not in json.dumps(fr.list_films(statuses="wanted")))
check("movies: the stored candidate keeps its links", film_repo.get(db, ids[0])["review_candidate"]["magnetUrl"].endswith("def"))

res = fr.review_reject(ids[0])
check("movie reject: answer without links", KEY not in json.dumps(res) and res["previous"]["title"] == "Film F1")
back = fr.review_restore(ids[0], {"candidate": res["previous"]})  # what the browser sends back
stored = film_repo.get(db, ids[0])["review_candidate"]
check("movie undo: the candidate is back WITH its links (kept on the server)", back == {"ok": True} and stored["magnetUrl"].endswith("def") and "downloadUrl" in stored)

print("\nALL OK" if not FAILS else "\nFAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
