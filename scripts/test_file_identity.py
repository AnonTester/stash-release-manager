"""Tests (v0.339.1): a library file is identified by Stash file id + size + hash, not by its name. confirm() / locate() / rename_checked(), the recycle
choke point (file_importer._recycle_existing_target), the renames of library_rename and the Organize move, and finish_replacements().
No network, throw-away DB and folders.  Run:  venv/bin/python scripts/test_file_identity.py"""
import atexit
import json, os, shutil, struct, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import file_identity as fi  # noqa: E402
import file_importer  # noqa: E402
import history, upgrades  # noqa: E402
from db import Database  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)

ROOT = tempfile.mkdtemp()
atexit.register(shutil.rmtree, ROOT, True)
def write(rel, data):
    path = os.path.join(ROOT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f: f.write(data)
    return path
def ref_of(path, file_id="f1", size=True, **fps):
    return {"file_id": file_id, "path": "/data/" + os.path.relpath(path, ROOT), "size": os.path.getsize(path) if size else None,
            "fingerprints": fps or {"oshash": fi.oshash(path)}}
to_local = lambda p: ROOT + p[len("/data"):]

A, B = os.urandom(300 * 1024), os.urandom(300 * 1024)  # same size, different content
a = write("scenes/S/One.mp4", A)

# oshash: the algorithm of Stash (size + little-endian 64-bit words of the first and last 64 KiB)
def reference_oshash(data):
    h = len(data)
    for chunk in (data[:65536], data[-65536:]):
        h += sum(struct.unpack("<8192Q", chunk))
    return "%016x" % (h & 0xFFFFFFFFFFFFFFFF)
check("oshash is Stash's oshash", fi.oshash(a) == reference_oshash(A))
small = write("scenes/S/tiny.mp4", b"x" * 1000)
check("a file under 128 KiB has no oshash (md5 is used)", fi.oshash(small) is None)

# confirm
check("confirm: same size and oshash", fi.confirm(a, ref_of(a))[0])
other = write("scenes/S/Other.mp4", B)
check("confirm: same size, other content -> NOT the file", not fi.confirm(other, ref_of(a))[0])
check("confirm: other size -> NOT the file", not fi.confirm(a, {**ref_of(a), "size": 5})[0])
check("confirm: no hash in the record -> the size alone never confirms", not fi.confirm(a, ref_of(a, oshash=None, **{"md5": None}) | {"fingerprints": {}})[0])
check("... except for a rename of a file Stash has no hash of yet", fi.confirm(a, {**ref_of(a), "fingerprints": {}}, hash_optional=True)[0])
check("confirm: missing file", not fi.confirm(os.path.join(ROOT, "nope.mp4"), ref_of(a))[0])
import hashlib
check("confirm: a small file by md5", fi.confirm(small, {"size": 1000, "fingerprints": {"md5": hashlib.md5(b"x" * 1000).hexdigest()}})[0]
      and not fi.confirm(small, {"size": 1000, "fingerprints": {"md5": "0" * 32}})[0])
check("make_ref takes pairs, dicts and a fingerprint dict", fi.make_ref({"id": 7, "path": "/p", "size": 1, "fingerprints": [("oshash", "aa"), ("phash", "bb")]})["fingerprints"] == {"oshash": "aa", "phash": "bb"}
      and fi.make_ref({"id": 7, "path": "/p", "fingerprints": [{"type": "MD5", "value": "cc"}]})["fingerprints"] == {"md5": "cc"}
      and fi.make_ref({"id": 7, "path": "/p", "fingerprints": {"oshash": "dd"}})["fingerprints"] == {"oshash": "dd"})

# locate
ref = ref_of(a)
check("locate: at the recorded path", fi.locate(ref, to_local)["how"] == "recorded path")
renamed = os.path.join(ROOT, "scenes/S/One.720p.2.mp4")
os.rename(a, renamed)
found = fi.locate(ref, to_local)
check("locate: renamed in the same folder -> found by size + hash", found["ok"] and found["local"] == renamed)
class Stash:
    def __init__(self, path=None, hits=()): self.path, self.hits = path, hits
    def file_path_by_id(self, fid): return self.path
    def other_files_with_oshash(self, h): return [{"path": p} for p in self.hits]
moved = write("elsewhere/Moved.mp4", A); os.remove(renamed)
check("locate: the path Stash has now for the file id", fi.locate(ref, to_local, Stash("/data/elsewhere/Moved.mp4"))["how"].startswith("the path Stash has"))
check("locate: Stash's lookup by oshash", fi.locate(ref, to_local, Stash(None, ["/data/elsewhere/Moved.mp4"]))["how"].startswith("Stash's lookup"))
check("locate: gone -> missing", fi.locate(ref, to_local)["why"] == "missing")
os.remove(moved)
d1, d2 = write("scenes/S/Copy1.mp4", A), write("scenes/S/Copy2.mp4", A)
res = fi.locate(ref, to_local)
check("locate: two different files with the same content -> ambiguous, nothing chosen", not res["ok"] and res["why"] == "ambiguous" and len(res["detail"]) == 2)
os.remove(d2); os.link(d1, d2)
check("locate: a hard link of the same file is one file", fi.locate(ref, to_local)["ok"])
os.remove(d1); os.remove(d2)
write("scenes/S/Decoy.mp4", B)
check("locate: a decoy of the same size and another hash is never taken", fi.locate(ref, to_local)["why"] == "missing")
check("locate: a record without any hash cannot be found by size", fi.locate({**ref, "fingerprints": {}}, to_local)["why"] == "unconfirmable")

# rename_checked
x = write("scenes/R/x.mp4", A)
res = fi.rename_checked(x, os.path.join(ROOT, "scenes/R/y.mp4"), ref_of(x))
check("rename_checked: the right file is renamed", res["ok"] and os.path.exists(os.path.join(ROOT, "scenes/R/y.mp4")))
y = os.path.join(ROOT, "scenes/R/y.mp4")
res = fi.rename_checked(y, os.path.join(ROOT, "scenes/R/z.mp4"), ref_of(y) | {"fingerprints": {"oshash": fi.oshash(write("scenes/R/b.mp4", B))}})
check("rename_checked: another file than Stash has there is NOT renamed", not res["ok"] and os.path.exists(y) and not os.path.exists(os.path.join(ROOT, "scenes/R/z.mp4")))

# the recycle choke point
file_importer.recycle_record_hook = None
bin_root = tempfile.mkdtemp(); atexit.register(shutil.rmtree, bin_root, True)
def recycle(path, ref=None):
    return file_importer._recycle_existing_target(path, ROOT, bin_root, {"ref": ref} if ref else None)
victim = write("scenes/V/v.mp4", A)
try:
    recycle(victim, ref_of(write("scenes/V/w.mp4", B)))
    refused = False
except fi.RecycleRefused as e:
    refused = "not confirmed" in str(e)
check("recycle: a file that is not the one Stash has is refused and stays", refused and os.path.exists(victim))
check("recycle: the confirmed file goes to the bin", recycle(victim, ref_of(victim)) is not None and not os.path.exists(victim))
legacy = write("scenes/V/legacy.mp4", B)
check("recycle: a caller with no file record works as before (path only)", recycle(legacy) is not None and not os.path.exists(legacy))

# Organize's move_one / library_rename
import library_organize, library_rename  # noqa: E402
class Stash2:
    def __init__(self, files): self.files = files
    def scene_files_detail(self, sid): return self.files
class Org(library_organize.Organizer):
    def __init__(self, stash): self.stash = stash
    def to_local(self, p): return to_local(p)
src = write("scenes/M/m.mp4", A)
rec = {"id": "f9", "path": "/data/scenes/M/m.mp4", "size": os.path.getsize(src), "fingerprints": [("oshash", fi.oshash(src))]}
item = {"scene_id": "1", "path": "/data/scenes/M/m.mp4", "new_path": "/data/scenes/M2/m.mp4"}
Org(Stash2([rec]))._move_one(dict(item))
check("organize: the confirmed file is moved", os.path.exists(os.path.join(ROOT, "scenes/M2/m.mp4")) and not os.path.exists(src))
src = write("scenes/M/n.mp4", B)  # Stash says n.mp4 is the A file
try:
    Org(Stash2([{**rec, "path": "/data/scenes/M/n.mp4"}]))._move_one({"scene_id": "1", "path": "/data/scenes/M/n.mp4", "new_path": "/data/scenes/M3/n.mp4"})
    moved_wrong = True
except FileNotFoundError as e:
    moved_wrong = "not the file Stash has" not in str(e)
check("organize: a file that is not the one Stash has at that path is not moved", not moved_wrong and os.path.exists(src))

# finish_replacements: the old file is the one with the recorded file id / hash -- the size alone is not enough
db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3")); history.init(db)
old_file = write("scenes/F/old.mp4", A); new_file = write("scenes/F/new.mp4", os.urandom(300 * 1024))
decoy = write("scenes/F/decoy.mp4", B)  # same size as the old file
def run_finish(cand_cols):
    with db.connect() as c:
        c.execute("DELETE FROM upgrade_candidate")
        c.execute("""INSERT INTO upgrade_candidate (scene_id, file_path, provider, provider_scene_id, reason, status, detail, cur_size, file_id, cur_oshash)
                     VALUES ('5', ?, 'stashdb', 'A', 'duration', 'done', ?, ?, ?, ?)""",
                  ("/data/scenes/F/old.mp4", json.dumps({"scene_id": "5", "new_path": "/data/scenes/F/new.mp4"}), os.path.getsize(old_file), *cand_cols))
    class S(Stash2):
        log = []
        def set_primary_file(self, s, f): self.log.append(("primary", f))
        def destroy_files(self, ids): self.log.append(("destroy", tuple(ids))); return True
    s = S([{"id": "f1", "path": "/data/scenes/F/old.mp4", "size": os.path.getsize(old_file), "fingerprints": [("oshash", fi.oshash(old_file))]},
           {"id": "f2", "path": "/data/scenes/F/new.mp4", "size": os.path.getsize(new_file), "fingerprints": [("oshash", fi.oshash(new_file))]},
           {"id": "f3", "path": "/data/scenes/F/decoy.mp4", "size": os.path.getsize(decoy), "fingerprints": [("oshash", fi.oshash(decoy))]}])
    s.log = []
    gone = []
    res = upgrades.finish_replacements(db, s, to_local, lambda local, info=None: (gone.append(os.path.basename(local)), os.remove(local)))
    return res, gone, s.log
res, gone, log = run_finish((None, None))
check("finish_replacements: a record with only the size is skipped -- two files have that size", not gone and res["skipped"] and "not enough" in res["skipped"][0]["why"])
res, gone, log = run_finish(("f1", None))
check("finish_replacements: recognised by the recorded Stash file id, the same-size decoy stays", gone == ["old.mp4"] and os.path.exists(decoy) and ("destroy", ("f1",)) in log)
write("scenes/F/old.mp4", A)
res, gone, log = run_finish((None, fi.oshash(os.path.join(ROOT, "scenes/F/old.mp4"))))
check("finish_replacements: or by the recorded oshash", gone == ["old.mp4"])

# the leftovers list is a GET under /upgrades/: it has to be declared before /upgrades/{cand_id}, which would take "leftovers" for an id (found live)
from routers import maintenance  # noqa: E402
gets = [r.path for r in maintenance.router.routes if getattr(r, "methods", None) and "GET" in r.methods]
check("the left-over files route is not shadowed by /upgrades/{cand_id}", gets.index("/maintenance/upgrades/leftovers") < gets.index("/maintenance/upgrades/{cand_id}"))

print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
