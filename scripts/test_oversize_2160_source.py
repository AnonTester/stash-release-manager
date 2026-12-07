"""Tests (v0.265.0): a 2160p release above the 2160p size limit is still taken as the source of a re-encode to 1080p -- only in the last-resort pass,
only up to its own cap, and behind everything else. No network. Run:  venv/bin/python scripts/test_oversize_2160_source.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
import indexer_search as ix  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

def rel(title, res, gb, indexer="i"):  # noqa: E302
    return {"title": title, "size": int(gb * 1e9), "quality": {"quality": {"resolution": res}}, "indexer": indexer, "indexerId": 1, "protocol": "usenet", "age": 3}

LIM = {"default": 9 * 10**9, 2160: 12 * 10**9, "source2160": 25 * 10**9}
TITLE, DATE = "Fill Me Up", "2026-10-18"
NAMES = ["Stephanie Summers"]
big = rel("HotMILFsFuck.Stephanie.Summers.Fill.Me.Up.2026.10.18.2160p", 2160, 13.95)
def pick(releases, allowed, limits, flag):  # noqa: E302
    return ix._select_best(releases, allowed, {}, TITLE, DATE, NAMES, size_limits={**limits, "oversize_source": flag})

check("normal pass: a 2160p over the limit is refused", pick([big], [1080, 720, 2160], LIM, False) is None)
check("last-resort pass: it is taken as the re-encode source", pick([big], [1080, 720, 2160, 480], LIM, True) is big)
check("over its own cap (25 GB): still refused", pick([rel("HotMILFsFuck.Stephanie.Summers.Fill.Me.Up.2026.10.18.2160p", 2160, 26)], [1080, 2160], LIM, True) is None)
check("cap 0 = never", pick([big], [1080, 2160], {**LIM, "source2160": 0}, True) is None)
small = rel("HotMILFsFuck.Stephanie.Summers.Fill.Me.Up.2026.10.18.2160p.small", 2160, 9)
check("a 2160p within the limit wins over an oversize one", pick([big, small], [1080, 2160], LIM, True) is small)
hd = rel("HotMILFsFuck.Stephanie.Summers.Fill.Me.Up.2026.10.18.1080p", 1080, 2)
check("anything ranked normally wins over an oversize 2160p", pick([big, hd], [1080, 2160], LIM, True) is hd)
huge_1080 = rel("HotMILFsFuck.Stephanie.Summers.Fill.Me.Up.2026.10.18.1080p.pack", 1080, 14)
check("only 2160p gets the exception: an oversize 1080p stays refused", pick([huge_1080], [1080, 2160], LIM, True) is None)
check("no size at all is not an oversize source", pick([{**big, "size": 0}], [1080, 2160], LIM, True) is not None)  # (size 0 = unknown: never 'too large')

import stuck_reasons as sr  # noqa: E402
g, text, _ = sr.classify("no_quality_match", {"candidates": [{"verdict": "too_large", "resolution": 2160, "size": 13.95e9, "title": "x", "indexer": "i"}]}, "2026-11-28", 10,
                         limits={"default": 9e9, 2160: 12e9, "vr": 15e9, "source2160": 25e9}, today=__import__("datetime").date(2026, 12, 1))
check("Stuck says such a release becomes usable after the wait", "re-encode source" in text)

print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
