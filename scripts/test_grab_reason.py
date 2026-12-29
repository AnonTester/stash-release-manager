"""Grab answers carry the reason (v0.297.3) and a torrent whose .torrent file cannot be fetched is added as a magnet link from its hash.
THROWAWAY database, stub qBittorrent. Run:  venv/bin/python scripts/test_grab_reason.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

import indexer_search as ix  # noqa: E402
from db import Database  # noqa: E402
from qbittorrent_client import AlreadyAdded, QbittorrentError  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
ROW = {"id": 1, "name": "qb", "type": "qbittorrent", "url": "http://x", "username": "u", "password": "p", "category": "c", "options": None}
ix.download_client_repo.pick_for_protocol = lambda _db, protocol: ROW

class QB:
    behaviour = []   # one entry per add() call: an exception to raise, or a hash to return
    calls = []
    def __init__(self, *a, **k): pass
    def get_torrents(self, category=None): return []
    def add(self, url, name=None, recent=True):
        QB.calls.append(url)
        b = QB.behaviour.pop(0)
        if isinstance(b, Exception): raise b
        return b
    def set_share_limits(self, *a, **k): pass
ix.QbittorrentClient = QB
warned = []
H = "ab" * 20
def cand(**kw): return {"title": "Some Release 720p", "protocol": "torrent", "downloadUrl": "http://prowlarr/9/download?apikey=K&link=abc", "infoHash": H, "indexer": "Knaben", "age": 3, **kw}
def send(c, **kw):
    QB.calls = []; warned.clear()
    return ix.send_to_download_client(db, c, warned.append, **kw)

QB.behaviour = [QbittorrentError("HTTP 429 fetching the torrent file"), H]
r = send(cand())
check("a failed fetch with a known hash: added as a magnet link", r["result"] == ix.RESULT_GRABBED and r["nzo_id"] == H
      and QB.calls[1].startswith(f"magnet:?xt=urn:btih:{H}&dn=Some%20Release%20720p"))
check("the magnet fallback is written to History", any("magnet link" in w for w in warned))

QB.behaviour = [QbittorrentError("HTTP 500 fetching the torrent file")]
r = send(cand(infoHash=None))
check("no hash known: grab failed WITH the reason", r["result"] == ix.RESULT_GRAB_FAILED and r["reason"] == "HTTP 500 fetching the torrent file" and len(QB.calls) == 1)

QB.behaviour = [QbittorrentError("qBittorrent refused the torrent (not valid?)")]
r = send(cand())
check("qBittorrent's own refusal is not retried as a magnet", r["result"] == ix.RESULT_GRAB_FAILED and len(QB.calls) == 1)

QB.behaviour = [QbittorrentError("HTTP 429 fetching the torrent file"), QbittorrentError("qBittorrent is not reachable")]
r = send(cand())
check("the magnet attempt failing too: grab failed with that reason", r["result"] == ix.RESULT_GRAB_FAILED and "not reachable" in r["reason"])

QB.behaviour = [AlreadyAdded("x")]
r = send(cand())
check("already added: duplicate with its reason", r["result"] == ix.RESULT_DUPLICATE_DOWNLOAD and r["reason"] == "qBittorrent already has this torrent")

QB.behaviour = ["magnet-hash"]
r = send(cand(downloadUrl="magnet:?xt=urn:btih:" + H))
check("a magnet link candidate is passed on as it is", r["result"] == ix.RESULT_GRABBED and QB.calls == ["magnet:?xt=urn:btih:" + H])

# grab_candidate passes the reason on
ix.release_repo.scene_has_active_download = lambda *a: False
ix.release_repo.set_search_result_for_scene = lambda *a: None
QB.behaviour = [QbittorrentError("HTTP 500 fetching the torrent file")]
out = ix.grab_candidate(db, "stashdb", "s1", cand(infoHash=None))
check("grab_candidate answers with result, grab and reason", out == {"result": ix.RESULT_GRAB_FAILED, "grab": None, "reason": "HTTP 500 fetching the torrent file"})
QB.behaviour = [H]
ix.release_repo.set_download_job_for_scene = lambda *a: None; ix.release_repo.set_grabbed_for_scene = lambda *a: None
ix.release_repo.set_grabbed_info_for_scene = lambda *a: None; ix.release_repo.set_review_candidate_for_scene = lambda *a: None
ix.history.scene = lambda *a, **k: None
out = ix.grab_candidate(db, "stashdb", "s1", cand())
check("a successful grab has no reason field", out["result"] == ix.RESULT_GRABBED and "reason" not in out)

print("\nALL OK" if not FAILS else "\nFAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
