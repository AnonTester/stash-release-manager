"""Tests (v0.274.4): a scene title of genre words only does not let every release of the performer into Needs review; single parts of a split
archive are offered nowhere.  No network.
Run:  venv/bin/python scripts/test_review_noise.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import indexer_search as s, film_search  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)

P, D, T = ["Anna Example"], "2016-09-04", "Hot POV Anal Fucking"
ev = lambda title, scene=T: s._single_performer_evidence(scene, D, P, title)
check("genre-word title: another release of the performer is no candidate", not ev("Anna.Example.The.Girlfriend.Experience"))
check("genre-word title: one shared word is not enough", not ev("Anna.Example.Anal.Surprise"))
check("genre-word title: two of its words are", ev("Anna.Example.POV.Anal"))
check("a title that is only the performer's name proves nothing", not ev("Anna.Example.Something", "Anna Example"))

for t in ("Some Film.part05.rar", "Some Film 3.part0.nzb", "Some.Film.r07", "Some.Film.par2", "Some.Film.7z.001"):
    check(f"archive part: {t}", s.is_archive_part(t))
for t in ("Some.Film.Part.2.XXX.DVDRip", "Some Film Part 2.nzb", "Some Film.nzb", "Some.Film.x264-GRP", "Some.Film.R18"):
    check(f"no archive part: {t}", not s.is_archive_part(t))

film = {"title": "Sample Film", "year": 2016, "duration_min": 100, "performers": []}
ok, _, why = film_search.judge(film, {"title": "Sample Film.part05.rar", "size": 1_000_000_000})
check("the movie search refuses a part", not ok and "split archive" in why)
check("a stored part does not count as waiting, a real candidate does",
      not film_search._waiting({"review_candidate": {"title": "Sample Film.part05.rar"}}) and film_search._waiting({"review_candidate": {"title": "Sample.Film.2016"}}))
part = {"title": "Anna.Example.POV.Anal.part02.rar", "size": 10 ** 9, "downloadUrl": "x", "quality": {"quality": {"resolution": 1080}}}
check("a scene's review offer skips a part", s._select_review_candidate([part], T, D, P, []) is None)
sys.exit(1 if fails else 0)
