"""Tests (v0.270.5): Import folder keeps the analysis of EACH source folder in the database; analysing some subfolders replaces only those rows.
Fakes, no network.   Run:  venv/bin/python scripts/test_import_saved.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

from fastapi import HTTPException  # noqa: E402

from db import Database  # noqa: E402
from routers import maintenance as mt  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

mt._db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))

def item(path, kind="ready"):  # noqa: E302
    return {"scene_id": path, "path": path, "kind": kind}

class Imp:
    scenes = None
    def _scenes_in(self, root):  # noqa: E301
        if self.scenes is not None: return self.scenes  # noqa: E701
        return [{"id": i["scene_id"], "files": [{"path": i["path"]}]} for r in ("A", "B") for i in (self.known.get(r) or [])]  # everything still there
    known = {}
    @staticmethod
    def _waits_in_review(s): return bool(s.get("review"))  # noqa: E704
    @staticmethod
    def waiting_row(s): return {"scene_id": s["id"], "path": s["files"][0]["path"], "kind": "waiting"}  # noqa: E704
    def roots(self): return ["/data/A", "/data/B"]  # noqa: E704
    def sources(self): return [{"root": "/data/A", "signature": "s"}, {"root": "/data/B", "signature": "s"}]  # noqa: E704
    answer = None
    def analyse(self, root, folders=None):  # noqa: E301
        self.known[root[-1]] = (self.known.get(root[-1]) or []) + self.answer["items"]
        return dict(self.answer)
imp = Imp()
mt._importer = lambda: imp

imp.answer = {"root": "/data/A", "items": [item("/data/A/x/1.mp4"), item("/data/A/y/2.mp4", "review")], "counts": {}, "folders": None, "signature": "s"}
mt.import_analyse("/data/A")
imp.answer = {"root": "/data/B", "items": [item("/data/B/z.mp4")], "counts": {}, "folders": None, "signature": "s"}
mt.import_analyse("/data/B")
check("each source has its own kept analysis (B did not overwrite A)",
      len(mt.import_saved("/data/A")["saved"]["r"]["items"]) == 2 and len(mt.import_saved("/data/B")["saved"]["r"]["items"]) == 1)
check("the sources list says when one was kept", all(s["saved_at"] for s in mt.import_sources()["sources"]))

imp.answer = {"root": "/data/A", "items": [item("/data/A/x/1.mp4", "unknown"), item("/data/A/x/3.mp4")], "counts": {}, "folders": ["x"], "signature": "s"}
res = mt.import_analyse("/data/A", '["x"]')
paths = sorted(i["path"] for i in res["items"])
check("a part of the folders replaces only its own rows", paths == ["/data/A/x/1.mp4", "/data/A/x/3.mp4", "/data/A/y/2.mp4"])
check("the counts follow", res["counts"] == {"unknown": 1, "ready": 1, "review": 1})
check("and the kept copy is the merged one", len(mt.import_saved("/data/A")["saved"]["r"]["items"]) == 3)

mt.import_saved_put({"root": "/data/A", "r": {"items": [], "counts": {}}, "at": 5})
check("the page's edits are kept", mt.import_saved("/data/A")["saved"]["r"]["items"] == [] and mt.import_saved("/data/A")["saved"]["at"] == 5)
mt.import_saved_forget({"root": "/data/A"})
check("forget removes it", mt.import_saved("/data/A")["saved"] is None and mt.import_saved("/data/B")["saved"] is not None)
try:
    mt.import_saved("/data/C"); ok = False
except HTTPException:
    ok = True
check("a folder that is no source is refused", ok)

# --- done rows leave the kept analysis (v0.270.9)
imp.answer = {"root": "/data/A", "items": [item("/data/A/1.mp4"), item("/data/A/2.mp4"), item("/data/A/3.mp4"), item("/data/A/4.mp4"), item("/data/A/5.mp4", "review")],
              "counts": {}, "folders": None, "signature": "s"}
mt.import_analyse("/data/A")
imp.scenes = [{"id": "/data/A/1.mp4", "files": [{"path": "/data/A/1.mp4"}]},           # unchanged
              {"id": "/data/A/2.mp4", "files": [{"path": "/data/A/_UNMATCHED/2.mp4"}]},  # parked: another path
              {"id": "/data/A/3.mp4", "files": [{"path": "/data/A/3.mp4"}], "review": True},  # sent to Review
              {"id": "/data/A/5.mp4", "files": [{"path": "/data/A/5.mp4"}]}]            # 4 is gone
got = mt.import_saved("/data/A")
check("done rows (gone, moved, tagged) leave the kept analysis", [i["path"] for i in got["saved"]["r"]["items"]] == ["/data/A/1.mp4", "/data/A/5.mp4"] and got["removed"] == 3)
check("the counts follow and the database holds the pruned list", got["saved"]["r"]["counts"] == {"ready": 1, "review": 1}
      and len(mt.import_saved("/data/A")["saved"]["r"]["items"]) == 2 and mt.import_saved("/data/A")["removed"] == 0)

imp.reanalyse = lambda root, ids: {"items": [item("/data/A/1.mp4", "movie")], "scene_ids": sorted(ids)}
res = mt.import_reanalyse({"root": "/data/A", "scene_ids": ["/data/A/1.mp4"]})
kept = mt.import_saved("/data/A")["saved"]["r"]
check("one scene analysed again replaces just its row", [(i["path"], i["kind"]) for i in kept["items"]] == [("/data/A/5.mp4", "review"), ("/data/A/1.mp4", "movie")]
      and kept["counts"] == {"review": 1, "movie": 1})
# --- subfolders of all levels (v0.272.1)
from library_import import Importer  # noqa: E402

check("a file's folder is its full path below the source", [Importer._folder_of(p, "/data/A") for p in ("/data/A/1.mp4", "/data/A/x/1.mp4", "/data/A/x/y/1.mp4")] == ["", "x", "x/y"])
del imp.scenes
imp.known = {}
imp.answer = {"root": "/data/A", "items": [item("/data/A/x/1.mp4"), item("/data/A/x/y/2.mp4")], "counts": {}, "folders": None, "signature": "s"}
mt.import_analyse("/data/A")
imp.answer = {"root": "/data/A", "items": [item("/data/A/x/y/3.mp4")], "counts": {}, "folders": ["x/y"], "signature": "s"}
res = mt.import_analyse_post({"root": "/data/A", "folders": ["x/y"]})
check("analysing one subfolder keeps the rows of the folder above it", sorted(i["path"] for i in res["items"]) == ["/data/A/x/1.mp4", "/data/A/x/y/3.mp4"])
print("\nFAILED: " + ", ".join(FAILS) if FAILS else "\nall ok")
sys.exit(1 if FAILS else 0)
