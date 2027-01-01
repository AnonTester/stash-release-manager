"""A result that is no video is never grabbed (v0.326.3): a document / archive / picture by its name, or a few MB. Real case: two comic ".zip" files of 0 and
13 MB were grabbed for a scene with the one-letter title "Q". Run: venv/bin/python scripts/test_not_a_video.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
import indexer_search as ix  # noqa: E402
import film_search  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

def rel(title, size, res=None, protocol="torrent"):
    return {"title": title, "size": size, "protocol": protocol, "seeders": 5, "indexerId": 1, "age": 400,
            "quality": {"quality": {"resolution": res}}}

# the names and sizes that were grabbed
A = rel("[Studio A] Some Comic 1 (Some Series -Subtitle-).zip", 3_000_000)
B = rel("[Studio A] Some Comic 2 (Some Series -Subtitle-).zip", 13_061_760)
check("a .zip is no video", ix.is_not_a_video(A) and ix.is_not_a_video(B))
for name in ("Book.pdf", "Book.EPUB", "Pics.7z", "Cover.jpg", "Tool.exe", "Disc.iso", "Notes.txt", "Comic.cbz", "x.torrent", "Name.zip  "):
    check(f"not a video by its name: {name}", ix.is_not_a_video(rel(name, 0)))
for name in ("Studio.24.05.17.Jane.Doe.XXX.1080p.MP4-GRP", "Studio.24.05.17.Jane.Doe.XXX.mp4", "Studio.Zip.Line.24.05.17.XXX.1080p", "Some.Scene.Part.1.rar.Something"):
    check(f"a video name: {name}", not ix.is_not_a_video(rel(name, 900_000_000)))
check("a size of a few MB is no video", ix.is_not_a_video(rel("Studio.24.05.17.Jane.Doe.XXX.1080p", 19_000_000)))
check("20 MB and more is left to the size rules", not ix.is_not_a_video(rel("Studio.24.05.17.Jane.Doe.XXX.480p", 20_000_000)))
check("an unknown size (0 / missing) is not judged by the size", not ix.is_not_a_video(rel("Studio.24.05.17.Jane.Doe.XXX.1080p", 0)) and not ix.is_not_a_video({"title": "x"}))

# selection: nothing of that kind is picked, not even as the last resort; a real release next to it still is
STUDIO = ("Example Studio", "Examplestudio")
def pick(releases, title="Q", **kw):
    return ix._select_best(releases, [1080, 720], {}, title, "2024-05-17", ["Jane Q"], allow_unknown_resolution=True, studio_names=STUDIO,
                           duration_s=1500, **kw)
check("the comic zips are not selected (one-letter title, name without a resolution)", pick([A, B]) is None)
zipped = rel("ExampleStudio.24.05.17.Jane.Q.XXX.zip", 15_000_000, 1080)
check("a name that fits the scene is still refused when it is a zip / a few MB", pick([zipped]) is None)
good = rel("ExampleStudio.24.05.17.Jane.Q.XXX.1080p.MP4-GRP", 1_200_000_000, 1080)
best = pick([A, B, zipped, good])
check("the real release next to them is chosen", best is not None and best["title"] == good["title"])
check("the review list does not offer them either", ix._select_review_candidate([A, B, zipped], "Q", "2024-05-17", ["Jane Q"], [], studio_names=STUDIO) is None)

# movies
f = {"title": "Some Film", "year": 2020, "minutes": 100}
ok, _s, why = film_search.judge(f, rel("Some.Film.2020.zip", 0))
check("a movie result that is a zip is refused with its own reason", not ok and "no video" in why)
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
