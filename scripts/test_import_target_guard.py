"""An import never replaces the library file of ANOTHER scene (v0.325.4): a download for a wanted scene is named after that scene, so every
download for it aims at the same path; a file that sits there as the library file of a different scene gets left alone, the new file takes the
next free name."""
import inspect, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import file_importer as fi  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

class Stash:
    def __init__(self, scene=None, boom=False): self.scene, self.boom, self.asked = scene, boom, []
    def find_scene_by_path(self, p):
        self.asked.append(p)
        if self.boom: raise RuntimeError("Stash is down")
        return self.scene

WANTED = "f97c79b6"
other = {"id": "5", "title": "Other Scene Title", "stash_ids": [{"endpoint": "e", "stash_id": "other-id"}], "files": []}
check("a scene tagged with another provider id holds the file: it is another scene's", fi._target_of_another_scene(Stash(other), "/data/x.mp4", WANTED) is other)
check("... the asked path is the one given", Stash(other).asked == [] and fi._target_of_another_scene(s := Stash(other), "/data/x.mp4", WANTED) and s.asked == ["/data/x.mp4"])
own = {"id": "1", "title": "Q", "stash_ids": [{"endpoint": "e", "stash_id": WANTED}], "files": []}
check("the scene of the wanted id itself: not another scene (an earlier try, replaced as before)", fi._target_of_another_scene(Stash(own), "/p", WANTED) is None)
both = {"id": "2", "title": "t", "stash_ids": [{"endpoint": "e", "stash_id": "zz"}, {"endpoint": "f", "stash_id": WANTED}], "files": []}
check("a scene that carries the wanted id among others: ours", fi._target_of_another_scene(Stash(both), "/p", WANTED) is None)
check("a scene without any provider id (an untagged earlier try): replaced as before", fi._target_of_another_scene(Stash({"id": "3", "title": "x", "stash_ids": [], "files": []}), "/p", WANTED) is None)
check("Stash knows no scene at that path: nothing to protect", fi._target_of_another_scene(Stash(None), "/p", WANTED) is None)
check("Stash cannot be asked: old behaviour, no exception", fi._target_of_another_scene(Stash(boom=True), "/p", WANTED) is None)

d = tempfile.mkdtemp()
base = os.path.join(d, "Q - 2024-05-17 WEBDL-1080p.mp4")
check("a free next name: (2)", fi._free_name_next_to(base) == os.path.join(d, "Q - 2024-05-17 WEBDL-1080p (2).mp4"))
open(base[:-4] + " (2).mp4", "w").close()
check("(2) taken: (3)", fi._free_name_next_to(base) == os.path.join(d, "Q - 2024-05-17 WEBDL-1080p (3).mp4"))

# the check sits in front of the recycling of the existing file, and changes the path that is moved to
src = inspect.getsource(fi._import_one)
check("_import_one asks before it recycles", 0 < src.index("_target_of_another_scene(") < src.index("_recycle_existing_target(target_path"))
check("... and the remote path used afterwards follows the new name", src.index("target_path = free") < src.index("remote_target_path = whisparr_root_folder_path"))
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
