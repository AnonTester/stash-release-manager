"""The compare dialog of "Shared fingerprints": covers and performers of the candidates, and the scene that holds a taken file name."""
import json
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
import library_organize as lo  # noqa: E402
import shared_fingerprint  # noqa: E402

failed = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        failed.append(name)


row = {"provider": "stashdb", "candidates": json.dumps([{"id": "a", "title": "A"}, {"id": "b", "title": "B"}, {"id": "n", "near": True}])}
shared_fingerprint.get = lambda db, scene_id: row if scene_id == "1" else None


class Client:
    def get_scene_full(self, scene_id):
        if scene_id == "b":
            raise RuntimeError("provider down")
        return {"image_url": "http://img/a.jpg", "performers": [{"name": "P One"}]}


class Stash:
    def scene_facts(self, scene_id):
        return {"date": "2025-01-01", "studio": "S", "performers": []}

    def scene_id_by_path(self, path):
        if path == "/boom":
            raise RuntimeError("stash down")
        return "7"


me = SimpleNamespace(db=None, stash=Stash(), client_of=lambda provider: Client())
got = lo.Organizer.shared_candidates(me, "1")
cands = got["candidates"]
check("similar-picture hits are left out", [c["id"] for c in cands] == ["a", "b"])
check("cover and performers are added", cands[0]["image_url"] == "http://img/a.jpg" and cands[0]["performers"] == ["P One"])
check("a candidate that cannot be read stays", cands[1] == {"id": "b", "title": "B"})
check("what Stash says about the file's scene comes along", got["own"]["studio"] == "S")
check("a row that is gone says so", "error" in lo.Organizer.shared_candidates(me, "2"))
check("who holds a name", lo.Organizer._holder_of(me, "/x") == "7" and lo.Organizer._holder_of(me, "/boom") is None)

# an open entry whose scene Stash no longer has leaves the list; when Stash cannot be asked, all stay
settled = []
shared_fingerprint.rows = lambda db, status="open": [{"scene_id": "1"}, {"scene_id": "2"}]
shared_fingerprint.set_status = lambda db, scene_id, status, note=None, tag_id=None: settled.append((scene_id, status))
organizer = lo.Organizer.__new__(lo.Organizer)
organizer.db, organizer.stash = None, SimpleNamespace(missing_scene_ids=lambda ids: ["2"])
organizer._drop_gone_shared()
check("a scene that is gone is settled", settled == [("2", "resolved")])


def down(ids):
    raise RuntimeError("stash down")


settled.clear()
organizer.stash = SimpleNamespace(missing_scene_ids=down)
organizer._drop_gone_shared()
check("nothing is settled when Stash cannot be asked", settled == [])

print("\nFAILED: " + ", ".join(failed) if failed else "\nall ok")
sys.exit(1 if failed else 0)
