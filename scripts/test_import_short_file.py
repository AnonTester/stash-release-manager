"""Tests (v0.270.3): Import folder -- a file far shorter than its provider scene (one scene of a film, a cut version) does not stay "Ready":
it goes to "Needs a look" with both lengths and may be imported anyway. Fakes, no network.
Run:  venv/bin/python scripts/test_import_short_file.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

from library_import import Importer  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

class Client:
    def scene_durations(self, ids): return {"p1": 7200, "p2": 1800, "p3": None}  # noqa: E704

imp = object.__new__(Importer)
imp.client_of = lambda provider: Client() if provider == "theporndb" else None
def row(sid, kind, pid, provider="theporndb"):  # noqa: E302
    return {"scene_id": sid, "kind": kind, "provider": provider, "provider_id": pid, "how": "fingerprint", "new_path": f"/x/{sid}.mp4"}
items = [row("1", "ready", "p1"), row("2", "identify", "p2"), row("3", "ready", "p3"), row("4", "movie", "p1"), row("5", "ready", "p1", "stashdb")]
files = {"1": {"duration": 1500}, "2": {"duration": 1700}, "3": {"duration": 60}, "4": {"duration": 60}, "5": {"duration": 60}}
imp._lengths = lambda client, ids: client.scene_durations(ids)
imp._flag_short_files(items, files)
by = {i["scene_id"]: i for i in items}
check("25 min against a 120 min film: needs a look", by["1"]["kind"] == "review" and by["1"]["can_trust"] and by["1"]["new_path"] is None)
check("the reason names both lengths", "25 min vs 120 min" in by["1"]["how"])
check("28 of 30 min (a little shorter) stays", by["2"]["kind"] == "identify")
check("provider length unknown: not judged", by["3"]["kind"] == "ready")
check("a film scene of a group is not judged", by["4"]["kind"] == "movie")
check("a provider that cannot say its length is skipped", by["5"]["kind"] == "ready")
tpdb = {"groups": [{"group": {"urls": ["https://theporndb.net/movies/some-film"]}}]}
check("a group with a ThePornDB movie link makes the file a film scene", Importer._in_tpdb_movie(tpdb))
check("a StashDB id keeps the scene route", not Importer._in_tpdb_movie({**tpdb, "stash_ids": [{"endpoint": "sdb", "stash_id": "a"}]}, "sdb"))
check("another link or no group does not", not Importer._in_tpdb_movie({"groups": [{"group": {"urls": ["https://shop.example/x"]}}]})
      and not Importer._in_tpdb_movie({"groups": []}) and not Importer._in_tpdb_movie({}))
check("a flagged row carries the file's minutes for the movie search", by["1"].get("minutes") == 25.0)
check("a ThePornDB scene page as the group link counts too (the entry stands for the film)",
      Importer._in_tpdb_movie({"groups": [{"group": {"urls": ["https://theporndb.net/scenes/abc"]}}]}))

from library_movies import Movies  # noqa: E402
calls = []
class FakeStash:
    def _graphql(self, query, variables):
        calls.append((query.split("(")[0].strip()[:20], variables))
        if "groupCreate" in query: return {"groupCreate": {"id": "77"}}
        if "findGroup" in query: return {"findGroup": {"id": "77", "name": "Film", "scene_count": 0}}
        if "findScene" in query: return {"findScene": {"groups": []}}
        return {}
mv = object.__new__(Movies)
mv.stash = FakeStash()
mv._data_url = staticmethod(lambda url: None)
res = mv.create_from_tpdb_scene({"title": "Film, the", "date": "2020-01-02", "details": "text", "studio": {"name": "Site"}, "image_url": "http://x/i.jpg"},
                                "abc", 8340, ["5"], {"site": ["9"]})
gin = next(v["i"] for q, v in calls if q.startswith("mutation") and "name" in v.get("i", {}))
check("the group is made from the scene entry: name, date, length, studio, link",
      gin["name"] == "The Film" and gin["date"] == "2020-01-02" and gin["duration"] == 8340 and gin["studio_id"] == "9"
      and gin["urls"] == ["https://theporndb.net/scenes/abc"] and res["group_id"] == "77")
# --- preview hint, lengths in a review reason, discard (v0.270.8)
rev = {**row("6", "review", "p1"), "how": "fingerprints don't match (phash distance 24)", "path": "/x/clip.mp4"}
tiny = {**row("7", "ready", "p1"), "path": "/x/real.mp4"}
named = {"scene_id": "8", "kind": "unknown", "provider": None, "provider_id": None, "path": "/x/Some Film SAMPLE.mp4", "how": ""}
plain = {"scene_id": "9", "kind": "unknown", "provider": None, "provider_id": None, "path": "/x/Resample-data.mp4", "how": ""}
imp._flag_short_files([rev, tiny, named, plain], {"6": {"duration": 270}, "7": {"duration": 2400}})
check("a review row keeps its kind and gets both lengths in the reason", rev["kind"] == "review" and "4.5 min, the provider entry 120.0 min" in rev["how"])
check("far below a quarter: preview hint", rev.get("preview_hint", "").startswith("Probably a preview or sample"))
check("40 of 120 min: short, but no preview hint", tiny["kind"] == "review" and not tiny.get("preview_hint"))
check("'sample' as a word in the name: hint", named.get("preview_hint") and not plain.get("preview_hint"))

import tempfile as _t
from library_import import Importer as _I  # noqa: E402
d = _t.mkdtemp(); f = os.path.join(d, "p.mp4"); open(f, "wb").write(b"x")
log = []
di = object.__new__(_I)
di.queue_guard = lambda force: None
di.to_local = lambda p: p
di._scenes_in = lambda root: [{"id": "5", "title": "T", "files": [{"path": f}]}, {"id": "6", "title": "U", "files": [{"path": f}, {"path": f}]}]
di._backup_scene = lambda sid, why: "/b.json"
di.recycle = lambda p, ref=None: log.append(("recycle", p))
di._cleanup_dirs = lambda dirs: log.append(("clean", dirs))
class St:
    def destroy_scene(self, sid, delete_file=True): log.append(("destroy", sid, delete_file))
di.stash = St()
import history as _h
_h.add = lambda *a, **k: None
r = di.discard_file("/data/x", "5")
check("discard: file to the recycle bin, scene removed without deleting the file itself",
      r["done"][0]["scene_id"] == "5" and ("recycle", f) in log and ("destroy", "5", False) in log)
check("discard: a scene with two files is refused", "2 files" in di.discard_file("/data/x", "6")["error"])
check("discard: a scene that is not in the folder is refused", "not in this folder" in di.discard_file("/data/x", "99")["error"])
# --- an existing Group becomes the film (v0.270.10)
upd = []
class St2:
    def _graphql(self, query, variables):
        if "findGroup" in query: return {"findGroup": {"id": "609", "name": "Film", "date": None, "duration": None, "director": None, "synopsis": "kept", "urls": ["https://iafd.example/x"], "studio": None}}
        if "groupUpdate" in query: upd.append(variables["i"]); return {}
        return {"findStudios": {"studios": [{"id": "9", "name": "Site", "aliases": []}]}}
mv.stash = St2()
res = mv.link_group_to_tpdb_scene("609", {"title": "Film", "date": "2020-01-02", "details": "other", "studio": {"name": "Site"}}, "abc", 8340)
check("the existing group gets the scene page as link and only the fields it lacks",
      upd and upd[0]["urls"] == ["https://iafd.example/x", "https://theporndb.net/scenes/abc"] and upd[0]["date"] == "2020-01-02"
      and upd[0]["duration"] == 8340 and "synopsis" not in upd[0] and upd[0]["studio_id"] == "9" and res["group_id"] == "609")
part = {**row("10", "ready", "p1"), "path": "/x/ep1.mp4", "film_groups": [{"id": "1", "name": "Film", "scenes": 6}]}
imp._flag_short_files([part], {"10": {"duration": 1800}})
check("a part of a film (the scene is in a group) is short but not a preview", part["kind"] == "review" and not part.get("preview_hint"))
# --- the files of one group (v0.270.13)
class St3:
    def _graphql(self, query, variables):
        return {"findGroup": {"id": "128", "name": "Film", "date": "2001-06-20", "duration": 5040, "scene_count": 2, "scenes": [
            {"id": "1", "title": "", "files": [{"id": "a", "path": "/m/a.mp4", "size": 993000000, "width": 640, "height": 480, "duration": 5346, "bit_rate": 1480000, "video_codec": "h264", "frame_rate": 29.97}]},
            {"id": "2", "title": "T", "files": [{"id": "b", "path": "/i/b.avi", "size": 732000000, "width": 512, "height": 416, "duration": 5076, "bit_rate": 1150000, "video_codec": "msmpeg4v3", "frame_rate": 25}]}]}}
gi = object.__new__(_I)
gi.stash = St3()
out = gi.group_files("128", "2")
mine = next(f for f in out["files"] if f["this"])
check("group files: both files, this one marked, codec class and length", len(out["files"]) == 2 and mine["scene_id"] == "2" and not mine["modern"]
      and next(f for f in out["files"] if not f["this"])["modern"] and out["group"]["minutes"] == 84.0 and mine["minutes"] == 84.6)
# --- an image download that answers with a web page is no cover (v0.271.2)
import library_movies as _lm  # noqa: E402
class Resp:
    def __init__(self, kind): self.status_code, self.content, self.headers = 200, b"<html>", {"content-type": kind}  # noqa: E704
import requests as _rq
_orig = _rq.get
_rq.get = lambda *a, **k: Resp("text/html; charset=utf-8")
check("a web page instead of an image gives no cover", _lm.Movies._data_url("http://x/b.jpg") is None)
_rq.get = lambda *a, **k: Resp("image/jpeg")
check("a real image is kept", _lm.Movies._data_url("http://x/b.jpg").startswith("data:image/jpeg;base64,"))
_rq.get = _orig
print("\nFAILED: " + ", ".join(FAILS) if FAILS else "\nall ok")
sys.exit(1 if FAILS else 0)
