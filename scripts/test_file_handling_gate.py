"""Tests (v0.339.0): every function that renames or moves library files asks the file-handling gate (file_handling.refusal, directly or through Organizer.move_guard),
and with file handling "off" Apply is refused while plans stay possible. A new mover that is not listed here is not covered: add it to GATED when one is written.
Run: venv/bin/python scripts/test_file_handling_gate.py"""
import inspect, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import library_organize, library_import, scene_compare, take_over, file_importer  # noqa: E402
from routers import maintenance  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

MARKS = ("move_guard(", "file_handling.refusal(", "move_guard_file_handling(")
GATED = [
    (library_organize.Organizer, "apply"), (library_organize.Organizer, "movies_apply"), (library_organize.Organizer, "move_by_own_data"),
    (library_organize.Organizer, "organized_library_scene"),
    (library_import.Importer, "apply"), (library_import.Importer, "resolve_held"), (library_import.Importer, "organized_scene"), (library_import.Importer, "single_scenes"),
    (scene_compare.Comparer if hasattr(scene_compare, "Comparer") else None, "move_unmatched"),
    (maintenance, "unknown_quality_apply"), (take_over, "_rename"),
]
for owner, name in GATED:
    if owner is None:
        owner = next(c for _n, c in inspect.getmembers(scene_compare, inspect.isclass) if hasattr(c, name))
    fn = getattr(owner, name, None)
    if fn is None:  # a function that was renamed: the list must follow
        check(f"{getattr(owner, '__name__', owner)}.{name} exists", False)
        continue
    src = inspect.getsource(fn)
    check(f"{getattr(owner, '__name__', owner)}.{name} asks the gate", any(m in src for m in MARKS))
# the import pipeline and the movie import branch on the mode instead
check("_import_one branches on file handling", "file_handling.enabled(" in inspect.getsource(file_importer._import_one))
import film_import
check("film import_downloaded branches on file handling", "file_handling.enabled(" in inspect.getsource(film_import.import_downloaded))

# ---- behaviour: off refuses, a plan is still made
S = {"file_handling": "off", "whisparr_root_folder_path": "/data", "scene_folder_format": "scenes/{Studio Title}/{Scene Title}", "scene_naming_format": "{Scene Title}"}
class Stash:
    def _graphql(self, *a, **k): return {"plugins": []}
o = object.__new__(library_organize.Organizer); o.stash = Stash(); o.setting = lambda k: S.get(k, ""); o.queue_guard = lambda force=False: None
g = o.move_guard()
check("off: move_guard refuses with the switch-on text", g and "File handling is off" in g["error"] and g["renamers"] == [])
check("Organize library Apply is refused", "File handling is off" in (o.apply("s1", [1]).get("error") or ""))
check("Organize movies Apply is refused", "File handling is off" in (o.movies_apply(["f1"]).get("error") or ""))
S["file_handling"] = "on"
check("on: the gate is open (no other renamer)", o.move_guard() is None)
S["file_handling"] = ""
check("not answered: the gate is open", o.move_guard() is None)
# ---- settings validation and the safety report
from fastapi import HTTPException  # noqa: E402
from db import Database  # noqa: E402
import history, renamer_check  # noqa: E402
from routers import settings as rs  # noqa: E402
db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
history._db = None
history.init(db)
rs.init_settings_router(db)
def put(key, v):
    try:
        return rs.set_one(key, {"value": v})
    except HTTPException as e:
        return e
bad = lambda r: isinstance(r, HTTPException) and r.status_code == 400  # noqa: E731
check("file_handling accepts on / off / empty only", put("file_handling", "on") == {"ok": True} and put("file_handling", "off") == {"ok": True} and put("file_handling", "") == {"ok": True} and bad(put("file_handling", "maybe")))
check("upgrade_placement accepts target / inbox only", put("upgrade_placement", "inbox") == {"ok": True} and put("upgrade_placement", "target") == {"ok": True} and bad(put("upgrade_placement", "x")))
check("inbox_folder: empty or an absolute folder without .., at least two levels", put("inbox_folder", "") == {"ok": True} and put("inbox_folder", "/data/srm-inbox") == {"ok": True}
      and bad(put("inbox_folder", "relative/x")) and bad(put("inbox_folder", "/data/../etc")) and bad(put("inbox_folder", "/data")))
put("file_handling", "off")
check("the Organized hook cannot be 'on' while file handling is off; preview and off can", bad(put("organized_hook", "on")) and put("organized_hook", "preview") == {"ok": True})
put("file_handling", "on")
check("...and can when it is on", put("organized_hook", "on") == {"ok": True})
class Libs:
    paths = ["/data/scenes", "/data/Movies"]
    def _graphql(self, q, v):
        if "stashes" in q: return {"configuration": {"general": {"stashes": [{"path": p} for p in self.paths]}}}
        return {"plugins": []}
class LibsWithInbox(Libs):
    paths = ["/data/scenes", "/data/Movies", "/data/srm-inbox"]
rep = renamer_check.sanity(LibsWithInbox(), lambda k: {**S, "file_handling": "off"}.get(k, ""))
text = " | ".join(i["text"] for i in rep["issues"])
check("sanity: file handling off is a warning that says Apply is refused; the inbox beside the scenes folder, added as a library, is fine", rep["file_handling"]["mode"] == "off" and "Apply is refused" in text and "inbox (/data/srm-inbox) is inside a Stash library" in text)
rep = renamer_check.sanity(Libs(), lambda k: {**S, "file_handling": "off"}.get(k, ""))
text = " | ".join(i["text"] for i in rep["issues"])
check("sanity: the default inbox is not inside the scenes folder, and the warning tells to add it as a Stash library", rep["file_handling"]["inbox"] == "/data/srm-inbox" and "Add it as a library folder in Stash" in text)
rep = renamer_check.sanity(Libs(), lambda k: {**S, "file_handling": "off", "inbox_folder": "/data/other/in"}.get(k, ""))
check("sanity: an inbox outside every library is reported", "is not inside any Stash library" in " | ".join(i["text"] for i in rep["issues"]))
rep = renamer_check.sanity(Libs(), lambda k: {**S, "file_handling": "on"}.get(k, ""))
check("sanity: on: nothing about the inbox", rep["file_handling"]["mode"] == "on" and "inbox" not in " | ".join(i["text"] for i in rep["issues"]))
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
