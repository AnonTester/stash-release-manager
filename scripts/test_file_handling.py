"""Tests (v0.339.0, api/file_handling.py): with file handling "on" (or not answered yet) a finished download is named and moved into the library as always; with it
"off" the download goes to the inbox -- one folder per download named after the release (" (2)" when taken), the file under its own name (the release title when the
name is obfuscated), subtitles along and nothing else -- and an upgrade goes next to the file it replaces (or stays in the inbox, by setting). The helpers and the empty-
folder sweep. No network. Run: venv/bin/python scripts/test_file_handling.py"""
import atexit, os, shutil, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
TMP = tempfile.mkdtemp()
atexit.register(shutil.rmtree, TMP, True)
os.environ["DATA_DIR"] = TMP
import file_handling as fh, file_importer as fi, history, release_repo  # noqa: E402
from db import Database  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

# ---- helpers
S = {"whisparr_root_folder_path": "/data/", "scene_folder_format": "scenes/{Studio Title}/{Scene Title}"}
get = lambda k: S.get(k, "")  # noqa: E731
check("not answered = on, 'on' = on, 'off' = off", fh.mode(get) == "on" and fh.enabled(get) and not fh.answered(get)
      and fh.mode(lambda k: {"file_handling": "off"}.get(k, "")) == "off" and fh.answered(lambda k: "off" if k == "file_handling" else ""))
_db = Database(os.path.join(TMP, "seed.sqlite3"))
fh.seed_new_install(_db)
with _db.connect() as c:
    c.execute("UPDATE setting SET value = 'on' WHERE key = 'file_handling'")
fh.seed_new_install(_db)  # a second call (or an existing choice) never overwrites
with _db.connect() as c:
    _v = c.execute("SELECT value FROM setting WHERE key = 'file_handling'").fetchone()["value"]
_db2 = Database(os.path.join(TMP, "seed2.sqlite3"))
fh.seed_new_install(_db2)
with _db2.connect() as c:
    _v2 = c.execute("SELECT value FROM setting WHERE key = 'file_handling'").fetchone()["value"]
check("a new installation starts with file handling off; an existing choice is never overwritten", _v == "on" and _v2 == "off")
check("refusal: none while on, a text that says where to switch it on while off", fh.refusal(get) is None and "Settings > Import & Naming > File handling" in fh.refusal(lambda k: "off" if k == "file_handling" else "")["error"])
check("default inbox: beside the scenes folder, directly below the library root", fh.default_inbox(get) == "/data/srm-inbox" and fh.inbox_remote(get) == "/data/srm-inbox")
check("a chosen inbox wins", fh.inbox_remote(lambda k: {"inbox_folder": "/data/Other/in/", "whisparr_root_folder_path": "/data"}.get(k, "")) == "/data/Other/in")
check("inbox on this machine; None when it is not below the root or has ..", fh.inbox_local(get, "/mnt/m") == "/mnt/m/srm-inbox"
      and fh.inbox_local(lambda k: {"inbox_folder": "/elsewhere/in", "whisparr_root_folder_path": "/data"}.get(k, ""), "/mnt/m") is None
      and fh.inbox_local(lambda k: {"inbox_folder": "/data/../x", "whisparr_root_folder_path": "/data"}.get(k, ""), "/mnt/m") is None)
check("obfuscated: no shared word", fh.is_obfuscated("a8f7c3d2e1.mkv", "Some Studio - Nice Title 1080p") and not fh.is_obfuscated("Some.Studio.Nice.Title.mkv", "Some Studio - Nice Title 1080p")
      and not fh.is_obfuscated("x.mkv", None))
check("file name: its own unless obfuscated", fh.file_name_for("Some.Studio.Nice.Title.mkv", "Some Studio - Nice Title") == "Some.Studio.Nice.Title.mkv"
      and fh.file_name_for("a8f7c3d2.mkv", "Some Studio: Nice Title?") == "Some Studio Nice Title.mkv")
check("a long title is fitted to a folder name", len(fh._safe_name("x" * 400).encode()) <= 200)
d = tempfile.mkdtemp(dir=TMP)
os.makedirs(os.path.join(d, "Rel One"))
check("folder name taken: (2), (3)", fh.unique_folder(d, "Rel One", "f").endswith("Rel One (2)") and (os.makedirs(os.path.join(d, "Rel One (2)")) or True)
      and fh.unique_folder(d, "Rel One", "f").endswith("Rel One (3)") and fh.unique_folder(d, "", "fallback").endswith("fallback"))
check("a subtitle follows the video's new name, others keep theirs", fh.subtitle_target_name("a.en.srt", "a.mkv", "New.mkv") == "New.en.srt" and fh.subtitle_target_name("other.srt", "a.mkv", "New.mkv") == "other.srt")
inbox = os.path.join(TMP, "sweep"); os.makedirs(os.path.join(inbox, "A", "deep")); os.makedirs(os.path.join(inbox, "B")); open(os.path.join(inbox, "B", "f.mkv"), "w").write("x")
removed = fh.sweep_inbox(inbox)
check("sweep: empty folders go (also nested), a folder with a file and the inbox itself stay", not os.path.exists(os.path.join(inbox, "A")) and os.path.exists(os.path.join(inbox, "B", "f.mkv"))
      and os.path.isdir(inbox) and len(removed) == 2)
check("sweep: a missing inbox is fine", fh.sweep_inbox(os.path.join(TMP, "nope")) == [] and fh.sweep_inbox(None) == [])

# ---- the import itself
db = Database(os.path.join(TMP, "t.sqlite3"))
history._db = None
history.init(db)
MEDIA, DL = os.path.join(TMP, "media"), os.path.join(TMP, "dl")
os.makedirs(MEDIA); os.makedirs(DL)
fi.unreadable = lambda *a, **k: None
fi._maybe_reencode = lambda *a, **k: None
fi._reject_unwanted_resolution = lambda *a, **k: None
fi._studio_name_for_naming = lambda *a, **k: None
fi.quality_detect.detect_quality = lambda *a, **k: "WEBDL-1080p"

class Provider:
    def get_scene_detail(self, sid): return {"title": "Nice Title", "date": "2020-01-02", "studio": {"name": "Some Studio"}, "performers": []}
class Stash:
    scanned = []
    def scan_paths(self, paths): self.scanned += paths
    def _graphql(self, *a, **k): return {"findScenes": {"scenes": []}}
    def find_scene_by_path(self, p): return None
stash = Stash()

def setting(key, value):
    with db.connect() as conn:
        conn.execute("INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value", (key, value))

def add_release(sid, grabbed, upgrade_of=None):
    with db.connect() as conn:
        conn.execute("""INSERT INTO release (provider, scene_stashdb_id, entity_type, entity_stashdb_id, title, scene_created, scene_date, studio_name, status, discovered_at,
                        grabbed_title, upgrade_of) VALUES ('stashdb', ?, 'studio', 'e', 'Nice Title', '2020-01-01T00:00:00Z', '2020-01-02', 'Some Studio', 'sent_to_whisparr',
                        datetime('now'), ?, ?)""", (sid, grabbed, upgrade_of))

def download(folder, files):
    base = os.path.join(DL, folder)
    os.makedirs(base, exist_ok=True)
    for name in files:
        p = os.path.join(base, name); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write("data-" + name)
    return {"output_path": "/downloads/" + folder}

def run(sid, src):
    return fi._import_one(db, stash, Provider(), src, "/downloads", DL, "/data", MEDIA, "{Scene Title} - {Release Date} {Quality Full}", "scenes/{Studio Title}/{Scene Title}",
                          False, os.path.join(TMP, "recycle"), False, "755", "", lambda p: Provider(), sid, "stashdb")
rel = lambda p: os.path.relpath(p, MEDIA)

# on (not answered): as always
add_release("s1", "Some.Studio.Nice.Title.1080p")
r = run("s1", download("d1", ["Some.Studio.Nice.Title.1080p.mp4", "info.nfo"]))
check("not answered: named into the library's folder scheme", r["status"] == "moved_unverified" and r["path"] == "/data/scenes/Some Studio/Nice Title/Nice Title - 2020-01-02 WEBDL-1080p.mp4"
      and os.path.exists(os.path.join(MEDIA, "scenes/Some Studio/Nice Title/Nice Title - 2020-01-02 WEBDL-1080p.mp4")))

# off: inbox
setting("file_handling", "off")
add_release("s2", "Some.Studio.Nice.Title.Other.1080p")
r = run("s2", download("d2", ["Some.Studio.Nice.Title.Other.1080p.mp4", "Some.Studio.Nice.Title.Other.1080p.en.srt", "info.nfo", "Sample/sample.mp4", "cover.jpg"]))
folder = os.path.join(MEDIA, "srm-inbox/Some.Studio.Nice.Title.Other.1080p")
check("off: one folder named after the release, inside the scenes library, the file under its own name", r["status"] == "moved_unverified"
      and r["path"] == "/data/srm-inbox/Some.Studio.Nice.Title.Other.1080p/Some.Studio.Nice.Title.Other.1080p.mp4" and os.path.isfile(os.path.join(folder, "Some.Studio.Nice.Title.Other.1080p.mp4")))
check("off: the subtitle comes along, nothing else of the download does", sorted(os.listdir(folder)) == ["Some.Studio.Nice.Title.Other.1080p.en.srt", "Some.Studio.Nice.Title.Other.1080p.mp4"])
check("off: the scan is asked for the inbox file", "/data/srm-inbox/Some.Studio.Nice.Title.Other.1080p/Some.Studio.Nice.Title.Other.1080p.mp4" in stash.scanned)
check("off: the download folder is cleaned up as before", not os.path.exists(os.path.join(DL, "d2")))
add_release("s3", "Some.Studio.Nice.Title.Other.1080p")
r = run("s3", download("d3", ["Some.Studio.Nice.Title.Other.1080p.mp4"]))
check("off: a second download with the same release name gets (2), the first stays untouched", r["path"].startswith("/data/srm-inbox/Some.Studio.Nice.Title.Other.1080p (2)/")
      and os.path.isfile(os.path.join(folder, "Some.Studio.Nice.Title.Other.1080p.mp4")))
add_release("s4", "Some Studio - Nice Title 4 (2020)")
r = run("s4", download("d4", ["q8w7e6r5t4.mkv"]))
check("off: an obfuscated file name is replaced by the release title", r["path"] == "/data/srm-inbox/Some Studio - Nice Title 4 (2020)/Some Studio - Nice Title 4 (2020).mkv")

# upgrades
os.makedirs(os.path.join(MEDIA, "scenes/Some Studio/Old Place")); open(os.path.join(MEDIA, "scenes/Some Studio/Old Place/Old - 720p.mp4"), "w").write("old")
add_release("s5", "Some.Studio.Nice.Title.2160p", upgrade_of="/data/scenes/Some Studio/Old Place/Old - 720p.mp4")
r = run("s5", download("d5", ["Some.Studio.Nice.Title.2160p.mp4"]))
check("off, upgrade (default placement): next to the file it replaces", r["path"] == "/data/scenes/Some Studio/Old Place/Some.Studio.Nice.Title.2160p.mp4"
      and os.path.exists(os.path.join(MEDIA, "scenes/Some Studio/Old Place/Old - 720p.mp4")))
setting("upgrade_placement", "inbox")
add_release("s6", "Some.Studio.Nice.Title.4320p", upgrade_of="/data/scenes/Some Studio/Old Place/Old - 720p.mp4")
r = run("s6", download("d6", ["Some.Studio.Nice.Title.4320p.mp4"]))
check("off, upgrade placement 'inbox': stays in the inbox", r["path"].startswith("/data/srm-inbox/Some.Studio.Nice.Title.4320p/"))
setting("upgrade_placement", "target")

# an inbox outside the root: nothing moves
setting("inbox_folder", "/elsewhere/inbox")
add_release("s7", "Some.Studio.Nice.Title.Three.1080p")
src = download("d7", ["Some.Studio.Nice.Title.Three.1080p.mp4"])
r = run("s7", src)
check("inbox not below the library root: the import fails with the reason, the download is untouched", r["status"] == "failed" and "not below the library root" in r["error"]
      and os.path.exists(os.path.join(DL, "d7", "Some.Studio.Nice.Title.Three.1080p.mp4")))
setting("inbox_folder", "")

# switched back on: naming again
setting("file_handling", "on")
add_release("s8", "Some.Studio.Nice.Title.Again.1080p")
r = run("s8", download("d8", ["Some.Studio.Nice.Title.Again.1080p.mp4"]))
check("on again: the library scheme", r["path"] == "/data/scenes/Some Studio/Nice Title/Nice Title - 2020-01-02 WEBDL-1080p.mp4")
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
