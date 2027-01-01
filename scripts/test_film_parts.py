"""A movie in parts, DVD1 / DVD2 (v0.335.0, film_parts.py): recognised by name and length, named, performers, what lies in a part is owned. No network.
Run:  venv/bin/python scripts/test_film_parts.py"""
import copy
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
TMP = tempfile.mkdtemp()
os.environ["DATA_DIR"] = TMP
import film_groups  # noqa: E402
import film_parts as fp  # noqa: E402
import routers.films as r  # noqa: E402
from db import Database  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)


check("part numbers", [fp.part_number(n) for n in ("Film (2011) - part 2 DVD-480p.mp4", "Film DVD1.avi", "Film cd b.avi", "Film.Disc.02.mkv", "Film DVD-480p.mp4", "Film 2.mp4", "Department 7.mp4")]
      == [2, 1, 2, 2, None, None, None])
sl = lambda *m, name="F part {}.mp4": [{"id": str(i), "file": name.format(i), "minutes": x, "title": "", "performers": []} for i, x in enumerate(m, 1)]  # noqa: E731
check("long parts are parts, short ones scenes, other names neither", [fp.is_in_parts(sl(72, 78)), fp.is_in_parts(sl(30, 31, 28)), fp.is_in_parts(sl(72, 78, name="F {}.mp4")), fp.is_in_parts(sl(72))]
      == [True, False, False, False])
check("the user has the last word", fp.is_in_parts(sl(30, 31), "parts") and not fp.is_in_parts(sl(72, 78), "scenes"))

SCENES = {"1": {"title": "", "details": "My text", "performers": [{"id": "9", "name": "Old"}], "studio": None, "date": None, "files": [{"path": "/m/F - part 1.mp4", "duration": 72 * 60}]},
          "2": {"title": "", "details": "", "performers": [], "studio": {"id": "5"}, "date": "2001-01-01", "files": [{"path": "/m/F - part 2.mp4", "duration": 78 * 60}]}}
for k, s in SCENES.items():
    s.update(id=k, code="", director="", urls=[], tags=[], stash_ids=[], groups=[{"group": {"id": "71"}, "scene_index": 3 - int(k)}, {"group": {"id": "8"}, "scene_index": 4}])


class Stash:
    made, broken = [], False

    def _graphql(self, query, v=None):
        if "findScene(" in query:
            return {"findScene": copy.deepcopy(SCENES[v["id"]])}
        if "sceneUpdate" in query:
            i = v["i"]; s = SCENES[i["id"]]  # noqa: E702
            for key in ("title", "details", "date"):
                if key in i: s[key] = i[key]  # noqa: E701
            if "studio_id" in i: s["studio"] = {"id": i["studio_id"]} if i["studio_id"] else None  # noqa: E701
            s["performers"] = [{"id": p, "name": p} for p in i["performer_ids"]]
            s["groups"] = [{"group": {"id": g["group_id"]}, "scene_index": g["scene_index"]} for g in i["groups"]]
            if "stash_ids" in i: s["stash_ids"] = i["stash_ids"]  # noqa: E701
            return {"sceneUpdate": {"id": i["id"]}}
        g = {"id": "71", "name": "F", "date": "2011-11-03", "duration": 9000, "urls": [], "studio": {"id": "3", "name": "S"}, "scenes": [SCENES["2"], SCENES["1"]]}
        return {"findGroup": copy.deepcopy(g), "findGroups": {"groups": [copy.deepcopy(g)]}}

    def scrape_scene_by_stashdb_id(self, sid, endpoint=None):
        if self.broken: return None  # noqa: E701
        return {"performers": [{"stored_id": "20", "name": "A", "remote_site_id": "ra"}, {"stored_id": None, "name": "New", "remote_site_id": "rn"}]}

    def create_performer_from_scraped(self, p, endpoint=None):
        self.made.append(p["name"]); return "77"  # noqa: E702

    def local_performer_lookup(self):
        return {"uuid-a": 20}, {"kimstar": 21}


stash = Stash()
r._db, r._data_dir, r._get_stash_client = Database(os.path.join(TMP, "t.sqlite3")), TMP, lambda: stash
CHECK = {"scenes": [{"id": f"s{k}", "k": k, "title": f"F - Scene {k}", "minutes": m, "performers": ["A"], "owned": False} for k, m in ((1, 35), (2, 36), (3, 40), (4, 38))], "message": ""}
r._get_provider_client = lambda name: object()
film_groups.check_stashdb = lambda client, group: copy.deepcopy(CHECK)
ORIGINAL = copy.deepcopy(SCENES)

check("two files in parts are listed under Multi-file groups", [g["id"] for g in r.multi_file_groups()["groups"]] == ["71"])
out = r.group_parts("71")
check("the parts in order with a proposed name", [(p["id"], p["part"], p["name"]) for p in out["parts"]] == [("1", 1, "F – Part 1"), ("2", 2, "F – Part 2")])
check("the scenes are spread by length, as a guess", out["suggested"] and [p["contains"] for p in out["parts"]] == [["s1", "s2"], ["s3", "s4"]])
one, two, three, four = CHECK["scenes"]
done = r.group_parts_apply("71", r.PartsApplyBody(items=[{"scene_id": "1", "title": "F – Part 1", "performer_ids": ["9"], "scenes": [one, two]}, {"scene_id": "2", "title": "F – Part 2", "performer_ids": [], "scenes": [three]}]))
a, b = SCENES["1"], SCENES["2"]
check("title, studio and date only where missing, no StashDB id", a["title"] == "F – Part 1" and a["studio"]["id"] == "3" and a["date"] == "2011-11-03" and b["studio"]["id"] == "5" and b["date"] == "2001-01-01"
      and a["stash_ids"] == [])
check("performers: the ticked ones and those of the scenes, a missing one is made once", [p["id"] for p in a["performers"]] == ["9", "20", "77"] and stash.made == ["New"])
check("order in this group, the other group stays", a["groups"] == [{"group": {"id": "8"}, "scene_index": 4}, {"group": {"id": "71"}, "scene_index": 1}] and b["groups"][1]["scene_index"] == 2)
check("the scene list stands behind the own text", a["details"] == "My text\n\nScenes in this part:\n- F - Scene 1 (35 min)\n- F - Scene 2 (36 min)")
check("... and is replaced, not added again", fp.details_with(a["details"], [three]) == "My text\n\nScenes in this part:\n- F - Scene 3 (40 min)" and fp.details_with(a["details"], []) == "My text")
marked = r.group_check_stashdb("71")["scenes"]
check("what lies in a part is owned", [(c["owned"], c.get("in_part")) for c in marked] == [(True, 1), (True, 1), (True, 2), (False, None)])
wished = []
r._group_film, r.film_repo.update, r._public_film, r.film_repo.get = lambda g, i: {"id": 1, "status": "wanted"}, lambda *x, **k: None, lambda x: x, lambda *x, **k: {}
r.film_stashdb.put_on_wishlist = lambda db, row, missing: wished.extend(c["id"] for c in missing) or []
r.history.event = lambda *x, **k: None
r.group_use_scenes("71")
check("only what is really missing goes on the wishlist", wished == ["s4"])
check("the ticks are kept and shown", [p["contains"] for p in r.group_parts("71")["parts"]] == [["s1", "s2"], ["s3"]])
r.group_parts_undo("71", r.PartsUndoBody(applied=done["applied"], contents=done["contents"]))
strip = lambda d: {k: {**s, "performers": [p["id"] for p in s["performers"]]} for k, s in d.items()}  # noqa: E731
check("the undo restores the scenes and the ticks", strip(SCENES) == strip(ORIGINAL) and fp.rows_of(r._db, "71") == [])
stash.broken = True
bad = r.group_parts_apply("71", r.PartsApplyBody(items=[{"scene_id": "1", "title": "X", "scenes": [one]}]))
check("a scene StashDB does not give changes nothing", bad["applied"] == [] and len(bad["errors"]) == 1 and strip(SCENES) == strip(ORIGINAL))
r.group_parts_mode("71", r.PartsModeBody(mode="scenes"))
check("switched to single scenes: no longer in parts", r._group("71")["parts"] is False and r.multi_file_groups()["groups"] == [])
found, missing = fp.local_people(stash, [{"id": "x", "name": "Ann", "parent": {"id": "uuid-a", "name": "Ann A"}}, {"id": "y", "name": "Kim Star", "parent": None}, {"id": "z", "name": "Nobody"}])
check("ThePornDB performers: by id, by name, the rest is named", [p["id"] for p in found] == ["20", "21"] and missing == ["Nobody"])
print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
