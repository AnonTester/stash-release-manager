"""Coupled studios: the same video at a second studio counts as owned only with proof."""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
import db as dbmod  # noqa: E402
import scene_alias  # noqa: E402
import studio_coupling as sc  # noqa: E402

failed = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failed.append(name)


EP = "https://stashdb.example/graphql"
studios = [{"id": "1", "name": "Parent", "aliases": [], "scene_count": 1, "parent_studio": None, "stash_ids": [{"endpoint": EP, "stash_id": "box-1"}]},
           {"id": "2", "name": "Child", "aliases": ["Kid Films"], "scene_count": 1, "parent_studio": {"id": "1"}, "stash_ids": [{"endpoint": EP, "stash_id": "box-2"}]},
           {"id": "3", "name": "Other", "aliases": [], "scene_count": 0, "parent_studio": None, "stash_ids": []}]
check("a parent and its sub-studio are a group, a stranger is not", sc.groups(studios, []) == [{"1", "2"}])
check("a pair set by hand joins it", sc.groups(studios, [{"a_id": "2", "b_id": "3"}]) == [{"1", "2", "3"}])


def scene(i, studio, title, cast, stash_id, phash, seconds=1800):
    return {"id": i, "title": title, "studio": {"id": studio}, "performers": [{"name": n, "stash_ids": []} for n in cast],
            "stash_ids": [{"endpoint": EP, "stash_id": stash_id}], "files": [{"duration": seconds, "fingerprints": [{"type": "phash", "value": phash}]}]}


class Stash:
    stashdb_endpoint = EP

    def _graphql(self, query, variables):
        if "findStudios" in query:
            return {"findStudios": {"studios": studios}}
        return {"findScenes": {"scenes": [scene("10", "1", "Series Volume", ["Ann", "Bea"], "own-a", "h1"),
                                          scene("11", "1", "Another One", ["Cleo"], "own-b", "h2")]}}


class Box:
    def find_scenes_by_fingerprints(self, sets):
        hit = {"h1": [{"id": "own-a", "title": "Series Volume", "studio": {"name": "Parent"}},
                      {"id": "same", "title": "Volume, first sale", "studio": {"name": "Kid Films"}},
                      {"id": "similar", "title": "Looks alike", "studio": {"name": "Child"}},
                      {"id": "long", "title": "Longer cut", "studio": {"name": "Child"}},
                      {"id": "strange", "title": "Elsewhere", "studio": {"name": "Other"}}]}
        return [hit.get(s[0]["hash"], []) for s in sets]

    def scene_durations(self, ids):
        return {i: (3600 if i == "long" else 1810) for i in ids}

    def get_scene_fingerprints(self, scene_id):
        return [{"algorithm": "PHASH", "hash": "h9" if scene_id == "similar" else "h1"}]


with tempfile.TemporaryDirectory() as tmp:
    db = dbmod.Database(Path(tmp) / "t.sqlite3")
    with db.connect() as conn:
        for sid, title, studio, cast in [("by-cast", "Another One", "Child", "|Cleo|"), ("other-cast", "Another One", "Child", "|Dora|"),
                                         ("same-studio", "Another One", "Parent", "|Cleo|"), ("title-only", "Series Volume", "Child", "|Zoe|")]:
            conn.execute("INSERT INTO release (provider, scene_stashdb_id, entity_type, entity_stashdb_id, title, scene_created, studio_name, cast_names) "
                         "VALUES ('stashdb', ?, 'studio', 'x', ?, '2025-01-01', ?, ?)", (sid, title, studio, cast))
    found = sc.match(db, Stash(), Box())
    check("same fingerprint and length at the coupled studio", found.get("same", {}).get("how") == "fingerprint" and found["same"]["local_id"] == "10")
    check("only a similar picture, another length, an uncoupled studio: not owned", not {"similar", "long", "strange"} & set(found))
    check("same title and performers", found.get("by-cast", {}).get("how") == "title and performers" and found["by-cast"]["local_id"] == "11")
    check("the title alone or the same studio is not enough", not {"title-only", "other-cast", "same-studio"} & set(found))
    scene_alias.add(db, "by-cast", "99")  # the user's own alias
    check("an alias of the user stays", sc.store(db, found) == 1 and scene_alias.local_map(db, ["by-cast", "same"]) == {"by-cast": "99", "same": "10"})
    check("the list says where it is owned", [(m["scene_id"], m["via"], m["studio"]) for m in sc.matches(db)] == [("same", "Parent", "Child")])
    check("the via text of a library check", sc.via_map(db, {"same": 1, "by-cast": 1}) == {"same": "Parent"})
    sc.refuse(db, "same")
    check("a refused entry is gone and stays gone", sc.matches(db) == [] and sc.store(db, found) == 0 and scene_alias.local_map(db, ["same"]) == {})
    check("couple and uncouple", sc.link(db, "3", "Other", "2", "Child") == {"ok": True} and sc.links(db)[0]["a_id"] == "2"
          and sc.unlink(db, "3", "2") and sc.links(db) == [] and "error" in sc.link(db, "1", "P", "1", "P"))

print("\nFAILED: " + ", ".join(failed) if failed else "\nall ok")
sys.exit(1 if failed else 0)
