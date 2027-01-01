"""The series of a group (v0.334.1): namesakes of other studios are given apart, a series that changes its label stays whole. No network.
Run:  venv/bin/python scripts/test_film_series_studio.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
import film_series  # noqa: E402
from db import Database  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)


def rec(i, title, day, minutes, site, parent=None, performers=5):
    return {"id": str(i), "title": title, "date": day, "duration": minutes * 60, "performers": [1] * performers,
            "site": {"name": site, **({"parent": {"name": parent}, "network": {"name": parent}} if parent else {"parent": None})}}


class Client:
    def __init__(self, rows): self.rows = rows
    def _get(self, path, params=None):  # noqa: E301
        rows = self.rows
        return type("R", (), {"raise_for_status": lambda s: None, "json": lambda s: {"data": rows}})()


NAMES = [rec(1, "Night Trip #2", "2020-11-11", 75, "Oldbud"), rec(2, "Night Trip", "2005-05-13", 78, "Oldbud"), rec(3, "Night Trip 3", "2005-11-30", 73, "Oldbud Productions"),
         rec(4, "Night Trip 2", "1992-01-01", 260, "The Classic Porn"), rec(5, "Night Trip", "2011-02-28", 213, "Jay Jordan Video"),
         rec(6, "Night Trip 2", "2011-11-02", 210, "Jay Jordan Video"), rec(7, "Night Trip", "2011-02-28", 212, "The Factory", "Jay Jordan"),
         rec(8, "Night Trip 2", "2011-11-03", 150, "The Factory", "Jay Jordan")]
look = lambda rows, **g: film_series.lookup(Client(rows), g["name"], group=g)  # noqa: E731
ids = lambda found, part="records": [r["id"] for r in found[part]]  # noqa: E731

f = look(NAMES, name="Night Trip 2", studio="The Factory", date="2011-11-03", group_minutes=150)
check("only the group's own studio and its parent; its own entry stays although another is longer", ids(f) == ["8", "7"] and f["studio_known"])
check("the others are given apart, a longer namesake hides nothing", set(ids(f, "others")) == {"1", "2", "3", "4"})
f = look(NAMES, name="Night Trip 2", studio=None, date="2011-10-01", group_minutes=None)
check("without a studio the date tells it", set(ids(f, "others")) == {"1", "2", "3", "4"})
f = look(NAMES, name="Night Trip 2", studio=None, date=None, group_minutes=75)
check("... or the length", set(ids(f)) == {"1", "2", "3"})
f = look(NAMES, name="Night Trip 9", studio=None, date=None)
check("nothing tells it: all are listed, and it is said", not f["studio_known"] and f["others"] == [] and len(f["records"]) >= 3)

LABELS = [rec(1, "Break 1", "2002-01-14", 143, "Vy Productions Vouy", "Vouy Media"), rec(2, "Break 2", "2006-08-13", 140, "Vouy Media"), rec(3, "Break 3", "2012-01-23", 181, "Vince Vouy Unleashed"),
          rec(4, "Break 3", "2013-01-23", 88, "Vouy Media", performers=2)]
f = look(LABELS, name="Break 1", studio="Vouy Media", date="2002-01-14")
check("a series that goes on under another label stays whole, thin entries folded", ids(f) == ["1", "2", "3"] and f["records"][2]["_folded"] == 1 and f["others"] == [])

db = Database(os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
local = [{"id": "71", "name": "Night Trip 2", "files": 2, "studio": "The Factory", "date": "2011-11-03"}]
states = {i["tpdb_id"]: i["state"] for i in film_series.describe(db, NAMES, local)}
check("a namesake of another studio and year is not 'in the library'", states["8"] == states["6"] == "library" and states["4"] == states["1"] == "available")
check("another studio name alone does not make it a new movie", film_series.describe(db, [NAMES[7]], [{**local[0], "studio": "Zed"}])[0]["state"] == "library")
check("... and a group without studio still counts", film_series.describe(db, [NAMES[7]], [{"id": "1", "name": "Night Trip 2", "files": 1}])[0]["state"] == "library")
print("ALL OK" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
