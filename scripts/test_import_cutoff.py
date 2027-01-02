"""Tests (v0.267.1): an import cut off between the move and Stash's scan is recognised, and a requested file that is not imported is reported.
Fakes, no network.   Run:  venv/bin/python scripts/test_import_cutoff.py"""
import atexit
import shutil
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

tmp = tempfile.mkdtemp()
atexit.register(shutil.rmtree, tmp, True)  # test files can be large, /tmp is a RAM disk
src, dst = os.path.join(tmp, "a.mp4"), os.path.join(tmp, "b.mp4")
imp = object.__new__(Importer)
imp.to_local = lambda p: p
file = {"path": src, "size": "4"}

with open(dst, "wb") as fh:
    fh.write(b"1234")
check("source gone, same size at the target: only the scan is missing", imp._moved_unscanned(file, dst))
check("another size is another file", not imp._moved_unscanned({**file, "size": 5}, dst))
check("size unknown: not assumed", not imp._moved_unscanned({"path": src}, dst))
with open(src, "wb") as fh:
    fh.write(b"1234")
check("source still there: the target is another file", not imp._moved_unscanned(file, dst))

imp.queue_guard = lambda force: None
imp.renamer_guard = lambda *a: None
imp.setting = lambda k: ""
imp._scenes_in = lambda root: [{"id": "1"}]
imp._analyse_scenes = lambda root, scenes: {"root": root, "items": [{"scene_id": "1", "kind": "review", "how": "target name already exists", "path": src, "new_path": dst}]}
seen = {}
imp._apply_items = lambda root, items, skipped=(): seen.update(items=items, skipped=skipped) or {"done": [], "failed": list(skipped)}
failed = imp.apply("/x", ["1", "2"])["failed"]
check("nothing is moved for a row that is not ready", seen["items"] == [])
check("each requested file is reported with its reason",
      [(f["scene_id"], f["reason"]) for f in failed] == [("1", "target name already exists"), ("2", "not in this folder any more")])

imp._scenes_in = lambda root: [{"id": i, "files": [{"path": p}]} for i, p in (("1", "/x/a/f.mp4"), ("2", "/x/b/c/f.mp4"), ("3", "/x/f.mp4"))]
imp._analyse_scenes = lambda root, scenes: {"ids": [s["id"] for s in scenes]}
imp.signature = lambda scenes: len(scenes)
check("only the ticked folders, each for its own files; '' = files directly in the source", imp.analyse("/x", ["b/c", ""])["ids"] == ["2", "3"] and imp.analyse("/x", ["b"])["ids"] == [])
check("no choice: everything, and the signature is always the whole source's",
      imp.analyse("/x")["ids"] == ["1", "2", "3"] and imp.analyse("/x", ["a"])["signature"] == 3)

print("\nFAILED: " + ", ".join(FAILS) if FAILS else "\nall ok")
sys.exit(1 if FAILS else 0)
