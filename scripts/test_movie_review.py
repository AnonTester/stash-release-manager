"""Test (v0.295.0): the film review's ThePornDB results come sorted by fit, and a re-check find answered with "Not this one" leaves the list.
No network.  Run:  venv/bin/python scripts/test_movie_review.py"""
import os, shutil, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
TMP = tempfile.mkdtemp()
os.environ["DATA_DIR"] = TMP
from scene_compare import movie_rank, movie_title_key, without_rejected  # noqa: E402
from db import Database  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

res = [{"title": "Country Example", "year": 1971, "length_ok": False},
       {"title": "Other Film", "year": 2010, "length_ok": True},
       {"title": "Example Story, the", "year": 2010, "length_ok": False},
       {"title": "The Example Story", "year": 2012, "length_ok": True}]
res.sort(key=lambda r: movie_rank(r, "The Example Story", "2010"))
check("same title with fitting length first, then same title, then fitting length",
      [r["title"] for r in res] == ["The Example Story", "Example Story, the", "Other Film", "Country Example"])
check("'X, the' equals 'The X'", movie_title_key("Example Story, the") == movie_title_key("The Example Story"))
check("no year known: no error", movie_rank({"title": "A", "year": 0, "length_ok": False}, "B", None) == (3, 99))

db = Database(os.path.join(TMP, "t.sqlite3"))
hits = {"1": [{"provider": "stashdb", "id": "x"}, {"provider": "stashdb", "id": "y"}], "2": [{"provider": "stashdb", "id": "x"}]}
with db.connect() as conn:
    for sid, pid in (("1", "x"), ("2", "x")):
        conn.execute("INSERT INTO import_rejected (scene_id, provider, provider_id) VALUES (?, ?, ?)", (sid, "stashdb", pid))
out = without_rejected(db, hits)
check("the rejected match is gone, the other one stays", [m["id"] for m in out["1"]] == ["y"])
check("a scene with nothing left has no hit", "2" not in out)
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if fails else 0)
