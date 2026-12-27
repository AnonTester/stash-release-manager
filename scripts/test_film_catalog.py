"""The movie back catalogue of a studio: by year and page from ThePornDB, missing ones become 'catalog' suggestions, states read later."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
import film_catalog
import film_repo
from db import Database

db = Database(os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
asked = []


def movie(i, title=None):
    return {"id": f"m{i}", "title": title or f"Sample {i}", "date": "2025-03-01", "duration": 7200, "slug": f"sample-{i}", "site": {"name": "Studio"}}


class Resp:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return {"data": self.data}


class Client:
    def resolve_native_id(self, kind, uuid):
        return "77"

    def _get(self, path, params=None):
        asked.append(dict(params))
        return Resp([movie(i) for i in range(25)] if params["page"] == 1 else [movie(25), movie(26, "Owned Film")])


fails = []


def check(name, ok):
    print(("ok  " if ok else "FAIL"), name)
    if not ok:
        fails.append(name)


groups = [{"id": 5, "name": "Owned Film", "files": 2}]
out = film_catalog.load(db, Client(), "u-1", [2025], groups)
check("two pages of one year", [(a["site_id"], a["year"], a["page"]) for a in asked] == [("77", 2025, 1), ("77", 2025, 2)] and out["requests"] == 2)
check("missing ones are stored, the owned one is not", out["added"] == 26)
row = film_repo.list_films(db, ["suggested"], per_page=0)["rows"][0]
check("they are catalog suggestions", row["source"] == "catalog")
view = film_catalog.view(db, "u-1", groups)
states = {m["title"]: m["state"] for m in view["items"]}
check("states: library and missing", states["Owned Film"] == "library" and states["Sample 1"] == "missing" and len(states) == 27)
first = next(m for m in view["items"] if m["title"] == "Sample 1")
film_repo.update(db, first["film_id"], status="wanted")
second = next(m for m in view["items"] if m["title"] == "Sample 2")
film_repo.update(db, second["film_id"], status="dismissed")
states = {m["title"]: m["state"] for m in film_catalog.view(db, "u-1", groups)["items"]}
check("states follow the wishlist", states["Sample 1"] == "wishlist" and states["Sample 2"] == "dismissed")
check("loaded years are remembered", view["years"] == [2025] and not view["all_years"])
again = film_catalog.load(db, Client(), "u-1", [2025], groups)
check("loading again adds nothing", again["added"] == 0)
view = film_catalog.view(db, "u-1", groups)
check("items carry what the filters search", all({"description", "tags", "performers"} <= set(m) for m in view["items"]))
check("no window without a watched studio", film_catalog.window(db, 9) is None)
with db.connect() as conn:
    conn.execute("INSERT INTO watchlist (provider, entity_type, stashdb_id, name, local_id, auto_handoff_from) VALUES ('theporndb', 'studio', 'u-2', 'S', 9, '2026-01-01')")
win = film_catalog.window(db, 9)
check("the studio's date window", win["from"] == "2026-01-01" and win["provider"] == "theporndb")
out = film_catalog.load(db, Client(), "u-2", [], [], win)
view = film_catalog.view(db, "u-2", [])
check("movies outside the window are not loaded", out["added"] == 0 and not view["items"] and not view["all_years"])
sys.exit(1 if fails else 0)
