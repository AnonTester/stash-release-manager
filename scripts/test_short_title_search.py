"""A scene whose title says nothing ("Q": no word of 3+ letters) is not found by its title and no release is taken for it on the performer's name alone
(v0.325.5). Real case: a scene "Q" grabbed five other scenes of its performer."""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import indexer_search as s  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

STUDIO = ("Example Studio", "Examplestudio")
def plausible(release, title="Q"):
    return s._candidate_plausible(title, "2024-05-17", ["Jane Q"], release, STUDIO)

for wrong in ["OtherSiteA.24.09.06.Jane.Q.XXX.1080p.MP4-GRP", "Jane.Q.26.08.15.XXX.1080p", "OtherSiteB.26.03.16.Jane.Q.XXX.1080p.MP4-NBQ",
              "OtherSiteC.25.03.25.Jane.Q.XXX.1080p.MP4-GRP", "OtherSiteD.24.03.15.Episode.366.Jane.Q.XXX.1080p.MP4-GRP"]:
    check(f"another scene of the performer is refused: {wrong}", not plausible(wrong))
check("the right date, studio and performer is taken", plausible("ExampleStudio.24.05.17.Jane.Q.XXX.1080p.MP4-GRP"))
check("the studio and the exact date are enough, when nothing else in the name is foreign", plausible("ExampleStudio.24.05.17.Q.XXX.1080p.MP4-GRP"))
check("the studio with another date is refused", not plausible("ExampleStudio.24.09.06.Q.XXX.1080p.MP4-GRP"))
check("the studio and the date with another girl is refused", not plausible("ExampleStudio.24.05.17.Some.Other.Girl.XXX.1080p.MP4-GRP"))
check("a bare 'Q' is refused", not plausible("Q.XXX.1080p"))
check("a scene without any title is still unverifiable: allowed through, as before", s._title_plausible("", "Studio.24.01.01.Someone.XXX.1080p"))
check("a scene whose title has words is judged by them, as before", s._title_plausible("Sunny Day", "Studio.24.01.01.Sunny.Day.XXX.1080p")
      and not s._title_plausible("Sunny Day", "Studio.24.01.01.Someone.Else.XXX.1080p"))

q = s._build_queries("Q", ["Jane Q"], "Example Studio", "2024-05-17")
check("no query is the bare title", "Q" not in q)
check("studio + date come first, then studio + cast, the cast alone later", q[0] == "ExampleStudio 24.05.17" and q[1] == "ExampleStudio Jane Q" and q.index("Jane Q") > 1)
q = s._build_queries("Sunny Day", ["Jane Roe"], "Some Studio", "2024-05-17")
check("a scene with a real title is searched as before: the title first", q[0] == "Sunny Day" and q[1] == "Jane Roe" and "SomeStudio 24.05.17" in q)
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
