"""Queue > Wanted lists only what still waits (v0.280.0): the same scenes the overview counts as 'wanted'."""
import atexit
import datetime
import os
import shutil
import sys
import tempfile

TMP = tempfile.mkdtemp()
atexit.register(shutil.rmtree, TMP, True)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
import release_repo
from db import Database
from routers import dashboard

db = Database(os.path.join(TMP, "t.sqlite3"))
today = datetime.date.today()
old, new = (today - datetime.timedelta(days=30)).isoformat(), today.isoformat()
# scene id -> (scene date, download job, last search result, import error)
CASES = {"not-searched": (old, None, None, None), "today": (new, None, "no_candidates", None), "stuck": (old, None, "title_mismatch_only", None),
         "review": (old, None, "needs_review", None), "review-today": (new, None, "needs_review", None),
         "downloading": (old, "job", None, None), "missing": (old, None, None, "source_missing")}
with db.connect() as conn:
    for sid, (date, job, result, error) in CASES.items():
        release_repo.insert_release(db, conn, {"id": sid, "title": sid, "release_date": date, "date": date, "created": date}, "stashdb", "studio", "s1", status="sent_to_whisparr")
        conn.execute("UPDATE release SET scene_date = ?, download_job_id = ?, last_search_result = ?, import_error_code = ? WHERE scene_stashdb_id = ?",
                     (date, job, result, error, sid))

fails = []


def check(name, ok):
    print(("ok  " if ok else "FAIL"), name)
    if not ok:
        fails.append(name)


since = (today - datetime.timedelta(days=1)).isoformat()
out = release_repo.query_releases(db, statuses=("sent_to_whisparr",), waiting_since=since)
ids = sorted(r["scene_stashdb_id"] for r in out["rows"])
check("only the waiting ones", ids == ["not-searched", "today"] and out["total"] == 2)
check("without the flag everything on the wishlist", release_repo.query_releases(db, statuses=("sent_to_whisparr",))["total"] == len(CASES))
picked = release_repo.query_releases(db, statuses=("sent_to_whisparr",), waiting_since=since, ids_only=True)
check("'select all' takes the same scenes", sorted(s["scene_stashdb_id"] for s in picked["scenes"]) == ids)
paged = release_repo.query_releases(db, statuses=("sent_to_whisparr",), waiting_since=since, q="today", per_page=1)
check("with a search and paging", [r["scene_stashdb_id"] for r in paged["rows"]] == ["today"] and paged["total"] == 1)
dashboard._db = db
dashboard._download_progress = lambda: {}
check("the number on the tab is the same", dashboard.overview()["scenes"]["wanted"] == len(ids))
sys.exit(1 if fails else 0)
