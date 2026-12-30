"""v0.315.9: picture sets (name filter + pictures-only download rejected at once) and the finished-download watcher."""
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
import category_filter
import download_client_repo
import download_watch
import file_importer
import history
import release_repo
import torrent_health

fails = []
def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: fails.append(name)

# -- the name check ---------------------------------------------------------------------------------------------------------------
check("IMAGESET in a release name", category_filter.is_picture_set("Studio.13.10.24.Some.Name.Title.XXX.IMAGESET-GRP"))
check("PICSET / PHOTOSET / Photo.Set / picture set", all(category_filter.is_picture_set(t) for t in ("A.PICSET.B", "A.PHOTOSET-X", "A Photo.Set B", "a picture set b")))
check("a video name is not a picture set", not any(category_filter.is_picture_set(t) for t in (
    "Studio.20.01.01.Name.Title.XXX.1080p.MP4-GRP", "Motion.Pictures.XXX.1080p", "Studio.Imagesetter.XXX", "Photoshoot.Sets", "", None)))

items = [{"title": "Studio.21.01.01.A.B.XXX.IMAGESET-GRP", "categories": [{"id": 6000}]},
         {"title": "Studio.21.01.01.A.B.XXX.1080p-GRP", "categories": [{"id": 6000}]},
         {"title": "Other.Release.XXX.1080p", "categories": [{"id": 6060}]}]
kept = category_filter.drop_excluded(items, {6050, 6060})
check("Imageset off: the name and the category drop it, the video stays", [i["title"] for i in kept] == ["Studio.21.01.01.A.B.XXX.1080p-GRP"])
kept = category_filter.drop_excluded(items, {6050})
check("Imageset on: nothing is dropped by name", len(kept) == 3)
check("no switches: untouched", category_filter.drop_excluded(items, set()) == items)

# -- pictures_only ----------------------------------------------------------------------------------------------------------------
def make(root, names):
    os.makedirs(root, exist_ok=True)
    for n in names:
        open(os.path.join(root, n), "wb").write(b"x")
    return root

with tempfile.TemporaryDirectory() as tmp:
    check("jpgs + nfo: pictures only", file_importer.pictures_only(make(os.path.join(tmp, "a"), ["1.jpg", "2.JPEG", "set.nfo"])))
    check("a video among the pictures: not pictures only", not file_importer.pictures_only(make(os.path.join(tmp, "b"), ["1.jpg", "v.mp4"])))
    check("an archive that is not unpacked: still waited for", not file_importer.pictures_only(make(os.path.join(tmp, "c"), ["1.jpg", "x.rar"])))
    check("an unfinished file: still waited for", not file_importer.pictures_only(make(os.path.join(tmp, "d"), ["1.jpg", "v.mp4.!qB"])))
    check("an empty folder: not pictures only", not file_importer.pictures_only(make(os.path.join(tmp, "e"), [])))
    check("a missing folder: not pictures only", not file_importer.pictures_only(os.path.join(tmp, "nope")))
    check("only harmless files, no picture: not pictures only", not file_importer.pictures_only(make(os.path.join(tmp, "f"), ["a.nfo"])))
    check("pictures in a subfolder count", file_importer.pictures_only(make(os.path.join(tmp, "g", "sub"), ["1.png"]) and os.path.join(tmp, "g")))

    # -- the rejection ------------------------------------------------------------------------------------------------------------
    rec = {"blocked": [], "job": [], "err": [], "hist": []}
    release_repo.list_rows_for_scene = lambda db, p, s: [{"grabbed_title": "X.IMAGESET-GRP"}]
    release_repo.add_review_rejected_title = lambda db, p, s, t, exact=False: rec["blocked"].append((p, s, t, exact))
    release_repo.set_download_job_for_scene = lambda db, p, s, c, j: rec["job"].append((p, s, c, j))
    release_repo.set_import_error_for_scene = lambda db, p, s, code, d: rec["err"].append((code, d))
    history.scene = lambda *a, **k: rec["hist"].append(a)

    folder = make(os.path.join(tmp, "set1"), ["1.jpg", "2.jpg"])
    out = file_importer._reject_pictures_only(None, "stashdb", "s1", folder, keep_source=True)
    check("torrent: failed at once, exact name blocklisted, job cleared", out["status"] == "failed" and rec["blocked"] == [("stashdb", "s1", "X.IMAGESET-GRP", True)]
          and rec["job"] == [("stashdb", "s1", None, None)] and rec["err"][0][0] == "pictures_only")
    check("torrent: the pictures stay in the client's folder", os.path.exists(os.path.join(folder, "1.jpg")))
    check("the History says why", "only pictures" in rec["hist"][0][2] and "stays in the client" in rec["hist"][0][2])

    folder = make(os.path.join(tmp, "set2"), ["1.jpg", "2.jpg"])
    file_importer._reject_pictures_only(None, "stashdb", "s2", folder, keep_source=False)
    check("usenet: the pictures and the empty folder are removed", not os.path.exists(folder))

# -- the watcher ------------------------------------------------------------------------------------------------------------------
class Db:
    def __init__(self):
        self.c = sqlite3.connect(":memory:"); self.c.row_factory = sqlite3.Row
        self.c.execute("CREATE TABLE film_want (download_client_id INTEGER, download_job_id TEXT, status TEXT)")
    def connect(self):
        c = self.c
        class Ctx:
            def __enter__(s): return c
            def __exit__(s, *a): c.commit()
        return Ctx()

H1, H2 = "a" * 40, "b" * 40
QB = {"id": 1, "type": "qbittorrent", "name": "qb"}
SAB = {"id": 2, "type": "sabnzbd", "name": "sab", "url": "u", "api_key": "k"}
torrents = {"live": [{"hash": H1, "progress": 0.5, "state": "downloading", "content_path": ""}, {"hash": H2, "progress": 1.0, "state": "stalledUP", "content_path": "/d/x"}]}
slots = {"live": []}

class QClient:
    def get_torrents(self, hashes=None, category=None):
        if torrents["live"] is None: raise OSError("down")
        return [t for t in torrents["live"] if not hashes or t["hash"] in hashes]
class SClient:
    def get_history(self, limit=50):
        if slots["live"] is None: raise OSError("down")
        return slots["live"]

tracked = {"t": [{"client_id": 1, "job_id": H1, "client_row": QB}, {"client_id": 1, "job_id": H2, "client_row": QB}]}
torrent_health.targets = lambda db: tracked["t"]
release_repo.list_grabbed_awaiting_import = lambda db: [{"download_client_id": 2, "download_job_id": "SABnzbd_nzo_1"}, {"download_client_id": 2, "download_job_id": "SABnzbd_nzo_2"}]
download_client_repo.get_one = lambda db, cid: {1: QB, 2: SAB}.get(cid)
db, state = Db(), {}
fin = lambda: download_watch.finished_jobs(db, state, torrent_client=lambda r: QClient(), usenet_client=lambda r: SClient())

check("only the finished torrent is reported", fin() == [(1, H2)])
check("... once", fin() == [])
torrents["live"][0].update(progress=1.0, state="uploading", content_path="/d/y")
check("the second torrent finishes: reported", fin() == [(1, H1)])
slots["live"] = [{"nzo_id": "SABnzbd_nzo_1", "status": "Completed", "storage": ""}, {"nzo_id": "SABnzbd_nzo_2", "status": "Completed", "storage": "/d/job"},
                 {"nzo_id": "SABnzbd_nzo_other", "status": "Completed", "storage": "/d/x"}]
check("usenet: reported only when its output path is set, and only our jobs", fin() == [(2, "SABnzbd_nzo_2")])
slots["live"][0].update(storage="/d/job1")
check("... the first follows once its path is set", fin() == [(2, "SABnzbd_nzo_1")])
slots["live"][0]["status"] = "Failed"
check("nothing is reported twice", fin() == [])
torrents["live"] = None
slots["live"] = None
check("clients that do not answer: nothing reported, nothing forgotten", fin() == [] and len(state["seen"]) == 4)
torrents["live"] = [{"hash": H1, "progress": 1.0, "state": "uploading", "content_path": "/d/y"}, {"hash": H2, "progress": 1.0, "state": "stalledUP", "content_path": "/d/x"}]
slots["live"] = [{"nzo_id": "SABnzbd_nzo_1", "status": "Completed", "storage": "/d/job1"}, {"nzo_id": "SABnzbd_nzo_2", "status": "Completed", "storage": "/d/job"}]
check("... and not reported again when they answer again", fin() == [])
tracked["t"] = []
release_repo.list_grabbed_awaiting_import = lambda db: []
fin()
check("imported jobs are forgotten", state["seen"] == set())

print()
print("FAILED: " + ", ".join(fails) if fails else "all passed")
sys.exit(1 if fails else 0)
