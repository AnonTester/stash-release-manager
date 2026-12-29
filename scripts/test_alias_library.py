"""An alias scene counts as in the library everywhere (userscript, Search), leaves the wishlist, and a dismissed scene stays dismissed
when a back-catalogue fetch reports it for another entity (v0.303.0). No Stash, no network."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
import release_repo  # noqa: E402
import scene_alias  # noqa: E402
import scene_compare  # noqa: E402
from db import Database  # noqa: E402
from stash_client import StashClient  # noqa: E402

FAILED = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        FAILED.append(name)


DB = Database(os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
stash = StashClient.__new__(StashClient)
stash.stashdb_endpoint = "https://stashdb.org/graphql"
stash._graphql = lambda q, v=None: {"findScenes": {"scenes": []}, "findScene": {"id": "7", "title": "Mine"}}
stash.heights_by_scene_ids = lambda ids: {str(i): 1080 for i in ids}
stash.find_scene_by_stashdb_id = lambda i, e=None: None
stash.alias_lookup = lambda ids: scene_alias.local_map(DB, ids)


def scene(sid):
    return {"id": sid, "title": "T", "date": "2025-01-01", "created": "2025-01-01T00:00:00Z", "studio": {"id": "st", "name": "S"}, "performers": []}


def statuses(sid):
    with DB.connect() as conn:
        return [r["status"] for r in conn.execute("SELECT status FROM release WHERE scene_stashdb_id = ?", (sid,))]


with DB.connect() as conn:
    release_repo.insert_release(DB, conn, scene("alias-1"), "stashdb", "studio", "st", status="sent_to_whisparr")
check("before: not in the library", stash.stash_ids_in_library(stash.stashdb_endpoint, ["alias-1"]) == {})
comp = scene_compare.SceneCompare(DB, lambda: stash, lambda p: None, tempfile.mkdtemp())
scene_alias.add_from_provider = lambda db, client, alias, local, note=None: scene_alias.add(db, alias, local, note=note)
check("alias added", comp.add_alias("alias-1", "7").get("ok"))
check("userscript / search: in the library, as the local scene", stash.stash_ids_in_library(stash.stashdb_endpoint, ["alias-1", "other"]) == {"alias-1": "7"})
check("another provider's endpoint is not asked for aliases", stash.stash_ids_in_library("https://theporndb.net/graphql", ["alias-1"]) == {})
check("off the wishlist", statuses("alias-1") == ["imported"])

with DB.connect() as conn:
    release_repo.insert_release(DB, conn, scene("gone"), "stashdb", "studio", "st", status="backlog")
release_repo.set_status_for_scene(DB, "stashdb", "gone", "dismissed")
with DB.connect() as conn:
    release_repo.insert_release(DB, conn, scene("gone"), "stashdb", "performer", "p1", status="backlog")
check("dismissed stays dismissed in a back-catalogue fetch of another entity", statuses("gone") == ["dismissed", "dismissed"])

print("ALL OK" if not FAILED else f"{len(FAILED)} FAILED")
sys.exit(1 if FAILED else 0)
