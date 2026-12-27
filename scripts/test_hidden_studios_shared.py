"""Tests (v0.274.5): one hidden-studio list for scenes and movies, matched by name across providers.  No network.
Run:  venv/bin/python scripts/test_hidden_studios_shared.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import release_repo, film_repo, history  # noqa: E402
from db import Database  # noqa: E402
from routers import muted_studios as router  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3")); history.init(db)
def scene(sid, provider="theporndb", studio="ExampleStudio", studio_id="77", entity_type="studio"):
    with db.connect() as conn:
        release_repo.insert_release(db, conn, {"id": sid, "title": sid, "date": "2026-01-01", "created": "2026-01-01", "studio": {"id": studio_id, "name": studio}},
                                    provider, entity_type, "e1", status="new")
def status(sid):
    with db.connect() as conn:
        return conn.execute("SELECT status FROM release WHERE scene_stashdb_id = ?", (sid,)).fetchone()[0]
film_repo.add(db, title="Film A", studio_name="Example Studio", status="suggested", tpdb_id="a")
film_repo.add(db, title="Film W", studio_name="Example Studio", status="wanted", tpdb_id="w")
film_repo.add(db, title="Film B", studio_name="Other Studio", status="suggested", tpdb_id="b")
titles = lambda: sorted(f["title"] for f in film_repo.list_films(db, per_page=0)["rows"])
scene("old"); scene("perf", entity_type="performer")
router.init_muted_studios_router(db, lambda p: None)

res = router.mute({"name": "Example Studio", "provider": "theporndb"})
check("hidden from a movie: its new movie is gone, the wanted one and other studios stay", titles() == ["Film B", "Film W"])
check("and the scene of the same studio (other spelling, other provider) is hidden", status("old") == "dismissed")
check("a performer hit stays", status("perf") == "new")
scene("later")
check("a scene stored later is hidden too", status("later") == "dismissed")
router.unmute({"studio_id": res["studio_id"]})
check("Show again restores scenes and movies", status("old") == "new" and status("later") == "new" and titles() == ["Film A", "Film B", "Film W"])

release_repo.mute_studio(db, "sdb-1", "Example Studio", "stashdb")
check("hidden from a scene: the movie is gone as well", "Film A" not in titles())
check("hiding again from a movie uses the same entry", router.mute({"name": "ExampleStudio", "provider": "theporndb"})["studio_id"] == "sdb-1")
with db.connect() as conn:
    conn.execute("UPDATE release SET status = 'new', muted = 0 WHERE scene_stashdb_id = 'old'")
release_repo.apply_muted_studios(db)
check("start-up hides rows stored before the name counted", status("old") == "dismissed")
sys.exit(1 if fails else 0)
