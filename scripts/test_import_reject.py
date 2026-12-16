"""Tests (v0.267.0): Import folder "Wrong match" -- a rejected lookup hit is not offered for that file again, the next lookup is asked, and a
picture-hash hit is told apart from an exact one. Fakes, no network.   Run:  venv/bin/python scripts/test_import_reject.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

from db import Database  # noqa: E402
from library_import import Importer  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

class Tpdb:  # noqa: E302
    def find_scenes_by_hash(self, value, kind):
        return [{"id": "exact"}] if kind == "OSHASH" else [{"id": "near"}]

imp = object.__new__(Importer)
imp.db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
imp.boxes = lambda: []
imp.theporndb = Tpdb()
scene = {"id": "7", "files": [{"id": "f7", "fingerprints": [{"type": "oshash", "value": "a"}, {"type": "phash", "value": "b"}]}]}

hit = imp._identify([scene])["f7"]
check("an exact hash hit is not 'similar'", hit["matches"][0]["id"] == "exact" and hit["similar"] is False)
imp.reject("7", "theporndb", "exact")
hit = imp._identify([scene])["f7"]
check("after 'Wrong match' the next lookup is asked; a picture hit is 'similar'", hit["matches"][0]["id"] == "near" and hit["similar"] is True)
imp.reject("7", "theporndb", "near")
check("all hits rejected: no match", not imp._identify([scene]).get("f7"))
check("another file is not affected", imp._identify([{**scene, "id": "8"}])["f7"]["matches"][0]["id"] == "exact")
imp.reject("7", "theporndb", "near", undo=True)
check("undo of one", imp.rejected() == {("7", "theporndb", "exact")})
imp.reject("7", undo=True)
check("undo of all of a file", imp.rejected() == set())

print("\nFAILED: " + ", ".join(FAILS) if FAILS else "\nall ok")
sys.exit(1 if FAILS else 0)
