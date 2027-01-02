"""Tests (v0.338.0): a kept file nobody could identify ("Other video, keep file") had the name of the scene it was downloaded for; its Stash scene now gets the
release's own name, normalised (dots/underscores -> spaces), unless its title was changed by hand. Run: venv/bin/python scripts/test_kept_file_title.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import file_importer as fi, file_naming  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

for raw, want in (("Some.Studio.-.Some.Scene.Name.4", "Some Studio - Some Scene Name 4"), ("Some_Show_Part_2.mkv", "Some Show Part 2"),
                  ("Film.Vol.1.5.Extra", "Film Vol 1.5 Extra"), ("  A..B  ", "A B"), ("", ""), (None, "")):
    check(f"normalised: {raw!r}", file_naming.normalise_release_title(raw) == want)

BASE = "Wanted Scene - 2020-01-01 WEBDL-1080p.mp4"
class Stash:
    def __init__(self, title, boom=False): self.title, self.boom, self.updates = title, boom, []
    def _graphql(self, q, v): return {"findScene": {"title": self.title, "files": [{"basename": BASE}]}}
    def update_scene(self, fields):
        if self.boom: raise RuntimeError("down")
        self.updates.append(fields)
for title, auto in (("Wanted Scene - 2020-01-01 WEBDL-", True), ("Wanted Scene - 2020-01-01 WEBDL-1080p", True), ("", True), ("Wanted Scene", False),
                    ("Wanted Scene - 2020-01-01", False), ("Something I typed", False)):
    check(f"automatic title {title!r}: {auto}", fi._title_is_automatic(title, BASE) is auto)
s = Stash("Wanted Scene - 2020-01-01 WEBDL-")
check("the file-name title is replaced by the release's name", fi._name_kept_file_after_release(s, "7", "Jane.Doe.Studio.-.Some.Scene.4") == "Jane Doe Studio - Some Scene 4"
      and s.updates == [{"id": "7", "title": "Jane Doe Studio - Some Scene 4"}])
s = Stash("Something I typed")
check("a title someone chose is left alone", fi._name_kept_file_after_release(s, "7", "Release.Name") is None and not s.updates)
s = Stash("Wanted Scene - 2020-01-01 WEBDL-")
check("no release name: nothing to set", fi._name_kept_file_after_release(s, "7", "") is None and not s.updates)
check("a failing update does not break the keep", fi._name_kept_file_after_release(Stash("", boom=True), "7", "Release.Name") is None)
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
