"""Tests (v0.264.0): why a wishlist scene is stuck (Activity > Stuck's Reason filter). No network, throw-away database.
Run:  venv/bin/python scripts/test_stuck_reasons.py"""
import json
import os
import sys
import tempfile
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

import release_repo as rr  # noqa: E402
import stuck_reasons as sr  # noqa: E402
from db import Database  # noqa: E402
from routers import releases  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

T = date(2026, 12, 1)
cls = lambda result, cands=None, day="2026-11-01", fb=10: sr.classify(result, {"candidates": cands} if cands is not None else None, day, fb, T)  # noqa: E731

check("nothing on the indexers", cls("no_candidates")[0] == "nothing")
check("other scenes, counted by verdict", cls("title_mismatch_only", [{"verdict": "too_old"}] * 3 + [{"verdict": "title_mismatch"}]) [1].startswith("4 results, none is this scene: 3 released before the scene"))
check("all blocklisted", cls("all_blocklisted")[0] == "blocklisted")
g, text, _ = cls("no_quality_match", [{"verdict": "quality_not_allowed", "est_resolution": 480}, {"verdict": "too_large"}], day="2026-11-28")
check("quality: what was found, and the last-resort wait (3 days old, 10 needed -> 7 days)", g == "quality" and "outside the profile (480p)" in text and "1 too large" in text and "in 7 days" in text)
g, text, _ = sr.classify("no_quality_match", {"candidates": [{"verdict": "too_large", "resolution": 2160, "size": 13950000000, "title": "x", "indexer": "i"}]}, "2026-10-01", 10, T,
                         {"default": 9 * 10**9, 2160: 12 * 10**9, "vr": 15 * 10**9})
check("a refused size is shown next to the limit", "13.95 GB (limit 12.00 GB)" in text)
big = sr.too_large_results([{"verdict": "too_large", "size": 30e9, "title": "b"}, {"verdict": "vr_too_large", "size": 20e9, "title": "a"}, {"verdict": "too_large", "title": "nosize"}, {"verdict": "lower_rank", "size": 1}])
check("too-large results: smallest first, none without a size, other verdicts left out", [b["title"] for b in big] == ["a", "b"])
check("quality, old enough: no wait announced", "last resort in" not in cls("no_quality_match", [{"verdict": "quality_not_allowed"}], day="2026-10-01")[1])
check("quality, last resort switched off says so", "switched off" in cls("no_quality_match", [], fb=0)[1])
check("a download that failed keeps its reason (torrent removed by hand)", cls("download failed: torrent removed by hand") == ("failed", "torrent removed by hand", 0))
check("a usenet download that failed", cls("download failed: Aborted, cannot be completed")[0] == "failed")
for code in ("search_failed", "no_download_client", "search_backend_unavailable", "grab_failed", "daily_grab_cap", "provider_lookup_failed"):
    check(f"problem: {code}", cls(code)[0] == "problem")
check("already handled", cls("duplicate_download")[0] == "handled" and cls("already_in_library")[0] == "handled")
check("unknown code -> other, shown as it is", cls("something_new") == ("other", "something_new", 0))
g, text, n = cls("title_mismatch_only", [{"verdict": "title_mismatch", "protocol": "torrent"}, {"verdict": "title_mismatch"}])
check("torrents among the results are mentioned and counted", n == 1 and "1 torrent among them" in text)
check("every group has a label, in a fixed order", [k for k, _ in sr.GROUPS][:2] == ["problem", "failed"] and len({k for k, _ in sr.GROUPS}) == len(sr.GROUPS))

DB = Database(os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
with DB.connect() as c:
    for i, (res, details) in enumerate((("no_candidates", None), ("no_quality_match", {"candidates": [{"verdict": "too_large"}]}), ("download failed: x", None), (None, None))):
        rr.insert_release(DB, c, {"id": f"s{i}", "title": f"t{i}", "created": "2026-11-01", "date": "2026-11-28"}, "stashdb", "performer", "p1", status="sent_to_whisparr")
        if res:
            c.execute("UPDATE release SET last_search_result = ?, last_search_details = ?, last_search_at = '2026-12-01 10:00:00' WHERE scene_stashdb_id = ?",
                      (res, json.dumps(details) if details else None, f"s{i}"))
out = sr.reasons(DB, [{"provider": "stashdb", "scene_stashdb_id": f"s{i}"} for i in range(5)] + [{"provider": "", "scene_stashdb_id": "x"}], today=T)
check("reads the stored result and log of each scene", out["stashdb:s0"]["group"] == "nothing" and out["stashdb:s1"]["group"] == "quality" and out["stashdb:s2"]["group"] == "failed")
check("a scene never searched, or not known, is left out", "stashdb:s3" not in out and "stashdb:s4" not in out and len(out) == 3)
releases._db = DB
r = releases.stuck_reasons({"scenes": [{"provider": "stashdb", "scene_stashdb_id": "s0"}]})
check("route: groups and reasons", r["groups"][0] == {"key": "problem", "label": "Search or setup problem"} and r["reasons"]["stashdb:s0"]["group"] == "nothing")

print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
