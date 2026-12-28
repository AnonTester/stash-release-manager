"""Tests (v0.286.0): a release named after ANOTHER studio is not a review candidate on a date within the month alone; a rejected release does not come
back with the words of its quality part in another order.  No network.
Run:  venv/bin/python scripts/test_review_foreign_studio.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import indexer_search as s  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok: fails.append(name)

P, D, T, STUDIO = ["Anna Example"], "2015-07-21", "Anna Example takes a turn on the toy", ("Sample Petites",)
ev = lambda title, studios=STUDIO, scene=T: s._single_performer_evidence(scene, D, P, title, studios)
check("another studio, 20 days off, only the performer: no evidence", not ev("OtherStrokes 15 07 01 Anna Example XXX MP4 720p"))
check("another studio, dotted", not ev("OtherStrokes.15.07.01.Anna.Example.XXX.720p.MP4-GRP"))
check("another studio but the title's words: evidence", ev("OtherStrokes.15.07.01.Anna.Example.Takes.A.Turn.On.The.Toy.720p"))
check("the scene's own studio, 20 days off: evidence", ev("SamplePetites.15.07.01.Anna.Example.720p"))
check("the performer leads the name: evidence", ev("Anna.Example.15.07.01.720p"))
check("a day off at another studio's name: evidence (the date is the proof)", ev("OtherStrokes.15.07.20.Anna.Example.720p"))
check("a creator platform prefix is no studio", ev("Creator.15.07.01.Anna.Example.720p"))
check("studio names unknown: as before", ev("OtherStrokes.15.07.01.Anna.Example.720p", ()))
check("more than 45 days off: still no", not ev("SamplePetites.15.05.01.Anna.Example.720p"))
check("a parent / site name of the studio counts as its own", ev("ParentNet.15.07.01.Anna.Example.720p", ("Sample Petites", "ParentNet")))

# the whole selection, as the review search runs it
rel = {"title": "OtherStrokes 15 07 01 Anna Example XXX MP4 720p", "size": 800_000_000, "downloadUrl": "x", "quality": {"quality": {"resolution": 720}}}
pick = lambda studios: s._select_review_candidate([rel], T, D, P, [], allowed_resolutions=[720], studio_name="Sample Petites", studio_names=studios)
check("selection: the other studio's release is not offered", pick(STUDIO) is None)
check("selection: without studio names it still is (nothing to compare)", pick(()) is not None)

# a rejected release comes back with its quality words in another order
rej = s._split_rejected(["exact:OtherStrokes 15 07 01 Anna Example XXX 720p MP4", "exact:OtherStrokes 15 07 01 Anna Example MP4 720p"])
check("rejected release: quality words reordered is the same release", s._is_rejected("OtherStrokes 15 07 01 Anna Example XXX MP4 720p", rej))
check("rejected release: dotted with the other order", s._is_rejected("OtherStrokes.15.07.01.Anna.Example.MP4.720p", rej))
check("rejected release: a 1080p encode is still another file", not s._is_rejected("OtherStrokes 15 07 01 Anna Example XXX 1080p MP4", rej))
check("exact key keeps the part rule", s._exact_key("Some Film 720p part.1") == s._exact_key("Some Film 720p part.2"))
check("exact key without quality words is unchanged", s._exact_key("Some.Film.Title") == "some film title")
sys.exit(1 if fails else 0)
