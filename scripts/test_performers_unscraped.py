"""Tests (v0.337.1): Performers without scenes -- "not scraped yet". Fake Stash, no network."""
import os, sys  # noqa: E401
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "api"))
from library_movies import Movies  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

def perf(i, **k): return {"id": str(i), "name": f"P{i}", "favorite": False, "image_path": None, "scene_count": 0, "tags": [], **k}  # noqa: E302, E704
class Stash:  # noqa: E302
    def _graphql(self, q, v):
        assert all(f in q for f in ("birthdate", "measurements", "details"))
        return {"findPerformers": {"performers": [perf(1), perf(2, country="CZ"), perf(3, country="CZ", birthdate="1990-01-01"), perf(4, details="", height_cm=0, country="US")]}}
rows = {r["id"]: r["scraped"] for r in Movies(Stash(), None).performers_without_scenes()}
check("a name alone, or with one field, is not scraped; two fields are", rows == {"1": False, "2": False, "3": True, "4": False})
page = open(os.path.join(here, "..", "plugin", "stash-release-manager-maintenance.js"), encoding="utf8").read()
check("list, \"select all\" and the selection follow the same rule", page.count("isShown") == 4 and page.count("dropHidden()") == 2)
sys.exit(1 if FAILS else 0)
