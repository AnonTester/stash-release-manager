"""Parking from a list: nothing while Stash's queue is busy; a failed move takes the added review tag off again (v0.315.2)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
import scene_compare  # noqa: E402

FAILS = []


def check(label, ok):
    print(("ok   " if ok else "FAIL ") + label)
    if not ok:
        FAILS.append(label)


class Imp:
    busy = None
    def queue_guard(self): return self.busy  # noqa: E704


def make(busy=None, already=False, move=None):
    calls = []
    x = scene_compare.SceneCompare.__new__(scene_compare.SceneCompare)
    imp = Imp()
    imp.busy = busy
    x.get_importer = lambda: imp
    x.review_add = lambda sid: calls.append("add") or {"ok": True, "already": already}
    x.move_unmatched = lambda sid: calls.append("move") or dict(move or {"ok": True, "path": "/p"})
    x.scene = lambda sid, with_provider=True: {"title": "t"}
    x._remove_review_tag = lambda sid, full, reason: calls.append("untag")
    return x, calls


x, calls = make(busy={"error": "Stash's job queue is busy"})
check("busy queue: refused before anything is touched", "busy" in x.park("1")["error"] and calls == [])
x, calls = make()
check("parked: tag, then move", x.park("1")["ok"] and calls == ["add", "move"])
x, calls = make(move={"error": "OSError: nope"})
check("failed move: the added tag goes again", x.park("1")["error"] == "OSError: nope" and calls == ["add", "move", "untag"])
x, calls = make(already=True, move={"error": "nope"})
x.park("1")
check("a tag that was there before stays", calls == ["add", "move"])
x, calls = make(move={"error": "moved on disk to /p, but Stash does not show the scene there yet"})
x.park("1")
check("a moved file keeps the tag", calls == ["add", "move"])

print("\nFAILED: " + ", ".join(FAILS) if FAILS else "\nall ok")
sys.exit(1 if FAILS else 0)
