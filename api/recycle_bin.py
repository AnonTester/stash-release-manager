"""Recycle bin for a file file_importer.py is about to replace.

Added 2026-09-19 as a direct response to that same day's data-loss
bug (see PROGRESS.md's "Milestone 2 cutover: RESOLVED" entry): a
duplicate SabnzbdSource item silently overwrote a just-imported real
955 MB video with a leftover 31 MB sample, with nothing recoverable
afterward. `file_importer._recycle_existing_target()` now moves
whatever's already at a target path here instead of letting
`_move_file()`'s `shutil.copy2()`/`os.link()` fallback silently destroy
it -- this module is the other half: periodically purging entries once
they're old enough that they're clearly not needed anymore, so the bin
doesn't grow forever.

Lives inside the library mount (the user's own choice, 2026-09-19)
rather than a separately-configured path -- no extra mount needed, and
a hardlink between the original location and the recycle bin stays
possible (same filesystem), matching how Whisparr's own Recycling Bin
setting is typically pointed at a folder on the same share.
"""
import logging
import os
import shutil
import time

logger = logging.getLogger(__name__)


def recycle_bin_root(local_media_mount, recycle_bin_path):
    return os.path.join(local_media_mount.rstrip("/"), recycle_bin_path.strip("/"))


def cleanup_recycle_bin(local_media_mount, recycle_bin_path, max_age_days, db=None):
    """Permanently deletes any recycled file older than `max_age_days`
    (by mtime, set at the moment it was recycled -- see
    file_importer._recycle_existing_target()), plus any subfolder left
    empty as a result. Returns {"checked", "deleted": [...], "errors": [...]}.
    Best-effort per file, same reasoning as file_importer.py's own
    cleanup helpers -- one file this process can't remove shouldn't
    stop the rest of the sweep."""
    root = recycle_bin_root(local_media_mount, recycle_bin_path)
    if not os.path.isdir(root):
        return {"checked": 0, "deleted": [], "errors": []}

    cutoff = time.time() - (max_age_days * 86400)
    checked, deleted, errors = 0, [], []

    for dirpath, _dirs, files in os.walk(root, topdown=False):
        for name in files:
            full = os.path.join(dirpath, name)
            checked += 1
            try:
                # ctime changes when a file is MOVED into the bin, mtime does not (2026-09-29: files
                # recycled with old mtimes were purged at the next start, not after the retention).
                st = os.stat(full)
                if max(st.st_mtime, st.st_ctime) < cutoff:
                    os.remove(full)
                    deleted.append(full)
                    forget(db, full)
            except OSError as e:
                logger.warning("cleanup_recycle_bin: couldn't remove %s: %s", full, e)
                errors.append({"path": full, "error": str(e)})
        if dirpath != root:
            try:
                st = os.stat(dirpath)
                if max(st.st_mtime, st.st_ctime) < cutoff:  # an empty folder recycled today stays its retention too
                    os.rmdir(dirpath)
            except OSError:
                pass  # not empty (still has files younger than the cutoff) -- leave it

    if db is not None:  # restored rows are only kept for a while
        with db.connect() as conn:
            conn.execute("DELETE FROM recycled_file WHERE restored_at IS NOT NULL AND restored_at < datetime('now', '-30 days')")
    if deleted:
        logger.info("recycle bin cleanup: permanently deleted %d file(s) older than %d day(s)",
                    len(deleted), max_age_days)
    return {"checked": checked, "deleted": deleted, "errors": errors}


# ---------------------------------------------------------------------------------------------------------------------------------------
# What went into the bin, and putting it back (v0.274.0)

def record(db, original_path, recycled_path, info=None):
    """Remembers where a recycled file came from. `info` (all optional): stash_path, stash_scene_id, stash_file_id, provider,
    provider_scene_id, size, fingerprints [(type, value)]."""
    info = info or {}
    fps = {str(t).lower(): v for t, v in info.get("fingerprints") or []}
    try:
        size = info.get("size") or os.path.getsize(recycled_path)
    except OSError:
        size = info.get("size")
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO recycled_file (recycled_path, original_path, stash_path, stash_scene_id, stash_file_id, provider, provider_scene_id,
                                          size, oshash, phash)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (recycled_path, original_path, info.get("stash_path"), _text(info.get("stash_scene_id")), _text(info.get("stash_file_id")),
             info.get("provider"), info.get("provider_scene_id"), size, fps.get("oshash"), fps.get("phash")))


def _text(v):
    return None if v is None else str(v)


def forget(db, recycled_path):
    """The file is gone from the bin (deleted for good, or restored): its row goes too."""
    if db is None:
        return
    with db.connect() as conn:
        conn.execute("DELETE FROM recycled_file WHERE recycled_path = ?", (recycled_path,))


def list_records(db, limit=500):
    """Files in the bin that can be restored, newest first: [{id, name, size, original_path, recycled_at, provider, provider_scene_id,
    scene_title}] (rows whose file is not in the bin any more are dropped)."""
    out = []
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM recycled_file WHERE restored_at IS NULL ORDER BY id DESC LIMIT ?", (limit,))]
        for r in rows:
            if not os.path.exists(r["recycled_path"]):
                conn.execute("DELETE FROM recycled_file WHERE id = ?", (r["id"],))
                continue
            title = None
            if r.get("provider") and r.get("provider_scene_id"):
                t = conn.execute("SELECT title FROM release WHERE provider = ? AND scene_stashdb_id = ? LIMIT 1",
                                 (r["provider"], r["provider_scene_id"])).fetchone()
                title = t["title"] if t else None
            out.append({"id": r["id"], "name": os.path.basename(r["original_path"]), "size": r["size"], "original_path": r["original_path"],
                        "recycled_at": r["recycled_at"], "provider": r["provider"], "provider_scene_id": r["provider_scene_id"], "scene_title": title})
    return out


def _free_name(path):
    if not os.path.exists(path):
        return path
    root, ext = os.path.splitext(path)
    for n in range(1, 100):
        candidate = f"{root} (restored{'' if n == 1 else ' ' + str(n)}){ext}"
        if not os.path.exists(candidate):
            return candidate
    raise RuntimeError("no free file name for the restored file")


def restore(db, stash_client, record_id, to_stash, tag=None, scan_timeout=600):
    """Puts a recycled file back and joins it to Stash. The file returns to where it came from (under a free name when the place is taken),
    Stash scans it; then
    - the scene it belonged to still exists (by Stash scene id, else by the provider's scene id): the file becomes a file of THAT scene
      (the scene the scan made for it is dropped when it holds nothing else), the scene keeps its primary file;
    - that scene is gone: the scan's scene stays and, when the provider scene is known, `tag(stash_path, provider_scene_id, provider)` tags it.
    `to_stash(local_path)` maps the sidecar's path to Stash's. Returns {"ok", "path", "scene_id", "joined", "note"} or {"error"}."""
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM recycled_file WHERE id = ?", (record_id,)).fetchone()
    if row is None:
        return {"error": "this file is not recorded in the recycle bin"}
    rec = dict(row)
    if rec["restored_at"]:
        return {"error": "this file was restored already"}
    if not os.path.exists(rec["recycled_path"]):
        forget(db, rec["recycled_path"])
        return {"error": "the file is not in the recycle bin any more"}
    target = _free_name(rec["original_path"])
    os.makedirs(os.path.dirname(target), exist_ok=True)
    shutil.move(rec["recycled_path"], target)
    with db.connect() as conn:
        conn.execute("UPDATE recycled_file SET restored_at = datetime('now') WHERE id = ?", (record_id,))
    stash_target = to_stash(target)
    result = {"ok": True, "path": stash_target, "scene_id": None, "joined": False, "note": None}
    stash_client.wait_for_job(stash_client.scan_paths([stash_target]), timeout=scan_timeout)
    scanned = stash_client.find_scene_by_path(stash_target)
    if scanned is None and rec.get("oshash"):  # a rename plugin may have renamed the file during the scan: its hash still finds it
        for hit in stash_client.other_files_with_oshash(rec["oshash"]):
            scanned = stash_client.find_scene_by_path(hit["path"])
            if scanned:
                result["path"] = hit["path"]
                break
    if scanned is None:
        result["note"] = "the file is back, but Stash has not picked it up yet (run a scan)"
        return result
    file_id = next((f["id"] for f in scanned.get("files") or [] if f["path"] == result["path"]), None)
    result["scene_id"] = scanned["id"]
    original = None
    if rec.get("stash_scene_id") and str(rec["stash_scene_id"]) != str(scanned["id"]) and stash_client.scene_files_detail(rec["stash_scene_id"]) is not None:
        original = str(rec["stash_scene_id"])
    if original is None and rec.get("provider_scene_id"):
        endpoint = stash_client.theporndb_endpoint if rec.get("provider") == "theporndb" else stash_client.stashdb_endpoint
        try:
            other = stash_client.find_scene_by_stashdb_id(rec["provider_scene_id"], endpoint)
        except Exception:
            logger.exception("restore: provider-id lookup for %s failed", rec["provider_scene_id"])
            other = None
        if other and str(other["id"]) != str(scanned["id"]):
            original = str(other["id"])
    if original and file_id is not None:
        held = stash_client.scene_files_detail(scanned["id"]) or []
        stash_client.assign_file(original, file_id)
        if len(held) <= 1:  # the scene the scan made for the file holds nothing else: it is empty now
            stash_client.destroy_scene(scanned["id"], delete_file=False)
        result.update(scene_id=original, joined=True)
    elif rec.get("provider_scene_id") and tag is not None:
        tag(result["path"], rec["provider_scene_id"], rec.get("provider"))
    return result
