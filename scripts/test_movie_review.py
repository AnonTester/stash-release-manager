"""Test (v0.295.0, v0.296.0): a film folder names the film; the film review's ThePornDB results come sorted by fit, and a re-check find answered with "Not this one" leaves the list.
No network.  Run:  venv/bin/python scripts/test_movie_review.py"""
import os, shutil, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
TMP = tempfile.mkdtemp()
os.environ["DATA_DIR"] = TMP
from scene_compare import movie_rank, movie_title_key, without_rejected  # noqa: E402
from db import Database  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

res = [{"title": "Country Example", "year": 1971, "length_ok": False},
       {"title": "Other Film", "year": 2010, "length_ok": True},
       {"title": "Example Story, the", "year": 2010, "length_ok": False},
       {"title": "The Example Story", "year": 2012, "length_ok": True}]
res.sort(key=lambda r: movie_rank(r, "The Example Story", "2010"))
check("same title with fitting length first, then same title, then fitting length",
      [r["title"] for r in res] == ["The Example Story", "Example Story, the", "Other Film", "Country Example"])
check("'X, the' equals 'The X'", movie_title_key("Example Story, the") == movie_title_key("The Example Story"))
check("no year known: no error", movie_rank({"title": "A", "year": 0, "length_ok": False}, "B", None) == (3, 99))

db = Database(os.path.join(TMP, "t.sqlite3"))
hits = {"1": [{"provider": "stashdb", "id": "x"}, {"provider": "stashdb", "id": "y"}], "2": [{"provider": "stashdb", "id": "x"}]}
with db.connect() as conn:
    for sid, pid in (("1", "x"), ("2", "x")):
        conn.execute("INSERT INTO import_rejected (scene_id, provider, provider_id) VALUES (?, ?, ?)", (sid, "stashdb", pid))
out = without_rejected(db, hits)
check("the rejected match is gone, the other one stays", [m["id"] for m in out["1"]] == ["y"])
check("a scene with nothing left has no hit", "2" not in out)
from film_names import folder_title, release_title, without_edition  # noqa: E402

ROOTS = ("/data/movies/",)
def videos(folder, *names):
    return [f"{folder}/{n}" for n in names]

rel = "/data/movies/_UNMATCHED/Some.Example.3.POV.Edition.XXX.720p.WEBRip.MP4-GRP"
check("a release folder names the film, without the technical tail",
      folder_title(rel, ROOTS, videos(rel, "x7q2k9.mp4")) == ("Some Example 3 POV Edition", None))
split = "/data/movies/_UNMATCHED/My.Example.6.[Studio.2022].XXX.WEB-DL.720p.SPLIT.SCENES.[XC]"
check("split scenes of one film; the year from the bracket", folder_title(split, ROOTS, videos(split, "my-example-6-scene-2.mp4", "my-example-6-scene-3.mp4")) == ("My Example 6", "2022"))
plain = "/data/movies/Foreign/German/Example Exam 2"
check("a plain film folder keeps its name", folder_title(plain, ROOTS, videos(plain, "abc-ee2.mp4")) == ("Example Exam 2", None))
german = "/data/movies/Foreign/German"
check("a collection folder does not name a film", folder_title(german, ROOTS, videos(german, "one.mp4", "two.mp4")) is None
      and folder_title("/data/movies/Foreign/Classic", ROOTS, videos("/data/movies/Foreign/Classic", "one.mp4")) is None)
check("nor does a folder with sub folders, with different films, a root or _UNMATCHED",
      folder_title(plain, ROOTS, videos(plain + "/sub", "a.mp4")) is None and folder_title(plain, ROOTS, videos(plain, "first film.mp4", "other one.mp4")) is None
      and folder_title("/data/movies", ROOTS, videos("/data/movies", "a.mp4")) is None
      and folder_title("/data/movies/_UNMATCHED", ROOTS, videos("/data/movies/_UNMATCHED", "a.mp4")) is None)
code = "/data/movies/_UNMATCHED/XY7_720_2021"
check("a code is no title", folder_title(code, ROOTS, videos(code, "x.mp4")) is None)
check("a title with spaces and no technical tags is left alone", release_title("This Example XXX") == ("This Example XXX", None))
check("edition words go for the second search", without_edition("Some Example 3 POV Edition") == "Some Example 3"
      and without_edition("Edition Example 2") == "Edition Example 2")
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if fails else 0)
