"""Import folder shows what was analysed: the run's folders are kept as `scope`, rows of other folders stay (v0.314.0)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
from db import Database  # noqa: E402
from routers import maintenance as m  # noqa: E402

FAILS = []


def check(label, ok):
    print(("ok   " if ok else "FAIL ") + label)
    if not ok:
        FAILS.append(label)


def row(sid, path):
    return {"scene_id": sid, "path": path, "kind": "unknown", "how": "no exact fingerprint match"}


class Importer:
    def roots(self):
        return ["/data/In"]

    def analyse(self, root, folders=None):
        rows = [row("1", "/data/In/A/a.mp4"), row("2", "/data/In/B/b.mp4")]
        rows = [r for r in rows if folders is None or r["path"].split("/")[3] in folders]
        return {"root": root, "items": rows, "counts": {}, "folders": folders, "signature": "s"}


class Stash:
    def _graphql(self, query, variables):
        return {f"s{i}": {"date": "2020-01-01", "details": "d", "studio": {"name": "S"}, "performers": [{"name": "P"}], "tags": [], "groups": [], "files": []}
                for i in ("1", "2")}


with tempfile.TemporaryDirectory() as tmp:
    m._db = Database(os.path.join(tmp, "t.sqlite3"))
    m._importer = lambda: Importer()
    m._get_stash_client = lambda: Stash()
    m._movie_folder_roots = lambda: []
    full = m.import_analyse("/data/In")
    check("a full run has no scope", full["scope"] is None and len(full["items"]) == 2)
    part = m.import_analyse("/data/In", '["A"]')
    check("a part run names its folders and keeps the other rows", part["scope"] == ["A"] and len(part["items"]) == 2)
    check("the rows carry what the filters work on", part["items"][0]["scene_date"] == "2020-01-01" and part["items"][0]["scene_performers"] == "P")

from library_import import Importer  # noqa: E402


class Paths:
    asked = None
    def _graphql(self, query, variables):
        Paths.asked = variables["s"]["path"]
        return {"findScenes": {"scenes": [{"id": "1", "files": [{"path": "/data/A (x)/v.mp4"}]}, {"id": "2", "files": [{"path": "/data/A (x)2/v.mp4"}]}]}}


imp = Importer.__new__(Importer)
imp.stash = Paths()
found = imp._scenes_in("/data/A (x)")
check("Stash narrows by path, the folder name is taken literally", Paths.asked == {"value": "^/data/A \\(x\\)/", "modifier": "MATCHES_REGEX"} and [s["id"] for s in found] == ["1"])

row_w = Importer.waiting_row({"id": "5", "title": "", "files": [{"id": "f", "path": "/data/In/A/w.mp4"}]})
check("a file that waits in Review has its own row", row_w["kind"] == "waiting" and row_w["title"] == "w.mp4" and row_w["scene_id"] == "5")

print("\nFAILED: " + ", ".join(FAILS) if FAILS else "\nall ok")
sys.exit(1 if FAILS else 0)
