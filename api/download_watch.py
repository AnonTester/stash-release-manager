"""Finished-download watcher (v0.315.9): start the import when a download finishes, not at the next timer tick.

The import loop only looks every `file_import_interval_hours` (15 min) and the torrent monitor every 30 min, so a finished torrent waited up
to a quarter of an hour. This watcher asks each download client, every `download_watch_seconds`, about the jobs this sidecar started and
no others (qBittorrent: one request for the hashes, SABnzbd: one history request), and reports the jobs that have finished since the last
look. The caller then starts an import run -- the same trigger a finished Stash scan or the SABnzbd webhook uses. The timers stay the safety net.

`state` is a dict kept by the caller ({"seen": set of (client_id, job_id)}): a job is reported once, however often it fails to import
afterwards (that is the importer's business, it must not be kicked every 30 s)."""
import logging

import download_client_repo
import qbittorrent_client
import release_repo
import torrent_health
from sabnzbd_client import SabnzbdClient

logger = logging.getLogger(__name__)


def _usenet_targets(db):
    """[{client_row, job_id}] of the grabbed scenes and movies whose download client is SABnzbd."""
    wanted = [(r["download_client_id"], r["download_job_id"]) for r in release_repo.list_grabbed_awaiting_import(db)]
    with db.connect() as conn:
        wanted += [(f["download_client_id"], f["download_job_id"]) for f in conn.execute(
            "SELECT download_client_id, download_job_id FROM film_want WHERE status = 'grabbed' AND download_job_id IS NOT NULL")]
    out, rows = [], {}
    for client_id, job_id in wanted:
        if not client_id or not job_id:
            continue
        if client_id not in rows:
            rows[client_id] = download_client_repo.get_one(db, client_id)
        if rows[client_id] is not None and rows[client_id]["type"] == "sabnzbd":
            out.append({"client_row": rows[client_id], "job_id": job_id})
    return out


def _torrent_done(torrent):
    return (torrent.get("progress") or 0) >= 1 and qbittorrent_client.status_of(torrent) in ("seeding", "done") and bool(torrent.get("content_path"))


def finished_jobs(db, state, torrent_client=None, usenet_client=None):
    """The jobs that finished since the last call: [(client_id, job_id)]. A client that does not answer is skipped (the next look tries again).
    `torrent_client(client_row)` / `usenet_client(client_row)` build the clients (tests)."""
    make_torrent = torrent_client or torrent_health.client_for
    make_usenet = usenet_client or (lambda row: SabnzbdClient(row["url"], row["api_key"]))
    seen = state.setdefault("seen", set())
    tracked, done = set(), []

    by_client = {}
    for t in torrent_health.targets(db):
        by_client.setdefault(t["client_id"], []).append(t)
    for client_id, items in by_client.items():
        keys = {str(t["job_id"]).lower(): t["job_id"] for t in items}
        tracked.update((client_id, k) for k in keys)
        try:
            torrents = make_torrent(items[0]["client_row"]).get_torrents(hashes=list(keys), category="")
        except Exception:
            logger.debug("download watch: could not ask download client %s", client_id, exc_info=True)
            tracked.update(k for k in seen if k[0] == client_id)  # keep what was known: a hiccup must not report it again
            continue
        for torrent in torrents:
            key = (client_id, str(torrent.get("hash") or "").lower())
            if key[1] in keys and _torrent_done(torrent) and key not in seen:
                done.append((client_id, keys[key[1]]))
                seen.add(key)

    by_client = {}
    for t in _usenet_targets(db):
        by_client.setdefault(t["client_row"]["id"], []).append(t)
    for client_id, items in by_client.items():
        jobs = {str(t["job_id"]): t["job_id"] for t in items}
        tracked.update((client_id, j) for j in jobs)
        try:
            slots = make_usenet(items[0]["client_row"]).get_history(limit=100)
        except Exception:
            logger.debug("download watch: could not ask download client %s", client_id, exc_info=True)
            tracked.update(k for k in seen if k[0] == client_id)
            continue
        for slot in slots:
            job = str(slot.get("nzo_id") or "")
            key = (client_id, job)
            finished = (slot.get("status") == "Completed" and bool(slot.get("storage"))) or slot.get("status") == "Failed"  # "Completed" comes before the output path is set
            if job in jobs and key not in seen and finished:
                done.append((client_id, jobs[job]))  # a failed job is reported too: the import run handles the failure at once as well
                seen.add(key)

    seen.intersection_update(tracked)  # a job that is no longer tracked (imported, switched, removed) is forgotten
    return done
