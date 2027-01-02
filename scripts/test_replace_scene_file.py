"""Queue > Failed "Replace my file": the new file takes the place of the library scene's own file (v0.325.4): merged into the scene, primary, the
old file to the recycle bin, its Stash entry dropped. Refused, with nothing changed, for a scene with several files."""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import file_identity, upgrades  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

d = tempfile.mkdtemp()
OLD_LOCAL = os.path.join(d, "old.mp4")
OLD_DATA = os.urandom(200 * 1024)  # real bytes: a file is confirmed by its size and hash
with open(OLD_LOCAL, "wb") as _f: _f.write(OLD_DATA)
OLD_HASH = file_identity.oshash(OLD_LOCAL)

class Stash:
    def __init__(self, files, fail_merge=False):
        self.files, self.fail_merge, self.log = files, fail_merge, []
    def scene_files_detail(self, sid):
        return [dict(f) for f in self.files[str(sid)]] if str(sid) in self.files else None
    def merge_scene_into(self, src, dst):
        self.log.append(("merge", src, dst))
        if self.fail_merge: raise RuntimeError("stash said no")
        self.files[str(dst)] = self.files[str(dst)] + self.files.pop(str(src))
    def set_primary_file(self, sid, fid): self.log.append(("primary", sid, fid))
    def destroy_files(self, ids): self.log.append(("destroy", tuple(ids))); return True
    def clean_paths(self, paths): self.log.append(("clean", tuple(paths)))
    def scan_paths(self, paths): self.log.append(("scan", tuple(paths)))

recycled = []
to_local = lambda p: OLD_LOCAL if p == "/data/old.mp4" else "/nonexistent" + p
recycle = lambda local, info: recycled.append((local, info))
def files(old_scene_files):
    return {"5": old_scene_files, "77": [{"id": "n1", "path": "/data/new.mp4", "size": 9, "fingerprints": []}]}

st = Stash(files([{"id": "o1", "path": "/data/old.mp4", "size": len(OLD_DATA), "fingerprints": [("oshash", OLD_HASH)]}]))
res = upgrades.replace_scene_file(st, to_local, recycle, "stashdb", "P1", "5", "77", "n1")
check("merged into the library scene, the new file primary, the old entry dropped",
      st.log == [("merge", "77", "5"), ("primary", "5", "n1"), ("destroy", ("o1",))])
check("the old file went to the recycle bin with what restoring needs", res["recycled"] == ["/data/old.mp4"] and recycled[0][0] == OLD_LOCAL
      and recycled[0][1]["stash_scene_id"] == "5" and recycled[0][1]["provider_scene_id"] == "P1" and recycled[0][1]["fingerprints"] == [("oshash", OLD_HASH)])

st = Stash(files([{"id": "o1", "path": "/data/old.mp4"}, {"id": "o2", "path": "/data/old2.mp4"}]))
try:
    upgrades.replace_scene_file(st, to_local, recycle, "stashdb", "P1", "5", "77", "n1"); ok = False
except RuntimeError as e:
    ok = "several files" in str(e)
check("a scene with several files is refused before anything is changed", ok and st.log == [])

st = Stash(files([{"id": "o1", "path": "/data/old.mp4"}]), fail_merge=True)
before = len(recycled)
try:
    upgrades.replace_scene_file(st, to_local, recycle, "stashdb", "P1", "5", "77", "n1"); ok = False
except RuntimeError:
    ok = True
check("a failed merge retires nothing", ok and len(recycled) == before and ("primary", "5", "n1") not in st.log)

st = Stash(files([{"id": "o1", "path": "/data/gone.mp4", "size": 3, "fingerprints": [("oshash", "aa")]}]))
res = upgrades.replace_scene_file(st, to_local, recycle, "stashdb", "P1", "5", "77", "n1")
check("an old file that is not on disk is reported, not recycled, and its entry stays in the scene", res["recycled"] == [] and res["missing"] == ["/data/gone.mp4"]
      and ("destroy", ("o1",)) not in st.log)

try:
    upgrades.replace_scene_file(Stash({}), to_local, recycle, "stashdb", "P1", "5", "77", "n1"); ok = False
except RuntimeError:
    ok = True
check("a library scene Stash does not know is refused", ok)
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
