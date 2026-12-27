"""Restore puts a dismissed scene or movie back where it was (v0.281.0)."""
import atexit
import os
import shutil
import sys
import tempfile

TMP = tempfile.mkdtemp()
atexit.register(shutil.rmtree, TMP, True)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
import film_repo
import history
import release_repo
from db import Database
from routers import films, releases

db = Database(os.path.join(TMP, "t.sqlite3"))
history._db = db
films._db = releases._db = db
films._kick_whisparr = lambda ids: None
releases._heal_upgrades = lambda scenes: None
fails = []


def check(name, ok):
    print(("ok  " if ok else "FAIL"), name)
    if not ok:
        fails.append(name)


ids = {s: film_repo.add(db, title=s, status=s, source="manual")[0] for s in ("suggested", "wanted", "imported")}
for fid in ids.values():
    film_repo.update(db, fid, status="dismissed")
    film_repo.update(db, fid, status="dismissed")  # a second dismiss keeps what it was
old = film_repo.add(db, title="old", status="dismissed", source="manual")[0]
out = films.restore(films.RestoreBody(ids=[*ids.values(), old], fallback="suggested"))
check("movies go back where they were", all(film_repo.get(db, ids[s])["status"] == s for s in ids) and out["restored"] == 4)
check("an old dismissal takes the fallback", film_repo.get(db, old)["status"] == "suggested")
check("a movie that is not dismissed stays", films.restore(films.RestoreBody(ids=[ids["wanted"]]))["restored"] == 0)

with db.connect() as conn:
    for sid, status in (("a", "backlog"), ("b", "sent_to_whisparr")):
        release_repo.insert_release(db, conn, {"id": sid, "title": sid, "date": "2025-01-01", "release_date": "2025-01-01", "created": "2025-01-01"},
                                    "stashdb", "studio", "s1", status="dismissed")
        conn.execute("UPDATE release SET dismissed_prev_status = ? WHERE scene_stashdb_id = ?", (status, sid))
out = releases.restore_dismissed_scenes({"scenes": [{"provider": "stashdb", "scene_stashdb_id": s} for s in ("a", "b", "gone")]})
with db.connect() as conn:
    now = {r["scene_stashdb_id"]: r["status"] for r in conn.execute("SELECT scene_stashdb_id, status FROM release")}
check("scenes go back where they were", now == {"a": "backlog", "b": "sent_to_whisparr"} and out["restored"] == 2)

sys.exit(1 if fails else 0)
