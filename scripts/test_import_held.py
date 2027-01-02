"""Tests (v0.268.0): a file of a scene the library has already -- keep the library file, or replace it. Fakes and temp files, no network.
Run:  venv/bin/python scripts/test_import_held.py"""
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

def make(path, text):  # noqa: E302
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)

class Stash:  # noqa: E302
    def __init__(self, old, new):
        self.files = {"1": [{"id": "fo", "path": old}], "2": [{"id": "fn", "path": new}]}
        self.calls = []
    def scene_files(self, sid): return self.files.get(str(sid))
    def destroy_scene(self, sid, delete_file=False): self.calls.append(("destroy", sid, delete_file))
    def merge_scene_into(self, src, dst):
        self.calls.append(("merge", src, dst))
        self.files[dst] += self.files.pop(src)
    def set_primary_file(self, sid, fid): self.calls.append(("primary", sid, fid))
    def clean_paths(self, paths): self.calls.append(("clean",))
    def wait_for_job(self, *a, **k): pass
    def find_scene_by_path(self, path): return {"id": "1"}

def setup(old_name, new_name="new.mp4"):  # noqa: E302
    tmp = tempfile.mkdtemp()
    old, new = f"{tmp}/lib/{old_name}", f"{tmp}/in/{new_name}"
    target = f"{tmp}/lib/Scene.mp4"
    make(old, "old"); make(new, "new")
    imp = object.__new__(Importer)
    imp.stash, binned = Stash(old, new), []
    imp.to_local = lambda p: p
    imp.queue_guard = lambda force: None
    imp.renamer_guard = lambda *a: None
    imp.setting = lambda k: ""
    imp.recycle = lambda p, ref=None: (binned.append(open(p).read()), os.remove(p))
    imp._scenes_in = lambda root: [{"id": "2"}]
    item = {"scene_id": "2", "held_id": "1", "path": new, "new_path": target, "title": "Scene", "how": "held", "stashdb_id": None}
    imp._analyse_scenes = lambda root, scenes: {"items": [dict(item)]}
    imp._cleanup_dirs = lambda dirs: []
    imp._in_movie_roots = lambda p: False
    imp._backup_scene = lambda sid, why: None
    imp._scan_and_wait = lambda folders: None
    imp._record_move = lambda a, b: None
    imp._watch_drift = lambda items: None
    def move(it):
        os.replace(it["path"], it["new_path"])
        return os.path.dirname(it["path"])
    imp._move_one = move
    return imp, binned, old, new, target

imp, binned, old, new, target = setup("Scene.mpg")
r = imp.resolve_held("/x", "2", "keep")
check("keep: only the new file is recycled", binned == ["new"] and os.path.exists(old) and not os.path.exists(new))
check("keep: the new scene entry goes, no file deletion by Stash", imp.stash.calls == [("destroy", "2", False)] and r["done"])

for old_name in ("Scene.mpg", "Scene.mp4"):
    imp, binned, old, new, target = setup(old_name)
    r = imp.resolve_held("/x", "2", "replace")
    check(f"replace {old_name}: old file recycled, new one at the target",
          binned == ["old"] and open(target).read() == "new" and not r.get("error"))
    check(f"replace {old_name}: merged into the library scene, new file primary, then clean",
          imp.stash.calls == [("merge", "2", "1"), ("primary", "1", "fn"), ("clean",)])

imp, binned, old, new, target = setup("Scene.mpg")
os.remove(old)
check("library file missing: nothing changed", imp.resolve_held("/x", "2", "keep").get("error") and binned == [] and os.path.exists(new))
imp, binned, old, new, target = setup("Scene.mpg")
make(target, "other")
check("target taken by another file: nothing changed", imp.resolve_held("/x", "2", "replace").get("error") and binned == [] and imp.stash.calls == [])

# Review: Identify Scene (v0.292.0): the provider scene is chosen by the user, and "both" keeps the two files in one scene
imp, binned, old, new, target = setup("Scene.mpg")
r = imp.resolve_held("/x", "2", "both")
check("both: merged, nothing recycled, primary and files untouched",
      r.get("done") and binned == [] and imp.stash.calls == [("merge", "2", "1")] and os.path.exists(old) and os.path.exists(new))
imp, binned, old, new, target = setup("Scene.mpg")
imp._scenes_in = lambda root: [{"id": "2", "title": "", "files": [{"id": "fn", "path": new}]}]
imp._analyse_scenes = lambda root, scenes: (_ for _ in ()).throw(AssertionError("a chosen match needs no folder analysis"))
imp._is_vr = lambda s, f, root: False
imp._plan_target = lambda item, s, f: item.update(new_path=target, title="Scene")
imp.endpoint_of = lambda k: "ep"
imp.stash.find_scene_by_stashdb_id = lambda pid, ep: {"id": "1"} if pid == "S" else None
r = imp.resolve_held("/x", "2", "replace", match=("theporndb", "S"))
check("chosen match: replace works without the folder analysis", not r.get("error") and binned == ["old"] and open(target).read() == "new")
imp, binned, old, new, target = setup("Scene.mpg")
imp._scenes_in = lambda root: [{"id": "2", "title": "", "files": [{"id": "fn", "path": new}]}]
imp._is_vr = lambda s, f, root: False
imp._plan_target = lambda item, s, f: None
imp.endpoint_of = lambda k: "ep"
imp.stash.find_scene_by_stashdb_id = lambda pid, ep: None
check("chosen match nobody holds: refused, nothing changed", imp.resolve_held("/x", "2", "keep", match=("stashdb", "Z")).get("error") and binned == [])

print("\nFAILED: " + ", ".join(FAILS) if FAILS else "\nall ok")
sys.exit(1 if FAILS else 0)
