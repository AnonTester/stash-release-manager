"""ThePornDB refuses more than 25 results a page for /movies and /scenes (422): the client caps it, the series list reads a second page."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
import film_series
from theporndb_client import ThePornDBClient

asked = []


class Resp:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return {"data": self.data, "meta": {"total": len(self.data)}}


def get(url, params=None, timeout=None):
    asked.append(dict(params or {}))
    page = (params or {}).get("page", 1)
    count = 25 if page == 1 else 3
    return Resp([{"id": f"{page}-{i}", "title": f"4 Some {(page - 1) * 25 + i + 1}", "created": "x", "duration": 60} for i in range(count)])


client = ThePornDBClient("http://tpdb.invalid", "key")
client.session.get = get
fails = []


def check(name, ok):
    print(("ok  " if ok else "FAIL"), name)
    if not ok:
        fails.append(name)


found = film_series.lookup(client, "4 Some 3")
check("two pages of 25 are read", [(a["page"], a["per_page"]) for a in asked] == [(1, 25), (2, 25)])
check("all movies of the series are listed", len(found["records"]) == 28 and not found["more"])
asked.clear()
client._get("/scenes", params={"q": "x", "per_page": 100})
check("a scene search asks for at most 25", asked[0]["per_page"] == 25)
asked.clear()
client._get("/performers", params={"q": "x", "per_page": 100})
check("performers keep their page size", asked[0]["per_page"] == 100)
sys.exit(1 if fails else 0)
