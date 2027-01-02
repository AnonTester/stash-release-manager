"""Milestone 2's own import/rename/move step (2026-09-17) -- what
Whisparr's own `DownloadedMovieImportService` would otherwise do, now
that `enableCompletedDownloadHandling` is turned off on the real
instance so Whisparr stops racing us to it.

Runs against whatever download_sources.py's pluggable source reports
(today: WhisparrQueueSource, reading Whisparr's own `/queue`) -- this
module never talks to Whisparr's queue/movie endpoints directly, only
to the plain dicts that source produces, so Milestone 3's own download-
client source can be swapped in later without any change here.

Path translation: a source item's `output_path` is in whichever
namespace produced it -- Whisparr's own view of the shared library
volume (e.g. `/data/...`, from `WHISPARR_ROOT_FOLDER_PATH`) for
`WhisparrQueueSource`, or SABnzbd's own container path (e.g.
`/downloads/...`) for `SabnzbdSource` (2026-09-19, see
download_sources.py) -- this sidecar runs on a different machine than
either and has that same physical share mounted at a different
container path instead. `import_one()`/`run_file_import()` take the
matching `(source_remote_root, local_mount)` pair as plain arguments
rather than assuming which source produced the item; main.py picks the
right pair based on the active `file_import_source` setting.
`_to_local_path()` does the one-prefix-swap translation itself.
"""
import file_handling
import file_identity
import history
import known_release
import grp
import json
import logging
import os
import queue
import subprocess
import shutil
import threading
import time

import download_client_repo
import download_history_cleanup
import encode_queue
import file_naming
import library_check
import own_ids
import quality_detect
import recycle_bin
import import_progress
import release_repo
import transcode
from library_organize import PHASH_TOLERANCE
from sabnzbd_client import SabnzbdClient
from verification import verify_downloaded_file, phash_distance

logger = logging.getLogger(__name__)

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".wmv", ".mov", ".m4v", ".webm", ".flv", ".mpg", ".mpeg"}


def _to_local_path(remote_path, whisparr_root, local_media_mount):
    """Swaps Whisparr's own root-folder prefix for this sidecar's own
    local mount of the same share. Raises if `remote_path` doesn't
    actually start with `whisparr_root` -- that would mean either
    setting is wrong, better to fail loudly than silently operate on
    the wrong path."""
    whisparr_root = whisparr_root.rstrip("/")
    local_media_mount = local_media_mount.rstrip("/")
    if not remote_path.startswith(whisparr_root):
        raise ValueError(
            f"'{remote_path}' doesn't start with the configured Whisparr root folder "
            f"'{whisparr_root}' -- check the whisparr_root_folder_path/local_media_mount settings"
        )
    return local_media_mount + remote_path[len(whisparr_root):]


def source_missing_message(error, local_path, client_path):
    """Why the downloaded file was not found. The usual cause with a torrent client: it calls the folder by a path this container does not have
    (the download client's folder pair is empty or wrong) -- then both paths are named instead of the bare "no video file found"."""
    if os.path.exists(local_path):
        return str(error)
    return (f"the folder {local_path} does not exist in the sidecar (the download client reports {client_path}) -- "
            "check the download client's folder pair: the folder as the client calls it / as this program sees it")


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
# What sits next to pictures in a photo set (or next to any release) without being a video; anything else (an archive that is not unpacked yet,
# a partial file) means the download may still be turning into a video, so it is waited for.
HARMLESS_EXTENSIONS = {".nfo", ".txt", ".sfv", ".md5", ".url", ".diz", ".db", ".ini", ".xml", ".m3u", ".html", ".htm"}


def pictures_only(local_path):
    """True when `local_path` is a folder that holds pictures and nothing that could be, or become, a video (v0.315.9): a photo set that was
    grabbed as a scene. Such a download never imports, so it is rejected at once instead of being retried for ever."""
    if not os.path.isdir(local_path):
        return False
    images = 0
    for _root, _dirs, files in os.walk(local_path):
        for name in files:
            ext = os.path.splitext(name)[1].lower()
            if ext in IMAGE_EXTENSIONS:
                images += 1
            elif ext not in HARMLESS_EXTENSIONS:
                return False
    return images > 0


def _find_media_file(local_path):
    """`local_path` may already be a single file (some releases) or a
    folder (most -- the release's own folder, possibly alongside nfo/
    sample/subtitle files). Returns the largest video-extension file
    found, since a bigger file is virtually always the real release
    rather than a sample."""
    if os.path.isfile(local_path):
        return local_path
    candidates = []
    for root, _dirs, files in os.walk(local_path):
        for name in files:
            if os.path.splitext(name)[1].lower() in VIDEO_EXTENSIONS:
                full = os.path.join(root, name)
                candidates.append((os.path.getsize(full), full))
    if not candidates:
        raise FileNotFoundError(f"no video file found under {local_path}")
    return max(candidates, key=lambda c: c[0])[1]


_COPY_CHUNK = 8 * 1024 * 1024  # 8 MB


def _copy_with_progress(source_path, target_path, progress):
    """shutil.copy2() equivalent in 8 MB blocks, calling
    `progress(bytes_done, bytes_total)` about once a second (2026-09-26,
    import progress on the Activity page). Same result as copy2: data,
    then permission bits + timestamps via copystat()."""
    total = os.path.getsize(source_path)
    done, last_report = 0, 0.0
    with open(source_path, "rb") as src, open(target_path, "wb") as dst:
        while True:
            chunk = src.read(_COPY_CHUNK)
            if not chunk:
                break
            dst.write(chunk)
            done += len(chunk)
            now = time.monotonic()
            if progress and now - last_report >= 1.0:
                progress(done, total)
                last_report = now
    shutil.copystat(source_path, target_path)
    if progress:
        progress(done, total)


def _move_file(source_path, target_path, use_hardlinks, progress=None, keep_source=False):
    """Unlike Whisparr's own hardlink option (which deliberately keeps
    the source file in place, for an active torrent still being
    seeded), the source is always removed here once the target exists
    -- this project's own download client is usenet-only (SABnzbd, no
    seeding concept), so there's no reason to keep the download
    folder's own copy around, and leaving it behind would silently
    defeat `_cleanup_source_dir()`'s "remove the now-empty download
    folder" job every single time (confirmed live 2026-09-17: the
    first version of this function returned right after `os.link()`
    without removing the source, leaving the source folder non-empty
    forever).

    `keep_source` (v0.135.0, torrents): the download is still being seeded, so the source file stays where it is -- hard-linked into the
    library when `use_hardlinks` is on (and both are on one volume), else copied. Same as the *arr applications."""
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    if use_hardlinks:
        try:
            os.link(source_path, target_path)
            if not keep_source:
                os.remove(source_path)
            return
        except OSError:
            logger.info("_move_file: hardlink failed (likely cross-device), falling back to copy: %s -> %s",
                        source_path, target_path)
    if progress:
        _copy_with_progress(source_path, target_path, progress)
    else:
        shutil.copy2(source_path, target_path)
    if not keep_source:
        os.remove(source_path)


def _delete_extra_files(local_output_path):
    """Removes every file left behind under a completed download's own
    folder once its video has already been moved out by `_move_file()`
    (samples, nfo, thumbnails, subtitles, par2/sfv repair files, etc.)
    -- added 2026-09-19 per the user's own explicit request. This is
    NOT Whisparr's "Import Extra Files" feature (which copies
    subtitles/nfo into the library alongside the video); the user
    doesn't want that, just wants the download folder actually empty
    afterward so `_cleanup_source_dir()`'s "remove the now-empty
    download folder" step has something to do -- confirmed live
    2026-09-19 that without this, a leftover extra (a thumbnail, in
    that case) means the folder is never empty and sits there forever,
    since `_cleanup_source_dir()`'s `os.removedirs()` silently no-ops
    on a non-empty directory.

    `local_output_path` may already be a single file (nothing left to
    delete -- `_move_file()` already removed it) or a folder; this only
    does anything for the folder case. Best-effort per file/subfolder,
    same reasoning as `_cleanup_source_dir()` below -- one file this
    process can't remove (permissions, still open elsewhere) shouldn't
    fail the whole import that already succeeded."""
    if os.path.isfile(local_output_path):
        return
    for root, dirs, files in os.walk(local_output_path, topdown=False):
        for name in files:
            try:
                os.remove(os.path.join(root, name))
            except OSError:
                logger.warning("_delete_extra_files: couldn't remove leftover file %s",
                                os.path.join(root, name))
        for name in dirs:
            try:
                os.rmdir(os.path.join(root, name))
            except OSError:
                pass  # not empty (a leftover file above we couldn't remove) -- leave it


def _apply_permissions(target_path, set_permissions, chmod_folder, chown_group):
    """Whisparr's own Media Management > Permissions section (Set
    Permissions / chmod Folder / chown Group), added 2026-09-19 --
    third of the four re-prioritized Milestone 2 file-handling gaps.
    Only touches the imported file itself and its immediate containing
    folder (the scene's own folder) -- deliberately NOT recursive up
    into pre-existing Studio/library ancestor folders, which may
    already hold other scenes with permissions set for other reasons
    unrelated to this one import.

    `chmod_folder` is an octal string (e.g. "755"); the file itself
    gets that same mode with every execute bit cleared (standard
    convention -- a media file is never executable, only its
    containing folder needs the execute bit to be enterable).
    `chown_group` only changes the GROUP, never the owner (`-1` for
    uid) -- changing group membership is commonly permitted without
    root, changing owner usually isn't, and Whisparr's own setting is
    named "chown *Group*" specifically for the same reason.

    Best-effort: a permission/chown failure (e.g. this process isn't in
    the target group, or isn't allowed to chmod at all on this
    filesystem) is logged and swallowed rather than failing an import
    that otherwise succeeded -- same reasoning as
    `_cleanup_source_dir()`'s own best-effort cleanup."""
    if not set_permissions or (not chmod_folder and not chown_group):
        return
    folder_path = os.path.dirname(target_path)
    try:
        gid = None
        if chown_group:
            try:
                gid = int(chown_group)
            except ValueError:
                gid = grp.getgrnam(chown_group).gr_gid

        for path, is_folder in ((folder_path, True), (target_path, False)):
            if chmod_folder:
                mode = int(chmod_folder, 8)
                os.chmod(path, mode if is_folder else (mode & 0o666))
            if gid is not None:
                os.chown(path, -1, gid)
    except (OSError, LookupError, ValueError) as e:
        logger.warning("_apply_permissions: couldn't set permissions/group on %s: %s", target_path, e)


# Set by main.py: called as hook(original_path, recycled_path, info) after every file went to the recycle bin, so the bin knows where a file came
# from and the Settings page can put it back (recycle_bin.record / restore, v0.274.0).
recycle_record_hook = None


def _target_of_another_scene(stash_client, remote_target_path, stash_id):
    """The Stash scene that holds the file at `remote_target_path` when that scene carries provider ids and none of them is `stash_id`: it is the
    library file of ANOTHER scene (e.g. a download of a wrong video that was kept for the scene it really is, and stayed where it was imported),
    not an earlier try for this one. None for anything else, and when Stash cannot be asked (v0.325.4)."""
    try:
        scene = stash_client.find_scene_by_path(remote_target_path)
    except Exception:
        logger.exception("could not ask Stash who holds %s", remote_target_path)
        return None
    ids = {str(i.get("stash_id")) for i in ((scene or {}).get("stash_ids") or []) if i.get("stash_id")}
    return scene if scene and ids and str(stash_id) not in ids else None


def _free_name_next_to(path):
    """`path` with " (2)", " (3)" ... before the extension: the first name that is free."""
    root, ext = os.path.splitext(path)
    for n in range(2, 100):
        candidate = f"{root} ({n}){ext}"
        if not os.path.exists(candidate):
            return candidate
    raise RuntimeError(f"no free file name next to {path}")


def _recycle_existing_target(target_path, local_media_mount, recycle_bin_path, info=None):
    """Moves whatever's already at `target_path` into the recycle bin
    instead of letting `_move_file()` below silently overwrite/destroy
    it (`os.link()` fails with `FileExistsError` when the target
    already exists, and the fallback `shutil.copy2()` overwrites in
    place) -- added 2026-09-19, the safety net the same day's real
    data-loss bug (see PROGRESS.md) didn't have. No-op in the
    overwhelming common case: a genuinely new scene has nothing at
    `target_path` yet.

    Recycled under a timestamp suffix (not the original name alone) so
    two replacements of the same scene don't collide with each other in
    the bin -- see recycle_bin.py's own cleanup job for when these
    actually get deleted for good."""
    if not os.path.exists(target_path):
        return None
    ref = (info or {}).get("ref")
    if ref:  # v0.339.1: the file at this path has to be the one Stash has (id, size, hash) -- a name is not enough
        good, why = file_identity.confirm(target_path, ref)
        if not good:
            raise file_identity.RecycleRefused(f"not recycled: {os.path.basename(target_path)} is not confirmed as the file Stash has "
                                               f"({file_identity.describe(ref)}): {why}")
    else:
        logger.info("_recycle_existing_target: %s recycled by its path only (no Stash file record given)", target_path)
    root = recycle_bin.recycle_bin_root(local_media_mount, recycle_bin_path)
    os.makedirs(root, exist_ok=True)
    dest = os.path.join(root, f"{os.path.basename(target_path)}.{int(time.time())}")
    shutil.move(target_path, dest)
    try:  # the retention counts from NOW, not from the file's old mtime (see recycle_bin.cleanup_recycle_bin)
        os.utime(dest, None)
    except OSError:
        pass
    logger.warning("_recycle_existing_target: %s already existed -- moved it to the recycle bin (%s) "
                    "before replacing it", target_path, dest)
    if recycle_record_hook is not None:
        try:
            recycle_record_hook(target_path, dest, info or {})
        except Exception:
            logger.exception("recycle record for %s could not be written (the file is in the bin all the same)", dest)
    return dest


def _cleanup_source_dir(output_path, root=None):
    """Best-effort: remove the now-empty download folder (and any empty parent directories left behind) -- swallows the error once a
    directory still has something left in it. Only ever removes EMPTY folders (rmdir), never a file.

    SABnzbd reports the finished job as the FILE (".../Job/Job.mp4") when the job holds one file, not as the folder (found 2026-12-01: 239
    empty job folders in the download folder). The file is gone after the import, so the path no longer is a file nor a folder: the folder
    it was in is cleaned instead. `root` (the client's downloads folder) and any mount point are never removed."""
    if os.path.isfile(output_path):
        return
    path = output_path.rstrip("/")
    stop = os.path.realpath(root) if root else None
    while path and path != "/":
        real = os.path.realpath(path)
        if os.path.ismount(real) or (stop and (real == stop or not real.startswith(stop + os.sep))):
            return
        if os.path.isdir(path):
            try:
                os.rmdir(path)
            except OSError:
                return  # not empty (or not ours to remove): the folders above it are not empty either
        path = os.path.dirname(path)


def _provider_client(provider, stashdb_client, get_provider_client):
    """Metadata client for a release's provider (2026-09-25 -- imports
    aren't StashDB-only any more). All of them share get_scene_detail()/
    get_scene_fingerprints() shapes, see theporndb_client.py."""
    if provider == "stashdb":
        return stashdb_client
    return get_provider_client(provider) if get_provider_client else None


def _provider_endpoint(provider, stash_client, provider_client):
    """The stash-box endpoint a provider's scene ids live on, for
    tagging via Stash's scraper: None = StashDB (stash_client's
    default), ThePornDB's stash-box, or a user-added stash-box's own URL."""
    if provider == "stashdb":
        return None
    if provider == "theporndb":
        return stash_client.theporndb_endpoint
    return getattr(provider_client, "url", None)


def _provider_label(provider):
    return {"stashdb": "StashDB", "theporndb": "ThePornDB"}.get(provider, provider)


def import_one(db, stash_client, stashdb_client, source_item, source_remote_root,
                source_local_mount, whisparr_root_folder_path, local_media_mount,
                scene_format, scene_folder_format, use_hardlinks, recycle_bin_path,
                set_permissions, chmod_folder, chown_group, get_provider_client=None):
    """Full pipeline for one completed download. Returns a short
    result dict for logging; never raises for an expected failure mode
    (missing file, verification mismatch) -- those are reported in the
    result instead so one bad item doesn't stop the rest of a batch.

    `source_remote_root`/`source_local_mount` translate `source_item`'s
    own `output_path` -- varies by which source produced it (see module
    docstring). `whisparr_root_folder_path`/`local_media_mount` are
    always the *destination* library's pair regardless of source, since
    the imported file always ends up in the same library either way."""
    stash_id = source_item["stash_id"]
    provider = source_item.get("provider") or "stashdb"
    # Live phase for the Activity page (2026-09-26, see import_progress.py);
    # always cleared again below -- once the file is moved, the database
    # (pending_import_path) carries the "verifying" phase instead.
    import_progress.set_phase(provider, stash_id, "preparing")
    try:
        return _import_one(db, stash_client, stashdb_client, source_item, source_remote_root,
                           source_local_mount, whisparr_root_folder_path, local_media_mount,
                           scene_format, scene_folder_format, use_hardlinks, recycle_bin_path,
                           set_permissions, chmod_folder, chown_group, get_provider_client, stash_id, provider)
    finally:
        if not encode_active(provider, stash_id):  # a queued / running encode keeps its own phase
            import_progress.clear(provider, stash_id)


def _import_one(db, stash_client, stashdb_client, source_item, source_remote_root,
                source_local_mount, whisparr_root_folder_path, local_media_mount,
                scene_format, scene_folder_format, use_hardlinks, recycle_bin_path,
                set_permissions, chmod_folder, chown_group, get_provider_client, stash_id, provider):
    provider_client = _provider_client(provider, stashdb_client, get_provider_client)
    if provider_client is None:
        return {"stash_id": stash_id, "status": "failed", "error": f"no metadata client for provider {provider!r}"}

    scene_detail = provider_client.get_scene_detail(stash_id)
    if scene_detail is None:
        # Permanent -- StashDB has genuinely lost this scene (deleted/
        # merged upstream), a retry will never succeed. Promoted to a
        # real 'import_failed' status (2026-09-23 -- previously this
        # was NEVER persisted at all, the release just silently stayed
        # 'sent_to_whisparr' forever) with no retry offered on the
        # Activity page for this reason code.
        gone = f"{_provider_label(provider)} no longer has this scene"
        release_repo.set_status_for_scene(db, provider, stash_id, "import_failed")
        release_repo.set_import_error_for_scene(db, provider, stash_id, "scene_gone", gone)
        history.scene("error", "import", f"Import failed: {gone}", provider, stash_id)
        return {"stash_id": stash_id, "status": "failed", "error": gone}

    # A client with its own path mapping (qBittorrent: remote/local path of the client) overrides the run's SABnzbd downloads pair.
    local_output_path = _to_local_path(source_item["output_path"], source_item.get("remote_root") or source_remote_root,
                                       source_item.get("local_mount") or source_local_mount)
    keep_source = bool(source_item.get("keep_source"))
    try:
        source_file = _find_media_file(local_output_path)
    except FileNotFoundError as e:
        # Deliberately does NOT change status (stays 'sent_to_whisparr')
        # -- 2026-09-23, user's own explicit choice: could be a genuine
        # race (source file not fully synced yet) or permanent (someone
        # deleted the download), can't tell which from here, so let the
        # existing automatic per-cycle retry keep running unchanged.
        # Only the reason becomes visible now (Activity page's "Stuck"
        # section), where it was previously silent.
        if pictures_only(local_output_path):
            return _reject_pictures_only(db, provider, stash_id, local_output_path, keep_source=keep_source)
        error = source_missing_message(e, local_output_path, source_item["output_path"])
        release_repo.set_import_error_for_scene(db, provider, stash_id, "source_missing", error)
        history.scene("warning", "import", "Downloaded file not found -- retrying automatically", provider, stash_id,
                      details={"error": error}, dedupe_minutes=24 * 60)
        return {"stash_id": stash_id, "status": "failed", "error": error}

    rejected = _reject_unreadable(db, provider, stash_id, source_file, local_output_path,
                                  local_media_mount, recycle_bin_path, keep_source=keep_source)
    if rejected is not None:
        return rejected
    reencoded = _maybe_reencode(db, provider, stash_id, source_file)
    if reencoded is not None:
        if reencoded.get("status") in ("failed", "waiting_encode"):
            return {"stash_id": stash_id, **reencoded}
        original_file, source_file = source_file, reencoded["file"]
    rejected = _reject_unwanted_resolution(db, provider, stash_id, source_file, local_output_path,
                                           local_media_mount, recycle_bin_path, keep_source=keep_source, stash_client=stash_client)
    if rejected is not None:
        return rejected

    # Source tag from the ORIGINAL release name when known (the download's
    # own file name often drops it), VR width class for VR scenes.
    rows = release_repo.list_rows_for_scene(db, provider, stash_id)
    release_name = (rows[0].get("grabbed_title") if rows else None) or os.path.basename(source_file)
    is_vr = bool(rows and rows[0].get("is_vr"))
    from routers.settings import get_setting_value  # (here, not at the top: routers.settings imports half the app)
    setting = lambda key: get_setting_value(db, key, "")  # noqa: E731
    inbox_only = not file_handling.enabled(setting)
    if inbox_only:
        # v0.339.0: file handling is off -- the download is verified and tagged as usual but not named or placed by this sidecar: it goes to the inbox
        # (one folder per download, named after the release, the file keeps its name) or, for an upgrade, next to the file it replaces
        planned = _inbox_target(db, setting, rows, source_file, local_output_path, local_media_mount, release_name,
                                original_name=os.path.basename(original_file if reencoded is not None else source_file))
        if planned.get("error"):
            release_repo.set_import_error_for_scene(db, provider, stash_id, "inbox_invalid", planned["error"])
            history.scene("error", "import", f"Not imported: {planned['error']}", provider, stash_id)
            return {"stash_id": stash_id, "status": "failed", "error": planned["error"]}
        target_path = planned["target"]
        history.scene("info", "import", f"File handling is off: the file is kept as {planned['shown']} ({planned['where']})", provider, stash_id)
    else:
        quality_full = quality_detect.detect_quality(source_file, release_name, is_vr=is_vr)
        naming_studio = _studio_name_for_naming(stash_client, stashdb_client, provider, provider_client, scene_detail)
        if naming_studio:
            scene_detail = {**scene_detail, "studio": {**(scene_detail.get("studio") or {}), "name": naming_studio}}
        scene_tags = [t for t in str((rows[0].get("tags") if rows else "") or "").split("|") if t] + (["VR"] if is_vr else [])
        tokens = file_naming.build_tokens(scene_detail, quality_full, tags=scene_tags,
                                          options=file_naming.naming_options(lambda key: get_setting_value(db, key, "[]")))
        extension = os.path.splitext(source_file)[1]
        relative_target = file_naming.render_path(scene_folder_format, scene_format, tokens, extension)
        target_path = os.path.join(local_media_mount.rstrip("/"), relative_target.lstrip("/"))

        # v0.325.4: the name comes from this scene's own data, so every download for it aims at the same path. A file that sits there as the library
        # file of another scene (kept from an earlier wrong download) is not ours to replace: the new file gets the next free name instead. Before, it
        # went to the recycle bin and its scene was left with the new video.
        if os.path.exists(target_path):
            remote_existing = whisparr_root_folder_path.rstrip("/") + target_path[len(local_media_mount.rstrip("/")):]
            holder = _target_of_another_scene(stash_client, remote_existing, stash_id)
            if holder is not None:
                free = _free_name_next_to(target_path)
                history.scene("warning", "import", f"The file name {os.path.basename(target_path)!r} is the library file of the scene {holder.get('title') or holder.get('id')!r}"
                              f" (Stash scene {holder.get('id')}): the new file is named {os.path.basename(free)!r} instead of replacing it", provider, stash_id)
                target_path = free
        _recycle_existing_target(target_path, local_media_mount, recycle_bin_path)

    if reencoded is not None:  # marked BEFORE the move: the verification that follows must not compare fingerprints of a new encode
        release_repo.set_import_error_for_scene(db, provider, stash_id, "reencoded", reencoded["detail"])
    copy_started = time.time()
    _move_file(source_file, target_path, use_hardlinks,
               progress=lambda done, total: import_progress.update_copy(provider, stash_id, done, total, copy_started),
               keep_source=False if reencoded is not None else keep_source)  # the encoded copy is ours; a torrent's original stays
    if inbox_only:
        _copy_subtitles(local_output_path, source_file, target_path, use_hardlinks, keep_source)
    if reencoded is not None:
        _forget_encode(stash_id)
        if not keep_source:  # the 2160p original is not needed any more: the encode replaced it (a torrent's original stays for seeding)
            try:
                os.remove(original_file)
            except OSError:
                logger.warning("could not remove the 2160p original %s after the re-encode", original_file)
    _apply_permissions(target_path, set_permissions, chmod_folder, chown_group)
    if not keep_source:  # a torrent's folder stays complete for seeding
        _delete_extra_files(local_output_path)
        _cleanup_source_dir(local_output_path, source_item.get("local_mount") or source_local_mount)

    remote_target_path = whisparr_root_folder_path.rstrip("/") + target_path[len(local_media_mount.rstrip("/")):]

    # Recorded BEFORE scan/verify, not after -- this is the one piece
    # retry_pending_verifications() needs to re-locate this exact file
    # later if verification doesn't resolve on the first attempt below
    # (the original download-folder source item is already gone by
    # this point, per _cleanup_source_dir() above, so nothing else
    # could find it again). Cleared once verification reaches a
    # terminal answer (True or False); left set for `None` on purpose.
    release_repo.set_pending_import_path_for_scene(db, provider, stash_id, remote_target_path)

    # Fire-and-forget since 2026-09-25 (was: wait_for_job() up to 600s,
    # then verify inline). With Stash's job queue busy -- a long
    # Generate job for a big VR file was enough, seen live -- every
    # import sat out the full 600s, blocked the whole run and ended in a
    # TimeoutError. Now verification is event-driven instead: Stash's
    # Scene.Create.Post hook (see stash-release-manager.yml) calls
    # verify_created_scene() below the moment the scan creates the
    # scene, and retry_pending_verifications() at the end of every
    # import run stays the safety net for anything the hook missed.
    stash_client.scan_paths([remote_target_path])
    return {"stash_id": stash_id, "status": "moved_unverified", "path": remote_target_path}


def _inbox_target(db, setting, rows, source_file, local_output_path, local_media_mount, release_name, original_name):
    """Where a finished download goes while file handling is off (v0.339.0): {"target", "shown", "where"} or {"error"}.
    An upgrade goes next to the file it replaces (setting upgrade_placement = target, the default); everything else into the inbox: a folder of its
    own named after the release (" (2)" when that name is taken), the file under its own name -- or the release title when its name is obfuscated."""
    title = next((r.get("grabbed_title") for r in rows or [] if r.get("grabbed_title")), None)
    name = file_handling.file_name_for(original_name, title)
    root = (setting("whisparr_root_folder_path") or "/data").rstrip("/")
    old_remote = next((r.get("upgrade_of") for r in rows or [] if r.get("upgrade_of")), None)
    if old_remote and file_handling.upgrade_placement(setting) == "target" and old_remote.startswith(root + "/"):
        folder = os.path.dirname(local_media_mount.rstrip("/") + old_remote[len(root):])
        if os.path.isdir(folder):
            target = os.path.join(folder, name)
            if os.path.exists(target):
                target = _free_name_next_to(target)
            return {"target": target, "shown": os.path.basename(target), "where": "next to the file it replaces"}
    inbox = file_handling.inbox_local(setting, local_media_mount)
    if inbox is None:
        return {"error": f"the inbox folder ({file_handling.inbox_remote(setting)}) is not below the library root ({root}): set it in Settings > Import & Naming > File handling"}
    folder = file_handling.unique_folder(inbox, title, os.path.splitext(original_name)[0])
    return {"target": os.path.join(folder, name), "shown": f"{os.path.basename(folder)}/{name}", "where": "in the inbox"}


def _copy_subtitles(local_output_path, source_file, target_path, use_hardlinks, keep_source):
    """Subtitle files of a download folder go next to the video in the inbox (nothing else of the download does). Best effort."""
    if not os.path.isdir(local_output_path):
        return
    for sub in file_handling.subtitle_files(local_output_path):
        try:
            name = file_handling.subtitle_target_name(os.path.basename(sub), os.path.basename(source_file), os.path.basename(target_path))
            destination = os.path.join(os.path.dirname(target_path), name)
            if not os.path.exists(destination):
                _move_file(sub, destination, use_hardlinks, keep_source=keep_source)
        except Exception:
            logger.exception("couldn't copy the subtitle file %s into the inbox", sub)


# Serializes the verify -> tag -> status-update step between the hook
# endpoint (verify_created_scene()) and the import run's own
# retry_pending_verifications(), which can overlap -- both run in this
# one sidecar process, just on different threads.
_finalize_lock = threading.Lock()

# Called with the new Stash scene id after a successful import (set by
# main.py, 2026-09-26: the VR "is it really stereo?" check). Runs in its
# own thread -- it reads frames from the file and must not hold up the
# import pipeline.
after_import_hook = None
# Upgrade search (2026-09-26, upgrades.py): called as
# (provider, stash_id, new_path, verified) once an import finishes, so an
# upgrade download can retire the file it replaces. Synchronous, cheap.
upgrade_import_hook = None
# callable(provider, stash_id) -> bool: is this import an upgrade download?
upgrade_is_pending = None


def _studio_name_for_naming(stash_client, stashdb_client, provider, provider_client, scene_detail, link=True):
    """Which spelling of the studio goes into file and folder names
    (2026-09-28, user rule): StashDB's name whenever the studio HAS a
    StashDB id; ThePornDB's (or another stash-box's) only when it has
    none. Found live: a ThePornDB import landed in "IntimatePOV/" next to
    every other file in StashDB's "Intimate POV/".

    A StashDB scene already carries StashDB's name -> None (keep it). For
    another provider the local Stash studio is looked up by that
    provider's studio id first; only without such an id by name/alias
    (spaces/punctuation ignored, unambiguous only) -- and then the local
    studio gets that provider's id linked, so the next import finds it by
    id (user: linked ids make the name search unnecessary). If that local
    studio carries a StashDB id, StashDB's current name is used.
    None = keep the provider's name. Best-effort.
    (Files already imported under another spelling are moved by the later
    bulk rename/move maintenance feature, not here.)"""
    if provider == "stashdb" or stashdb_client is None:
        return None
    studio = scene_detail.get("studio") or {}
    if not studio.get("name") and not studio.get("id"):
        return None
    try:
        endpoint = _provider_endpoint(provider, stash_client, provider_client)
        local_id = None
        if studio.get("id") and endpoint:
            local = stash_client.find_studio_by_stash_id(studio["id"], endpoint)
            local_id = local["id"] if local else None
        if local_id is None:
            local_id = stash_client.find_studio_id_by_name(studio.get("name"))
            if local_id is None:
                return None
            if link and studio.get("id") and endpoint:  # link=False: a preview writes nothing
                stash_client.add_studio_stash_id(local_id, endpoint, studio["id"])
        stashdb_id = next((s["stash_id"] for s in stash_client.studio_stash_ids(local_id)
                           if s["endpoint"] == stash_client.stashdb_endpoint), None)
        if not stashdb_id:
            return None
        return stashdb_client.get_studio_name(stashdb_id)
    except Exception:
        logger.exception("couldn't resolve the StashDB name for studio %r, using the provider's name",
                         studio.get("name"))
        return None


def unreadable(local_path, timeout=60):
    """None when ffprobe reads the file as a video (or ffprobe is not installed / the share is too slow to tell); else a short reason (v0.164.0). A download
    can be "completed" in SABnzbd and still be junk (a failed unpack, an obfuscated post renamed .wmv) -- found with "All Star POV": 660 MB of random bytes."""
    if shutil.which("ffprobe") is None:
        return None
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "default=nw=1", local_path],
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    if r.returncode != 0 or "codec_type=video" not in r.stdout:
        return ((r.stderr.strip().splitlines() or ["no video stream found"])[-1])[:200]
    return None


def _reject_unreadable(db, provider, stash_id, source_file, local_output_path,
                       local_media_mount, recycle_bin_path, keep_source=False):
    """Post-download readability check (v0.165.1, same idea as the movie import): a "completed" download that ffprobe cannot
    read as a video (failed unpack, obfuscated junk) can give no fingerprints and would only land in the library as a broken
    scene. Like _reject_unwanted_resolution(): the release is blocklisted for this scene, the file goes to the recycle bin
    (reversible) and the scene is searched again. Returns the result dict then, else None."""
    reason = unreadable(source_file)
    if not reason:
        return None
    rows = release_repo.list_rows_for_scene(db, provider, stash_id)
    title = rows[0].get("grabbed_title") if rows else None
    detail = (f"The downloaded file \"{os.path.basename(source_file)}\" is not a readable video ({reason}) -- probably a failed unpack. "
              "Nothing was imported; the release is blocklisted, "
              + ("the torrent stays in the client" if keep_source else "the file went to the recycle bin") + ", and the scene is searched again")
    logger.warning("scene %s: %s", stash_id, detail)
    if title:
        release_repo.add_review_rejected_title(db, provider, stash_id, title, exact=True)  # this file only, other encodes may be fine
    try:
        if not keep_source:
            _recycle_existing_target(source_file, local_media_mount, recycle_bin_path)
            _delete_extra_files(local_output_path)
            _cleanup_source_dir(local_output_path)
    except Exception:
        logger.exception("couldn't move the unreadable download %s to the recycle bin", source_file)
    release_repo.set_download_job_for_scene(db, provider, stash_id, None, None)
    release_repo.set_import_error_for_scene(db, provider, stash_id, "unreadable", detail)
    history.scene("warning", "import", f"Download rejected: {detail}", provider, stash_id)
    return {"stash_id": stash_id, "status": "failed", "error": detail}


def _reject_pictures_only(db, provider, stash_id, local_output_path, keep_source=False):
    """The finished download holds only pictures (a photo set, v0.315.9): there is nothing to import and a retry never helps. Like
    _reject_unreadable(): this release name is blocklisted for the scene and the scene is searched again. A torrent stays in the client (the
    user's to remove); a usenet download's pictures are removed from the download folder (nothing of value, nothing left to retry)."""
    rows = release_repo.list_rows_for_scene(db, provider, stash_id)
    title = rows[0].get("grabbed_title") if rows else None
    detail = ("The download holds only pictures, no video (a photo set) -- nothing was imported; the release is blocklisted "
              + ("(the torrent stays in the client)" if keep_source else "(its files were removed from the download folder)")
              + " and the scene is searched again")
    logger.warning("scene %s: %s", stash_id, detail)
    if title:
        release_repo.add_review_rejected_title(db, provider, stash_id, title, exact=True)
    if not keep_source:
        try:
            _delete_extra_files(local_output_path)
            _cleanup_source_dir(local_output_path)
        except Exception:
            logger.exception("couldn't clean the pictures-only download %s", local_output_path)
    release_repo.set_download_job_for_scene(db, provider, stash_id, None, None)
    release_repo.set_import_error_for_scene(db, provider, stash_id, "pictures_only", detail)
    history.scene("warning", "import", f"Download rejected: {detail}", provider, stash_id)
    return {"stash_id": stash_id, "status": "failed", "error": detail}


# --- Re-encode as its own stage (v0.219.0) -----------------------------------------------------------------------------------------
# The encode takes an hour on a small NAS, so it must not hold the import run (and with it every other finished download) up: _maybe_reencode()
# only QUEUES the job (encode_queue.py) and returns "waiting_encode". The sidecar's own thread encodes one file at a time -- or, with the setting
# encode_target = "worker", an encode worker on another machine does (routers/encode_worker.py, v0.220.0). Either side writes a marker next to
# the result and starts an import run, which then finds the finished encode and imports it like a download. A restart loses the queue and a
# running local encode (no marker): the next import run queues it again.
_encode_thread = None
_encode_thread_guard = threading.Lock()
_encode_db = None
on_encode_done = None   # set by main.py: starts an import run


def encode_active(provider, stash_id):
    return encode_queue.active(provider, stash_id)


def _transcode_dir():
    path = os.path.join(os.environ.get("DATA_DIR", "/data"), "transcode")
    os.makedirs(path, exist_ok=True)
    return path


def _marker_path(stash_id):
    return os.path.join(_transcode_dir(), f"{stash_id}.done.json")


def _finished_encode(stash_id, source_file):
    """{"file", "detail"} of a finished encode of exactly this download, else None (a marker of another file is dropped)."""
    marker = _marker_path(stash_id)
    try:
        with open(marker) as f:
            data = json.load(f)
        if (data.get("source") == source_file and data.get("source_size") == os.path.getsize(source_file)
                and os.path.exists(data.get("file", ""))):
            return {"file": data["file"], "detail": data["detail"]}
    except (OSError, ValueError):
        pass
    _forget_encode(stash_id)
    return None


def _forget_encode(stash_id):
    try:
        os.remove(_marker_path(stash_id))
    except OSError:
        pass


def _pending_verify_path(stash_id):
    return os.path.join(_transcode_dir(), f"{stash_id}.verify.json")


def _write_pending_verify(stash_id, source_file, dst, worker, seconds, hw, codec):
    """A worker's finished encode that the sidecar is about to check: written to disk first, because the check takes minutes and a restart in
    between would lose it (the job queue is in memory) -- the worker would then encode the whole file a second time (found 2026-11-15)."""
    try:
        with open(_pending_verify_path(stash_id), "w") as f:
            json.dump({"source": source_file, "dst": dst, "worker": worker, "seconds": int(seconds or 0), "hw": bool(hw), "codec": codec}, f)
    except OSError:
        logger.warning("could not record the pending check of the encode of %s", stash_id, exc_info=True)


def _pending_verify(stash_id, source_file):
    """The recorded check of this download's finished encode, when it is still valid (same download, the encoded file is there), else None."""
    try:
        with open(_pending_verify_path(stash_id)) as f:
            data = json.load(f)
        if data.get("source") == source_file and os.path.exists(data.get("dst", "")):
            return data
    except (OSError, ValueError):
        pass
    _drop_pending_verify(stash_id)
    return None


def _drop_pending_verify(stash_id):
    try:
        os.remove(_pending_verify_path(stash_id))
    except OSError:
        pass


def _resume_verify(db, provider, stash_id, source_file, plan_info, pending):
    """After a restart: check the finished encode of a worker again instead of queueing the whole encode a second time."""
    encode_queue.add(db, provider, stash_id, source_file, plan_info)
    encode_queue.adopt(provider, stash_id, pending["worker"])
    encode_queue.start_verify(provider, stash_id, pending["worker"])
    import_progress.set_phase(provider, stash_id, "encoding", percentage=0, method=f"{pending['worker']}: checking the result", checking=True,
                              started_at=int(time.time()))
    history.scene("info", "import", f"Checking the finished encode of {pending['worker']} again (the sidecar was restarted while it was checked) "
                  "-- it is not encoded a second time", provider, stash_id)
    threading.Thread(target=_verify_remote_result, args=(provider, stash_id, pending["worker"], pending["seconds"], pending["hw"], pending["codec"]),
                     daemon=True, name=f"verify-encode-{stash_id[:8]}").start()


def _reencode_plan(db, provider, stash_id, source_file):
    """None when this download needs no re-encode, a failed-result dict when it cannot be done, else {"info": probe of the source}."""
    rows = release_repo.list_rows_for_scene(db, provider, stash_id)
    if not rows:
        return None
    row = rows[0]
    if row.get("is_vr") or row.get("upgrade_of"):
        return None
    import indexer_search
    from routers.settings import encoder_enabled, resolve_quality_profiles
    if not encoder_enabled(db) and _pending_verify(stash_id, source_file) is None:
        return None  # switched off: imported as it is (a finished encode that only waits for its check is still used)
    if 2160 not in indexer_search.fallback_resolutions(db, row.get("scene_date")):
        return None  # switched off, or the scene is too young for a last resort
    profile, _ = resolve_quality_profiles(db)
    if 2160 in ((profile or {}).get("resolutions") or []):
        return None  # 2160p is wanted as it is
    info = transcode.probe(source_file)
    if not info or not info.get("height"):
        return None
    if quality_detect.vr_label(info["width"], info["height"]):
        return None
    if max(info["height"], int(info["width"] * 9 / 16)) < 2160:
        return None
    try:
        need = os.path.getsize(source_file) // 2
        if shutil.disk_usage(_transcode_dir()).free < need:
            raise OSError(f"not enough free space in {_transcode_dir()} (about {need // 10**9} GB needed)")
    except OSError as e:
        return _encode_failed(db, provider, stash_id, str(e))
    return {"info": info}


def _maybe_reencode(db, provider, stash_id, source_file):
    """A 2160p download taken as a last resort (indexer_search.fallback_resolutions(): the scene is old enough, nothing in the quality profile
    existed) is scaled down to 1080p before the import (v0.218.0, transcode.py). Returns None when this download needs nothing,
    {"file", "detail"} for a finished encode (in DATA_DIR/transcode, moved into the library like a download), {"status": "waiting_encode"}
    while the job is queued or running (v0.219.0), or a failed-result dict ({"status": "failed", ...}) when the encode did not work --
    nothing is imported then and the download stays where it is. With the video encoder switched off the download is imported as it is."""
    from routers.settings import encoder_enabled
    if not encoder_enabled(db):
        encode_queue.drop_waiting(provider, stash_id)  # a running encode still finishes
    if encode_active(provider, stash_id):
        return {"status": "waiting_encode"}
    done = _finished_encode(stash_id, source_file)
    if done is not None:
        return done
    plan = _reencode_plan(db, provider, stash_id, source_file)
    if plan is None or plan.get("status") == "failed":
        return plan
    global _encode_db
    _encode_db = db
    pending = _pending_verify(stash_id, source_file)
    if pending is not None:
        _resume_verify(db, provider, stash_id, source_file, plan["info"], pending)
        return {"status": "waiting_encode"}
    encode_queue.add(db, provider, stash_id, source_file, plan["info"])
    _ensure_encode_thread()
    from routers.settings import get_setting_value
    import_progress.set_phase(provider, stash_id, "waiting_encode",
                              can_local=get_setting_value(db, "encode_target", "nas") == "worker")
    history.scene("info", "import", "Download complete -- queued for the re-encode to 1080p", provider, stash_id)
    return {"status": "waiting_encode"}


def _ensure_encode_thread():
    global _encode_thread
    with _encode_thread_guard:
        if _encode_thread is None or not _encode_thread.is_alive():
            _encode_thread = threading.Thread(target=_encode_worker, daemon=True, name="srm-encode")
            _encode_thread.start()


def _local_may_encode():
    """(wants_worker, wait_hours): whether the sidecar leaves jobs to a worker, and after how many hours it takes them itself (0 = never)."""
    from routers.settings import get_setting_value
    try:
        hours = float(get_setting_value(_encode_db, "encode_worker_wait_hours", "0") or 0)
    except ValueError:
        hours = 0.0
    return get_setting_value(_encode_db, "encode_target", "nas") == "worker", hours


def _encode_worker():
    while True:
        wants_worker, hours = _local_may_encode()
        from routers.settings import encoder_enabled
        job = encode_queue.claim_local(wants_worker, hours) if encoder_enabled(_encode_db) else None
        if job is None:
            time.sleep(3)
            continue
        db, provider, stash_id = job["db"], job["provider"], job["stash_id"]
        try:
            _run_encode(db, provider, stash_id, job["source"], job["info"])
        except Exception:
            logger.exception("re-encode of scene %s crashed", stash_id)
            try:
                _encode_failed(db, provider, stash_id, "unexpected error, see the sidecar log")
            except Exception:
                logger.exception("could not record the failed encode of scene %s", stash_id)
        finally:
            _encode_finished(provider, stash_id)


def _encode_finished(provider, stash_id):
    encode_queue.remove(provider, stash_id)
    import_progress.clear(provider, stash_id)
    if on_encode_done:
        try:
            on_encode_done()
        except Exception:
            logger.exception("could not start the import run after an encode")


def remote_output_path(source_file, stash_id, info):
    """Where an encode worker writes its result: next to the download (both machines see that folder)."""
    return os.path.join(os.path.dirname(source_file), f"{stash_id}.srm-encode{transcode.output_extension(info)}")


def _write_marker(db, provider, stash_id, source_file, info, dst, hw, codec, seconds, out):
    detail = (f"Re-encoded from {info['width']}x{info['height']} to {out.get('width')}x{out.get('height')} {'H.264' if codec == 'h264' else 'HEVC'} "
              f"({'hardware' if hw else 'software'}, {seconds // 60} min {seconds % 60} s, "
              f"{os.path.getsize(source_file) / 1e9:.1f} GB -> {os.path.getsize(dst) / 1e9:.1f} GB) -- new file hashes, checked by phash after the scan")
    with open(_marker_path(stash_id), "w") as f:
        json.dump({"file": dst, "detail": detail, "source": source_file, "source_size": os.path.getsize(source_file)}, f)
    history.scene("info", "import", detail, provider, stash_id)


def finish_remote_encode(provider, stash_id, worker, ok, error=None, seconds=None, hw=False, codec="h265"):
    """An encode worker reports its result (routers/encode_worker.py). The sidecar checks the file itself before it trusts it -- in the
    background: decoding the whole file takes minutes on a NAS and the worker's request would time out (found 2026-10-17)."""
    encode_queue.adopt(provider, stash_id, worker)  # a restart queued the job again unclaimed while this worker kept encoding it
    job = encode_queue.get(provider, stash_id)
    if not job or job["claimed_by"] != worker:
        return {"error": "this encode is not (or no longer) assigned to this worker"}
    db = job["db"]
    if not ok:
        try:
            _encode_failed(db, provider, stash_id, f"{worker}: {error or 'the encode failed'}")
        finally:
            _encode_finished(provider, stash_id)
        return {"ok": True, "recorded": "failed"}
    encode_queue.start_verify(provider, stash_id, worker)
    _write_pending_verify(stash_id, job["source"], remote_output_path(job["source"], stash_id, job["info"]), worker, seconds, hw, codec)
    import_progress.set_phase(provider, stash_id, "encoding", percentage=0, method=f"{worker}: checking the result", checking=True, started_at=int(time.time()))
    threading.Thread(target=_verify_remote_result, args=(provider, stash_id, worker, seconds, hw, codec), daemon=True,
                     name=f"verify-encode-{stash_id[:8]}").start()
    return {"ok": True, "recorded": "verifying"}


def _verify_remote_result(provider, stash_id, worker, seconds, hw, codec):
    job = encode_queue.get(provider, stash_id)
    if not job:
        return
    db, source_file, info = job["db"], job["source"], job["info"]
    dst = remote_output_path(source_file, stash_id, info)
    try:
        started = int(time.time())
        problem = transcode.verify_output(
            dst, info, progress=lambda pct, speed, left: import_progress.set_phase(
                provider, stash_id, "encoding", percentage=pct, speed_x=speed, seconds_left=left,
                method=f"{worker}: checking the result", checking=True, started_at=started))
        if problem:
            transcode._remove(dst)
            _encode_failed(db, provider, stash_id, f"{worker}: {problem}")
            return
        _write_marker(db, provider, stash_id, source_file, info, dst, hw, codec, int(seconds or 0), transcode.probe(dst) or {})
    except Exception as e:  # noqa: BLE001
        logger.exception("checking the result of %s failed", stash_id)
        _encode_failed(db, provider, stash_id, f"{worker}: checking the result failed ({type(e).__name__}: {e})")
    finally:
        _drop_pending_verify(stash_id)  # (a restart in the middle never gets here: the record stays and the check is resumed)
        _encode_finished(provider, stash_id)


def _run_encode(db, provider, stash_id, source_file, info):
    from routers.settings import get_setting_value
    dst = os.path.join(_transcode_dir(), f"{stash_id}{transcode.output_extension(info)}")
    try:
        quality = int(get_setting_value(db, "transcode_quality", "24") or 24)
    except ValueError:
        quality = 24
    hw_mode = get_setting_value(db, "transcode_hw", "auto")
    codec = "h264" if get_setting_value(db, "transcode_codec", "h265") == "h264" and not info.get("hdr") else "h265"
    preset = get_setting_value(db, "transcode_preset", "fast")
    method = transcode.method_label("off" if info.get("hdr") else hw_mode, codec)
    import_progress.set_phase(provider, stash_id, "encoding", percentage=0, method=method)
    history.scene("info", "import", f"Re-encoding {info['width']}x{info['height']} to 1080p before the import ({method})", provider, stash_id)
    res = transcode.transcode(source_file, dst, quality=quality, hw_mode=hw_mode, info=info, codec=codec, preset=preset,
                              progress=lambda pct, speed, left: import_progress.set_phase(provider, stash_id, "encoding", percentage=pct,
                                                                                         speed_x=speed, seconds_left=left, method=method))
    if not res["ok"]:
        _encode_failed(db, provider, stash_id, res["error"])
        return
    _write_marker(db, provider, stash_id, source_file, info, dst, res["hw"], res.get("codec", "h265"), res["seconds"], res["out"] or {})


def _encode_failed(db, provider, stash_id, error):
    detail = f"Re-encoding the 2160p download to 1080p failed: {error}. Nothing was imported; the download is still in place."
    logger.warning("scene %s: %s", stash_id, detail)
    release_repo.set_status_for_scene(db, provider, stash_id, "import_failed")
    release_repo.set_import_error_for_scene(db, provider, stash_id, "encode_failed", detail)
    history.scene("error", "import", detail, provider, stash_id)
    return {"stash_id": stash_id, "status": "failed", "error": detail}


def _scene_already_in_library(stash_client, provider, stash_id):
    """True when Stash already holds a scene with this provider id (so a worse file adds nothing). A lookup that fails counts as
    False: keeping an unwanted file is reversible, deleting a wanted one is not."""
    if stash_client is None:
        return False
    try:
        return stash_client.find_scene_by_stashdb_id(stash_id, _provider_endpoint(provider, stash_client, None)) is not None
    except Exception:
        logger.exception("library lookup for scene %s failed -- treating it as not in the library", stash_id)
        return False


def _reject_unwanted_resolution(db, provider, stash_id, source_file, local_output_path,
                                local_media_mount, recycle_bin_path, keep_source=False, stash_client=None):
    """Post-download resolution check (2026-09-26, user decision "c"): a
    release whose NAME carries no resolution may be grabbed (see
    indexer_search._select_best()'s allow_unknown_resolution), so its real
    resolution is only known now. Outside the quality profile -> the
    release goes on this scene's blocklist, the file to the recycle bin
    (reversible, never a hard delete), and the scene back on the wishlist
    for the next search. Returns the result dict then, else None.

    Only for such unlabeled grabs, not normal VR scenes or upgrades: a
    labelled "1080p" release is trusted as before (cropped 1920x1072/
    1920x800 encodes would otherwise read as 720p). The frame's width
    counts too (x 9/16) for the same reason."""
    rows = release_repo.list_rows_for_scene(db, provider, stash_id)
    if not rows:
        return None
    row = rows[0]
    title = row.get("grabbed_title")
    if not title or row.get("is_vr") or row.get("upgrade_of"):
        return None
    import indexer_search
    if indexer_search._RESOLUTION_RE.search(title):
        return None
    from routers.settings import resolve_quality_profiles
    profile, _ = resolve_quality_profiles(db)
    allowed = list((profile or {}).get("resolutions") or [])
    allowed += [r for r in indexer_search.fallback_resolutions(db, row.get("scene_date")) if r not in allowed]  # the last-resort kinds are wanted too
    width, height = quality_detect.probe_size(source_file)
    if not allowed or not height or quality_detect.vr_label(width, height):
        return None
    effective = max(height, int((width or 0) * 9 / 16))
    bucket = next((h for h, _label in quality_detect.RESOLUTION_BUCKETS if effective >= h), 0)
    if bucket in allowed:
        return None
    if not _scene_already_in_library(stash_client, provider, stash_id):
        # The library has nothing for this scene yet: a poor file beats none (user, 2026-11-14). It is imported as usual and the
        # library check lists it as 'below cutoff' for the upgrade search; only a duplicate of an existing file is thrown away.
        history.scene("info", "import", f"Downloaded {title!r} is {width}x{height} ({bucket or 'below 480'}p class), below the quality "
                      f"profile -- kept because the scene has no file yet, the upgrade search looks for a better one", provider, stash_id)
        return None
    detail = (f"Downloaded {title!r}: the file is {width}x{height} ({bucket or 'below 480'}p class), "
              f"not in the quality profile ({', '.join(f'{r}p' for r in allowed)}) -- blocklisted, "
              + ("torrent left in the client, searching again" if keep_source else "file moved to the recycle bin, searching again"))
    logger.warning("scene %s: %s", stash_id, detail)
    release_repo.add_review_rejected_title(db, provider, stash_id, title, exact=True)  # the resolution belongs to THIS encode; others may be fine
    try:
        if not keep_source:  # a seeding torrent's files are not ours to move; the torrent stays in the client
            _recycle_existing_target(source_file, local_media_mount, recycle_bin_path)
            _delete_extra_files(local_output_path)
            _cleanup_source_dir(local_output_path)
    except Exception:
        logger.exception("couldn't move the rejected download %s to the recycle bin", source_file)
    release_repo.set_download_job_for_scene(db, provider, stash_id, None, None)
    release_repo.set_import_error_for_scene(db, provider, stash_id, "quality_rejected", detail)
    history.scene("warning", "import", f"Download rejected: {detail}", provider, stash_id)
    return {"stash_id": stash_id, "status": "failed", "error": detail}


def _after_upgrade(provider, stash_id, path, verified):
    if upgrade_import_hook is not None:
        try:
            return upgrade_import_hook(provider, stash_id, path, verified)
        except Exception:
            logger.exception("upgrade hook failed for scene %s", stash_id)
    return None


def _after_import(scene_id, path=None):
    if after_import_hook is not None:
        threading.Thread(target=after_import_hook, args=(scene_id, path), daemon=True).start()


def _finalize_verification(db, stash_client, provider_client, provider, stash_id, path):
    """Verifies one moved file and applies the outcome -- shared by
    verify_created_scene() and retry_pending_verifications(). Returns the
    result dict for a terminal answer, or None when it's still unknown
    (pending_import_path stays set, retried later). Caller holds
    _finalize_lock and has re-checked the release is still pending."""
    endpoint = _provider_endpoint(provider, stash_client, provider_client)
    rows = release_repo.list_rows_for_scene(db, provider, stash_id)
    reencoded = bool(rows and rows[0].get("import_error_code") == "reencoded")
    # A re-encode of a 2160p download (transcode.py) has new file hashes, but its perceptual hash stays near the original's: compared with
    # a tolerance (verification.phash_tolerance). No fingerprints at the provider -> imported without the comparison, the note stays.
    verified, found_title = verify_downloaded_file(stash_client, provider_client, stash_id, path,
                                                   phash_tolerance=PHASH_TOLERANCE if reencoded else 0)
    if reencoded and verified in (True, "unverified"):
        scene_id = _tag_imported_scene(stash_client, stash_id, path, endpoint, provider=provider)
        if scene_id is not None:
            _trigger_generate(stash_client, scene_id)
            _after_import(scene_id, path)
        release_repo.set_pending_import_path_for_scene(db, provider, stash_id, None)
        release_repo.set_status_for_scene(db, provider, stash_id, "imported")
        how = "phash matches the provider's" if verified is True else "the provider has no fingerprints for this scene"
        history.scene("info", "import", f"Imported (re-encoded to 1080p; {how})", provider, stash_id, details={"path": path})
        return {"stash_id": stash_id, "status": "imported", "path": path, "reencoded": True}
    if verified is True:  # the release name and the hashes of a verified file belong together (collected only, see known_release.py)
        known_release.record(db, stash_client, provider, stash_id, path, rows[0].get("grabbed_title") if rows else None, "import",
                              _grab_info_of(db, provider, stash_id))
    if verified is True and upgrade_is_pending is not None and upgrade_is_pending(provider, stash_id):
        # Upgrade download (2026-09-26): merged into the existing library
        # scene by the hook instead of tagging a new one -- see
        # upgrades.on_upgrade_imported().
        release_repo.set_pending_import_path_for_scene(db, provider, stash_id, None)
        release_repo.set_status_for_scene(db, provider, stash_id, "imported")
        release_repo.set_import_error_for_scene(db, provider, stash_id, None, None)
        scene_id = _after_upgrade(provider, stash_id, path, True)
        if scene_id is not None:
            _trigger_generate(stash_client, scene_id)
        history.scene("info", "import", "Upgrade imported and verified", provider, stash_id, details={"path": path})
        return {"stash_id": stash_id, "status": "imported", "path": path, "upgrade": True}
    if verified is True:
        scene_id = _tag_imported_scene(stash_client, stash_id, path, endpoint, provider=provider)
        if scene_id is not None:
            _trigger_generate(stash_client, scene_id)
            _after_import(scene_id, path)
        release_repo.set_pending_import_path_for_scene(db, provider, stash_id, None)
        release_repo.set_status_for_scene(db, provider, stash_id, "imported")
        release_repo.set_import_error_for_scene(db, provider, stash_id, None, None)
        history.scene("info", "import", "Imported and verified", provider, stash_id, details={"path": path})
        return {"stash_id": stash_id, "status": "imported", "path": path}
    if verified == "unverified" and upgrade_is_pending is not None and upgrade_is_pending(provider, stash_id):
        # Unverified upgrade: keep the old file, don't tag the new scene
        # (the old scene still holds the provider id) -- 'review' for a
        # manual look, see upgrades.on_upgrade_imported().
        release_repo.set_pending_import_path_for_scene(db, provider, stash_id, None)
        release_repo.set_status_for_scene(db, provider, stash_id, "imported")
        _after_upgrade(provider, stash_id, path, False)
        history.scene("warning", "import", "Upgrade imported UNVERIFIED -- old file kept for review", provider,
                      stash_id, details={"path": path})
        return {"stash_id": stash_id, "status": "imported", "path": path, "upgrade": True, "unverified": True}
    if verified == "unverified":
        # Provider has no fingerprints for this scene yet (2026-09-25,
        # user decision): import now, visibly marked, and keep
        # pending_import_path so recheck_unverified_imports() can
        # verify it once fingerprints show up. Tagged normally -- the
        # pre-download title/date/performer checks already chose it.
        scene_id = _tag_imported_scene(stash_client, stash_id, path, endpoint, provider=provider)
        if scene_id is not None:
            _trigger_generate(stash_client, scene_id)
            _after_import(scene_id, path)
        release_repo.set_status_for_scene(db, provider, stash_id, "imported")
        release_repo.set_import_error_for_scene(
            db, provider, stash_id, "unverified",
            f"Imported unverified -- {_provider_label(provider)} has no fingerprints for this scene yet; "
            "re-checked automatically")
        history.scene("warning", "import",
                      f"Imported unverified -- {_provider_label(provider)} has no fingerprints yet, re-checked automatically",
                      provider, stash_id, details={"path": path})
        return {"stash_id": stash_id, "status": "imported", "path": path, "unverified": True}
    if verified is False:
        # pending_import_path deliberately LEFT SET (2026-09-23) -- the
        # "Fix wrong download" retry action needs the exact wrong-file
        # path to clean it up. Safe to leave set:
        # list_pending_sidecar_verifications() only ever looks at
        # 'sent_to_whisparr' rows, and this release is now 'import_failed'.
        release_repo.set_status_for_scene(db, provider, stash_id, "import_failed")
        # Readable reason (2026-09-26: "Stash has it as ''" said nothing --
        # the freshly scanned scene has no title yet).
        rows = release_repo.list_rows_for_scene(db, provider, stash_id)
        grabbed = rows[0].get("grabbed_title") if rows else None
        # Names the download (2026-09-26: a second wrong download read
        # exactly like the first, so it looked like the old message).
        what = f"The downloaded release {grabbed!r}" if grabbed else "The downloaded file"
        detail = (f"{what} matches none of this scene's fingerprints on "
                  f"{_provider_label(provider)} -- a different video was downloaded")
        if found_title:
            detail += f" (Stash identifies it as {found_title!r})"
        release_repo.set_import_error_for_scene(db, provider, stash_id, "fingerprint_mismatch", detail)
        heal_pending_path(db, stash_client, {"provider": provider, "scene_stashdb_id": stash_id, "pending_import_path": path})  # records the file id
        try:
            found = identify_wrong_file(db, stash_client, provider_client, provider, stash_id, path)
            if found:
                detail += f" -- it is the scene {scene_ref(found)}" + (f", which is on your {found['list']}" if found.get("list") else "")
                release_repo.set_import_error_for_scene(db, provider, stash_id, "fingerprint_mismatch", detail)
        except Exception:
            logger.exception("identify_wrong_file failed for scene %s", stash_id)
        history.scene("error", "import", f"Import failed: {detail}", provider, stash_id, details={"path": path})
        logger.warning("scene %s at %s doesn't match %s's own fingerprints (Stash has it as %r)",
                       stash_id, path, _provider_label(provider), found_title)
        return {"stash_id": stash_id, "status": "import_failed", "path": path, "found_as": found_title}
    return None


def _list_of_scene(db, provider, scene_id):
    """'wishlist' (a plain wanted row without a download), 'upgrade' (a row that replaces a library file, or an open upgrade candidate) or None."""
    rows = release_repo.list_rows_for_scene(db, provider, scene_id)
    if any(r.get("status") == "sent_to_whisparr" and not r.get("download_job_id") and not r.get("upgrade_of") for r in rows):
        return "wishlist"
    if any(r.get("upgrade_of") and r.get("status") != "imported" for r in rows):
        return "upgrade"
    try:
        import upgrades
        if any(c.get("provider") == provider and str(c.get("provider_scene_id")) == str(scene_id)
               for c in upgrades.list_candidates(db, ("wanted", "review"))):
            return "upgrade"
    except Exception:
        logger.exception("upgrade list lookup failed")
    return None


def _grab_info_of(db, provider, stash_id):
    return release_repo.get_grabbed_info_for_scene(db, provider, stash_id)


def _grabbed_title_of(db, provider, stash_id):
    rows = release_repo.list_rows_for_scene(db, provider, stash_id)
    return rows[0].get("grabbed_title") if rows else None


def scene_ref(found):
    """'Girlfriend Practice' (Family Therapy XXX, 2020-11-14): the title alone does not say which scene it is -- studios reuse titles (v0.265.5)."""
    extra = ", ".join(x for x in (found.get("studio"), found.get("date")) if x)
    return f"{found.get('title')!r}" + (f" ({extra})" if extra else "")


def stored_found(row):
    """The other scene a failed import's file was identified as ({"id", "title", "list", "source"}) -- None when nothing was found or not looked up."""
    try:
        found = json.loads((row or {}).get("mismatch_found") or "null")
    except ValueError:
        return None
    return found if isinstance(found, dict) and found.get("id") else None


GONE_FROM_STASH = ("Stash no longer lists the downloaded file where it was put, and it is not found by its Stash file id either "
                   "(removed in Stash, or moved before it was ever recorded): use \"Check again\" -- or discard the download")


def heal_pending_path(db, stash_client, row, what="the failed import"):
    """`row` with `pending_import_path` as the file is in Stash NOW (v0.285.0). The path is recorded at the import; a rename plugin (renamerOnUpdate)
    moves the file the moment the scene is saved -- also when the user edits the scene in Stash to check the download -- and every action on the
    failed import then looked for a file that was no longer there. The Stash file id does not change: it is recorded the first time the file is
    found and followed from then on. The row in the database is updated too. A row Stash cannot find at all is returned as it is."""
    path = row.get("pending_import_path")
    if not path:
        return row
    file_id = row.get("pending_import_file_id")
    try:
        scene = stash_client.find_scene_by_path(path)
        file = next((f for f in (scene or {}).get("files", []) if f["path"] == path), None)
        if file is None and file_id:
            hit = stash_client.scene_of_file_id(file_id)
            if hit and hit.get("file"):
                file = hit["file"]
        if file is not None and file.get("id") and (file["path"] != path or str(file["id"]) != str(file_id)):
            if file["path"] != path:
                history.scene("info", "import", f"The file of {what} was moved by another plugin; followed it by its Stash file id",
                              row["provider"], row["scene_stashdb_id"], details={"was": path, "now": file["path"]})
            release_repo.set_pending_import_file(db, row["provider"], row["scene_stashdb_id"], file["path"], file["id"])
            row = {**row, "pending_import_path": file["path"], "pending_import_file_id": str(file["id"])}
    except Exception:
        logger.exception("could not look up the file of the failed import (%s)", path)
    return row


def failed_import_row(db, stash_client, provider, stash_id, upgrade=None):
    """The 'fingerprint_mismatch' row of a scene with its file followed (heal_pending_path), or None. `upgrade`: True = only a failed UPGRADE download."""
    row = next((r for r in release_repo.list_rows_for_scene(db, provider, stash_id)
                if r.get("import_error_code") == "fingerprint_mismatch" and r.get("pending_import_path")
                and (upgrade is None or bool(r.get("upgrade_of")) == upgrade)), None)
    return heal_pending_path(db, stash_client, row) if row else None


def _known_release_match(db, provider, stash_id, fps):
    """A scene whose known release (our own collected table) has the same hashes as the file, other than `stash_id`: {"id", "title"} or None."""
    clauses, args = [], []
    for column in ("oshash", "phash", "md5"):
        if fps.get(column):
            clauses.append(f"{column} = ?")
            args.append(fps[column])
    if not clauses:
        return None
    with db.connect() as conn:
        row = conn.execute(f"SELECT scene_id FROM known_release WHERE provider = ? AND scene_id != ? AND source != 'wrong' AND ({' OR '.join(clauses)}) "
                           "ORDER BY id LIMIT 1", [provider, str(stash_id), *args]).fetchone()
        if row is None:
            return None
        rel = conn.execute("SELECT title, studio_name, scene_date FROM release WHERE provider = ? AND scene_stashdb_id = ? LIMIT 1", (provider, row["scene_id"])).fetchone()
    return {"id": row["scene_id"], "title": (rel["title"] if rel else "") or "", "studio": (rel["studio_name"] if rel else None) or None,
            "date": (rel["scene_date"] if rel else None) or None}


def _name_verdict(db, provider, stash_id, grabbed_title):
    """(fits_this_scene, other) for the release NAME: does it fit this scene, and which wanted scene (wishlist / upgrade list) does it fit besides.
    A weaker clue than the hashes: it only ever shows a hint, never moves a file."""
    import indexer_search
    rows = release_repo.list_rows_for_scene(db, provider, stash_id)
    if not rows or not grabbed_title:
        return None, None
    split = lambda r: [n for n in (r.get("cast_names") or "").split("|") if n]  # noqa: E731
    me = rows[0]
    fits = bool(indexer_search._candidate_plausible(me.get("title"), me.get("scene_date"), split(me), grabbed_title))
    other = None
    with db.connect() as conn:
        wanted = [dict(r) for r in conn.execute(
            """SELECT provider, scene_stashdb_id, title, studio_name, scene_date, cast_names FROM release WHERE provider = ? AND scene_stashdb_id != ?
               AND status = 'sent_to_whisparr' AND download_job_id IS NULL AND upgrade_of IS NULL""", (provider, str(stash_id)))]
    seen = set()
    for r in wanted:
        if r["scene_stashdb_id"] in seen:
            continue
        seen.add(r["scene_stashdb_id"])
        if indexer_search._candidate_plausible(r["title"], r["scene_date"], split(r), grabbed_title):
            other = {"id": r["scene_stashdb_id"], "title": r["title"], "studio": r["studio_name"] or None, "list": "wishlist"}
            break
    return fits, other


def duplicate_of(stash_client, path, fp_values=None):
    """The file at `path` is a copy of a file the library already has (same oshash): {"scene", "title", "path"} of that other file, else None
    (v0.265.9; case: the downloaded "Ready" release was byte-identical to the file "Ready" already had, "Use for that scene" then made it a second file)."""
    try:
        if fp_values is None:
            scene = stash_client.find_scene_by_path(path)
            file = next((f for f in (scene or {}).get("files", []) if f["path"] == path), None)
            fp_values = {fp["type"].lower(): fp["value"] for fp in (file or {}).get("fingerprints", []) if fp.get("value")}
        same = stash_client.other_files_with_oshash(fp_values.get("oshash"), path)
    except Exception:
        logger.exception("duplicate check failed")
        return None
    return same[0] if same else None


def _owned_scenes(stash_client, provider, provider_client, ids, own_scene):
    """{provider scene id: library scene id} for those of `ids` the library has, other than the scene made from the download itself. {} when Stash cannot say."""
    ids = [str(i) for i in ids if i]
    if not ids:
        return {}
    try:
        held = stash_client.stash_ids_in_library(_provider_endpoint(provider, stash_client, provider_client) or stash_client.stashdb_endpoint, ids)
    except Exception:
        logger.exception("looking up whether the library has the scene of a wrong file failed")
        return {}
    return {k: str(v) for k, v in held.items() if v and str(v) != str((own_scene or {}).get("id"))}


def _library_version(stash_client, scene, path, found, owned):
    """The library scene that holds the same video as the wrong download `path`, so it can be compared (v0.329.0): (scene id, how), how = "id" (the scene
    the file's hashes belong to is in the library), "copy" (the very same file) or "phash" (a video that looks the same, whatever ids it has). (None, None)
    when there is none."""
    if found and owned.get(str(found.get("id"))):
        return owned[str(found["id"])], "id"
    if found and (found.get("duplicate_of") or {}).get("scene"):
        return str(found["duplicate_of"]["scene"]), "copy"
    file = next((f for f in scene.get("files") or [] if f.get("path") == path), None) or {}
    phash = next((fp.get("value") for fp in file.get("fingerprints") or [] if (fp.get("type") or "").lower() == "phash"), None)
    if not phash:
        return None, None
    try:
        alike = stash_client.scenes_with_similar_phash(phash, scene["id"])
    except Exception:
        logger.exception("looking for a library video that looks like the wrong download failed")
        return None, None
    if not alike:
        return None, None
    length = file.get("duration")
    return min(alike, key=lambda s: abs((s["duration"] or 0) - length) if length else 0)["id"], "phash"


def identify_wrong_file(db, stash_client, provider_client, provider, stash_id, path):
    """Which scene is the wrong file at `path` really (v0.260.0, widened v0.260.16)? Looked up in three places, the first answer wins: the provider
    (scenes its hashes are registered at, other than `stash_id`; a scene we are looking for is preferred), our own known releases (same hashes), then
    the release name (a clue only, `source` "name"). Returns {"id", "title", "studio", "list", "source"} or None. EVERY check is stored on the release
    (mismatch_found) so the Import-failed row can show it -- also an empty one: {"id": None, "checked": ..., "name_fits": bool}."""
    scene = stash_client.find_scene_by_path(path)
    file = next((f for f in (scene or {}).get("files", []) if f["path"] == path), None)
    fp_values = {fp["type"].lower(): fp["value"] for fp in (file or {}).get("fingerprints", []) if fp.get("value")}
    fps = [{"hash": v, "algorithm": k.upper()} for k, v in fp_values.items() if k in ("oshash", "phash", "md5")]
    best = None
    if provider_client is not None and hasattr(provider_client, "find_scenes_by_fingerprints") and fps:
        matches = [m for m in (provider_client.find_scenes_by_fingerprints([fps]) or [[]])[0] if str(m.get("id")) != str(stash_id)]
        owned = _owned_scenes(stash_client, provider, provider_client, [m.get("id") for m in matches], scene)
        for m in matches:
            item = {"id": m.get("id"), "title": m.get("title") or "", "studio": ((m.get("studio") or {}).get("name") or "") or None,
                    "date": m.get("date") or m.get("release_date") or None,
                    "list": _list_of_scene(db, provider, m.get("id")), "source": "provider"}
            if str(m.get("id")) in owned:
                item["in_library"] = owned[str(m.get("id"))]
            # hashes registered at several scenes: one we look for first, then one the library has (v0.329.0), else the provider's first
            rank = lambda x: 2 if x["list"] else 1 if x.get("in_library") else 0
            if best is None or rank(item) > rank(best):
                best = item
    if best is None and fp_values:
        own = _known_release_match(db, provider, stash_id, fp_values)
        if own:
            best = {**own, "list": _list_of_scene(db, provider, own["id"]), "source": "known"}
            held = _owned_scenes(stash_client, provider, provider_client, [own["id"]], scene).get(str(own["id"]))
            if held:
                best["in_library"] = held
    grabbed = _grabbed_title_of(db, provider, stash_id)
    fits, by_name = _name_verdict(db, provider, stash_id, grabbed)
    if best is None and by_name is not None and not fits:
        best = {**by_name, "source": "name"}
    if best is None:
        release_repo.set_mismatch_found_for_scene(db, provider, stash_id, {"id": None, "checked": time.strftime("%Y-%m-%d %H:%M"), "name_fits": fits})
        history.scene("info", "import", "Checked the wrong file: no other scene is known for it" +
                      ("; the release name fits this scene" if fits else "; the release name does not fit this scene either" if fits is not None else ""),
                      provider, stash_id)
        return None
    twin = duplicate_of(stash_client, path, fp_values)
    if twin:
        best = {**best, "duplicate_of": twin}  # the library has this very file already: nothing to "use"
    release_repo.set_mismatch_found_for_scene(db, provider, stash_id, best)
    if best["source"] != "name":  # hashes proved it: collected as that scene's release
        known_release.record(db, stash_client, provider, best["id"], path, grabbed, "mismatch", _grab_info_of(db, provider, stash_id))
    how = {"provider": "", "known": " (same hashes as a release we already know)", "name": " (judging by the release name only)"}[best["source"]]
    history.scene("info", "import", f"The wrong file is the scene {scene_ref(best)}" + (f" ({best['list']})" if best["list"] else "") + how,
                  provider, stash_id, details={"found": best})
    return best


# callable(stash scene id) -> {"done": [...], "failed": [...]} : renames / moves one tagged scene to the naming scheme (set by main.py, Organizer)
organize_scene_hook = None


def _scene_of_file(stash_client, path):
    """The Stash scene of the file at `path`; when Stash has none yet it is scanned in and looked for again (v0.273.0)."""
    scene = stash_client.find_scene_by_path(path)
    if scene is None:
        try:
            stash_client.wait_for_job(stash_client.scan_paths([path]))
        except Exception:
            logger.exception("scanning %s into Stash failed", path)
        scene = stash_client.find_scene_by_path(path)
    return scene


def _remove_download_now(db, row):
    """Takes the download of `row` out of its client right away, with its data (the library has its own copy), when "Remove completed downloads"
    is on (v0.273.0). Used where no other scene's row can carry the download to the normal cleanup (torrent_cleanup.py). A job the client no longer
    has is fine. Returns True when something was removed."""
    from routers.settings import get_setting_value  # (here, not at the top: routers.settings imports half the app)
    client_id, job_id = row.get("download_client_id"), row.get("download_job_id")
    if not client_id or not job_id or str(get_setting_value(db, "remove_completed_downloads", "false")).lower() != "true":
        return False
    try:
        client_row = download_client_repo.get_one(db, client_id)
        if client_row is None:
            return False
        if client_row["type"] == "qbittorrent":
            import download_jobs
            download_jobs.torrent_client(client_row).delete(job_id, delete_files=True)
        elif client_row["type"] == "sabnzbd":
            SabnzbdClient(client_row["url"], client_row["api_key"]).delete_history(job_id, del_files=True)
        else:
            return False
    except Exception:
        logger.warning("removing the download %s from its client failed", job_id, exc_info=True)
        return False
    history.event("info", "download", f"Wrong download removed from {client_row['name']}: {row.get('grabbed_title') or job_id}")
    return True


def _download_of_other_rows(db, row):
    """True when a row of ANOTHER scene (a release pack grabbed for several scenes) carries the same download job as `row`."""
    job = (row.get("download_job_id") or "").lower()
    if not job:
        return False
    with db.connect() as conn:
        if conn.execute("SELECT 1 FROM release WHERE lower(download_job_id) = ? AND NOT (provider = ? AND scene_stashdb_id = ?) LIMIT 1",
                        (job, row.get("provider"), row.get("scene_stashdb_id"))).fetchone():
            return True
        return bool(conn.execute("SELECT 1 FROM film_want WHERE lower(download_job_id) = ? LIMIT 1", (job,)).fetchone())


# callable(provider, provider id, old Stash scene, new Stash scene, new file id) -> {"scene", "recycled", "missing"}: puts the new file in the place of the
# library scene's own file (set by main.py, upgrades.replace_scene_file)
replace_file_hook = None


def place_file_for_other_scene(db, stash_client, stashdb_client, provider, stash_id, get_provider_client=None, allow_name=False, existing=None):
    """"Use for the other scene" on an Import-failed row (v0.260.0): the file is not this scene but one on our wishlist (or one that is neither wanted nor in the library). The Stash scene made from the
    file is tagged with the OTHER scene's metadata, that wishlist scene counts as imported, the file is renamed and moved to the naming scheme
    (Organizer, fingerprint-verified), and this scene goes back on the wishlist with the wrong download blocklisted -- the file itself is kept.
    Not for upgrade-list scenes. `allow_name`: also a scene only the release NAME points to (v0.273.0, "Other video, keep
    file": the user's own click decides). `existing`: what to do when the library HAS that scene already (v0.325.4; without an answer nothing
    happens, the user is asked): "keep_both" adds the file to that scene as a further file, "replace" puts it in the place of the scene's own file
    (which goes to the recycle bin). Returns {"ok", "scene", "title", "organized"} or {"error"}."""
    with _finalize_lock:
        row = failed_import_row(db, stash_client, provider, stash_id)
        if row is None:
            return {"error": "no failed import with a recorded file for this release"}
        found = stored_found(row)
        if not found:
            return {"error": "it is not known which scene the file is (look it up first)"}
        if found.get("source") == "name" and not allow_name:
            return {"error": "the release name only suggests that scene, the file's hashes do not confirm it -- not placed automatically"}
        other = found["id"]
        path = row["pending_import_path"]
        twin = duplicate_of(stash_client, path)
        if twin:
            return {"error": f"the library already has this exact file ({twin['path']}, scene {twin['title']!r}): the download is a duplicate -- use \"Fix wrong download\" / remove it instead"}
        scene = _scene_of_file(stash_client, path)
        if scene is None:
            return {"error": GONE_FROM_STASH}
        provider_client = _provider_client(provider, stashdb_client, get_provider_client)
        endpoint = _provider_endpoint(provider, stash_client, provider_client)
        other_list = _list_of_scene(db, provider, other)
        library_scene = None  # the library scene that already is `other` (a different one than the file's own)
        # v0.260.18: a scene that is on no list and not in the library either (e.g. deleted by mistake) can take the file as well
        if other_list == "upgrade":
            return {"error": f"{found['title']!r} is on your upgrade list, not on the wishlist: the file is not placed automatically "
                             "(it would replace the file you have; decide it from the upgrade list)"}
        # also for a wishlist scene (v0.329.0): the library can have it all the same, and a second scene of it is no good
        in_library = stash_client.stash_ids_in_library(endpoint or stash_client.stashdb_endpoint, [other])
        if str(in_library.get(other) or scene["id"]) != str(scene["id"]):
            library_scene = str(in_library[other])
        replaced = None
        if library_scene:
            # v0.325.4: the library has that scene already, with a file of its own. The user decides what the new file is: a further file of that
            # scene ("keep_both"), or the better one ("replace": the old file goes to the recycle bin). Not silently either.
            if existing not in ("keep_both", "replace"):
                return {"error": f"{found['title']!r} is in your library already: say what the file is -- a further file of it, a replacement for your file, or discard it"}
            new_file_id = next((f.get("id") for f in scene.get("files") or [] if f.get("path") == path), None)
            try:
                if existing == "replace":
                    if replace_file_hook is None or not new_file_id:
                        return {"error": "replacing the file is not available here (the new file is not known to Stash by its path)"}
                    replaced = replace_file_hook(provider, other, library_scene, scene["id"], new_file_id)
                else:
                    stash_client.merge_scene_into(scene["id"], library_scene)
            except Exception as e:
                logger.exception("place_file_for_other_scene: putting scene %s's file into library scene %s failed", scene["id"], library_scene)
                return {"error": f"couldn't put the file into the library scene {found['title']!r}: {type(e).__name__}: {e}"}
            target = library_scene
        else:
            try:
                library_check.apply_fix(stash_client, scene["id"], other, create_missing_performers=True, create_missing_studios=True,
                                        endpoint=endpoint, keep_other_endpoints=True)
            except Exception as e:
                logger.exception("place_file_for_other_scene: tagging scene %s failed", scene["id"])
                return {"error": f"couldn't apply the metadata to the scene: {type(e).__name__}: {e}"}
            own_ids.record(db, scene["id"], other, "used for the other scene")
            target = scene["id"]
        # the other wishlist scene is done
        release_repo.set_pending_import_path_for_scene(db, provider, other, None)
        release_repo.set_status_for_scene(db, provider, other, "imported")
        if not release_repo.list_rows_for_scene(db, provider, other):
            _remove_download_now(db, row)  # no row of that scene to hand the download to
        elif row.get("download_client_id") and row.get("download_job_id"):
            # v0.272.2: the download now belongs to the scene the file was imported for, so "Remove completed downloads" takes it out of the client
            # (torrent with its data, once its seeding goal is met) like after any other import
            release_repo.set_download_job_for_scene(db, provider, other, row["download_client_id"], row["download_job_id"])
        release_repo.set_import_error_for_scene(db, provider, other, None, None)
        history.scene("info", "import", ((f"Replaced the scene's file (old one in the recycle bin), from a wrong download of {row.get('title')!r} (the file is this scene)" if replaced
                                          else f"Added to the library scene as a further file, from a wrong download of {row.get('title')!r} (the file is this scene)") if library_scene
                                         else f"Imported from a wrong download of {row.get('title')!r} (the file is this scene, fingerprints match)"),
                      provider, other, details={"path": path})
        # this scene: the wrong download is blocklisted, back on the wishlist -- no file is touched
        blocklist_download(db, row)
        release_repo.set_status_for_scene(db, provider, stash_id, "sent_to_whisparr")
        release_repo.set_download_job_for_scene(db, provider, stash_id, None, None)
        release_repo.set_import_error_for_scene(db, provider, stash_id, None, None)
        release_repo.set_pending_import_path_for_scene(db, provider, stash_id, None)
        release_repo.set_mismatch_found_for_scene(db, provider, stash_id, None)
        release_repo.forget_search_outcome(db, provider, stash_id)
        import upgrades
        back = "the upgrade is wanted again" if upgrades.return_to_upgrade_list(db, provider, stash_id) else "back on the wishlist"
        history.scene("info", "wishlist", f"The downloaded file belongs to {found['title']!r}: blocklisted, {back}",
                      provider, stash_id)
        _trigger_generate(stash_client, target)
        _after_import(target, path)
    organized = None
    if organize_scene_hook is not None:
        try:
            organized = organize_scene_hook(target)
        except Exception as e:
            logger.exception("place_file_for_other_scene: renaming / moving failed")
            organized = {"failed": [{"reason": f"{type(e).__name__}: {e}"}], "done": []}
    return {"ok": True, "scene": target, "title": found["title"], "organized": organized, "added_to_library_scene": bool(library_scene),
            "replaced": bool(replaced), "recycled": (replaced or {}).get("recycled") or []}


# callable(stash scene id, path, studio fallback) -> {"new_path"} or {"error"}: names a scene from its own Stash data (set by main.py, Organizer)
move_by_own_data_hook = None


def _title_is_automatic(title, basename):
    """True when `title` is empty or just what Stash made of the file name: the whole name without its extension, minus a short tail (Stash drops the
    resolution, "1080p", and a " (2)"). A real title that only STARTS the name ("Play With Me" of "Play With Me - 2013-08-05 WEBDL-1080p") is not."""
    t = " ".join((title or "").lower().split())
    b = " ".join(os.path.splitext(basename or "")[0].lower().split())
    return not t or (b.startswith(t) and len(b) - len(t) <= 8)


def _name_kept_file_after_release(stash_client, scene_id, release_name):
    """A kept file nobody could identify took the name of the scene it was downloaded for (v0.338.0): the Stash scene gets the release's own name instead
    (dots and underscores as spaces), unless its title was changed by hand. Returns the new title or None. Best effort."""
    title = file_naming.normalise_release_title(release_name)
    if not title:
        return None
    try:
        scene = stash_client._graphql("query($id: ID!) { findScene(id: $id) { title files { basename } } }", {"id": str(scene_id)}).get("findScene") or {}
        basename = (scene.get("files") or [{}])[0].get("basename") or ""
        if not _title_is_automatic(scene.get("title"), basename):
            return None
        stash_client.update_scene({"id": str(scene_id), "title": title})
        return title
    except Exception:
        logger.exception("keep_as_other_video: naming scene %s after the release failed", scene_id)
        return None


def keep_as_other_video(db, stash_client, stashdb_client, provider, stash_id, get_provider_client=None):
    """"Other video, keep file" on an Import-failed row (v0.272.0, v0.273.0): the download is not the scene that was wanted. The file is kept as the
    scene it really is: the one its hashes (or, failing that, the release name) point to, looked up here when the row has no answer yet -- the Stash scene
    gets that scene's details and performers (place_file_for_other_scene), the file is renamed and moved, the download is taken out of the client and
    blocklisted for this scene, and this scene is searched again. A video nobody knows (or a found scene that cannot take the file): the file stays
    named after what the user entered in Stash. Nothing is deleted from the library. Returns {"ok", ...} or {"error"} (then nothing was changed)."""
    with _finalize_lock:
        row = failed_import_row(db, stash_client, provider, stash_id)
    if row is None:
        return {"error": "no failed import with a recorded file for this release"}
    path = row["pending_import_path"]
    found = stored_found(row)
    if found is None:
        try:
            provider_client = _provider_client(provider, stashdb_client, get_provider_client)
            found = identify_wrong_file(db, stash_client, provider_client, provider, stash_id, path)
        except Exception:
            logger.exception("keep_as_other_video: looking up the scene of the file failed")
    refused = None
    if found and not found.get("duplicate_of"):
        placed = place_file_for_other_scene(db, stash_client, stashdb_client, provider, stash_id, get_provider_client, allow_name=True)
        if placed.get("ok"):
            return {**placed, "placed": True}
        refused = placed["error"]
    with _finalize_lock:
        row = failed_import_row(db, stash_client, provider, stash_id)
        if row is None:
            return {"error": refused or "no failed import with a recorded file for this release"}
        path = row["pending_import_path"]  # as the file is now (failed_import_row follows it by its Stash file id)
        scene = _scene_of_file(stash_client, path)
        if scene is None:
            return {"error": GONE_FROM_STASH}
        if any(s.get("stash_id") == stash_id for s in scene.get("stash_ids") or []):
            return {"error": "the Stash scene carries this release's own id -- use \"File is correct\", or remove the id in Stash first"}
        twin = duplicate_of(stash_client, path)
        if twin:
            return {"error": f"the library already has this exact file ({twin['path']}): use \"Fix wrong download\" instead"}
        moved = move_by_own_data_hook(scene["id"], path, row.get("studio_name"))
        if moved.get("error"):
            # one thing per sentence: that the file is a known scene which could not take it is one fact, why it cannot be named is another
            return {"error": (f"The file looks like {scene_ref(found)}, but it cannot be used for that scene ({refused}). " if found and refused else "")
                    + moved["error"]}
        named = None if found else _name_kept_file_after_release(stash_client, scene["id"], row.get("grabbed_title"))  # nobody knows the file: its own name
        # the scan after the move is not waited for: the hashes are still found under the old path
        if not stored_found(row):
            known_release.record(db, stash_client, provider, stash_id, path, row.get("grabbed_title"), "wrong", _grab_info_of(db, provider, stash_id))
        title = blocklist_download(db, row)
        if title:
            _reject_same_candidate(db, title, (provider, stash_id))
        _remove_download_now(db, row)
        release_repo.set_status_for_scene(db, provider, stash_id, "sent_to_whisparr")
        release_repo.set_download_job_for_scene(db, provider, stash_id, None, None)
        release_repo.set_import_error_for_scene(db, provider, stash_id, None, None)
        release_repo.set_pending_import_path_for_scene(db, provider, stash_id, None)
        release_repo.set_mismatch_found_for_scene(db, provider, stash_id, None)
        release_repo.forget_search_outcome(db, provider, stash_id)
        import upgrades
        status = "upgrade_wanted" if upgrades.return_to_upgrade_list(db, provider, stash_id) else "sent_to_whisparr"
        history.scene("info", "wishlist", "Other video, file kept" + (" (named by another renamer plugin)" if moved.get("left_to_renamer") else "")
                      + ": download blocklisted, " + ("the upgrade is wanted again" if status == "upgrade_wanted" else "back on the wishlist"),
                      provider, stash_id, details={"stash_scene": scene["id"], "old": path, "new": moved["new_path"], **({"title": named} if named else {})})
        _trigger_generate(stash_client, scene["id"])
    return {"ok": True, "scene": scene["id"], "new_path": moved["new_path"], "blocklisted_title": title, "status": status,
            "left_to_renamer": moved.get("left_to_renamer") or [], "identified": bool(found), "title": named}


def _reject_same_candidate(db, title, except_scene):
    """The release just rejected may wait for review at another scene too: blocked there as well (exact name only)."""
    with db.connect() as conn:
        rows = conn.execute("SELECT provider, scene_stashdb_id, review_candidate FROM release WHERE review_candidate IS NOT NULL").fetchall()
    for r in rows:
        key = (r["provider"], r["scene_stashdb_id"])
        if key != except_scene and json.loads(r["review_candidate"]).get("title") == title:
            release_repo.add_review_rejected_title(db, *key, title, exact=True)
            release_repo.set_search_result_for_scene(db, *key, "title_mismatch_only")
            history.scene("warning", "blocklist", f"Possible match removed, it is another video: {title}", *key)


def confirm_mismatched_file(db, stash_client, stashdb_client, provider, stash_id, get_provider_client=None, submit=False,
                            upload_enabled=False):
    """"File is correct" on an Import-failed row (v0.106.6): the verification said the file matches none of the provider's
    fingerprints (import_error_code 'fingerprint_mismatch'), the user looked at it and says it IS the scene (a re-cut, another intro
    length, a version nobody registered). Nothing is deleted or moved: the scene Stash made from the file gets the release's metadata
    exactly like a verified import, the release counts as imported and is marked 'user_confirmed' (badge; never re-checked --
    recheck_unverified_imports() only looks at 'unverified').
    `submit` (v0.106.7): afterwards submit the file's fingerprints to StashDB (public, StashDB releases only, and only when the
    setting fingerprint_upload_enabled is on -- `upload_enabled`; refused up front otherwise, nothing is done). A failing submission
    does not undo the confirmation: the result carries "submit_error". Returns {"ok", "submitted"} or {"error"}."""
    if submit and not upload_enabled:
        return {"error": "fingerprint upload is switched off (Settings > Schedule & Import)"}
    if submit and provider != "stashdb":
        return {"error": "fingerprints can only be submitted to StashDB (this release comes from another provider)"}
    with _finalize_lock:
        row = failed_import_row(db, stash_client, provider, stash_id)
        if row is None:
            return {"error": "no failed import with a recorded file for this release"}
        path = row["pending_import_path"]
        scene = stash_client.find_scene_by_path(path)
        if scene is None:
            return {"error": GONE_FROM_STASH}
        if row.get("upgrade_of"):
            return _confirm_upgrade(db, stash_client, provider, stash_id, row["upgrade_of"], path, scene, submit)
        provider_client = _provider_client(provider, stashdb_client, get_provider_client)
        endpoint = _provider_endpoint(provider, stash_client, provider_client)
        try:
            library_check.apply_fix(stash_client, scene["id"], stash_id, create_missing_performers=True, create_missing_studios=True,
                                    endpoint=endpoint, keep_other_endpoints=True)
        except Exception as e:
            logger.exception("confirm_mismatched_file: tagging scene %s failed", scene["id"])
            return {"error": f"couldn't apply the metadata to the scene: {type(e).__name__}: {e}"}
        own_ids.record(db, scene["id"], stash_id, "file is correct")
        _trigger_generate(stash_client, scene["id"])
        _after_import(scene["id"], path)
        release_repo.set_pending_import_path_for_scene(db, provider, stash_id, None)
        release_repo.set_status_for_scene(db, provider, stash_id, "imported")
        release_repo.set_import_error_for_scene(
            db, provider, stash_id, "user_confirmed",
            f"Confirmed by you although the file matches none of {_provider_label(provider)}'s fingerprints")
        history.scene("warning", "import", "File confirmed by the user although its fingerprints don't match -- imported",
                      provider, stash_id, details={"path": path, "scene": scene["id"]})
        result = {"ok": True, "scene_id": scene["id"], "submitted": False}
        if submit:
            try:
                result["submitted"] = stash_client.submit_fingerprints(scene["id"])
                history.scene("info", "import", "Fingerprints of the confirmed file submitted to StashDB", provider, stash_id,
                              details={"scene": scene["id"]})
            except Exception as e:
                logger.exception("confirm_mismatched_file: fingerprint submission for scene %s failed", scene["id"])
                result["submit_error"] = f"{type(e).__name__}: {e}"
        return result


def _clock(seconds):
    seconds = int(round(seconds or 0))
    return f"{seconds // 60}:{seconds % 60:02d}"


def _failed_verdict(found, check, local, downloaded, found_local=None):
    """ONE short sentence for a failed import (v0.285.0): what the downloaded file is, and its tone ('bad' = a different video, 'warn' = a copy,
    'info' = unknown / probably the same video in an encode nobody registered). `check` is the stored lookup, `found` the scene it found."""
    if found and found.get("duplicate_of"):
        text, tone = f"A copy of a file you already have ({found['duplicate_of'].get('title') or found['duplicate_of'].get('path')}).", "warn"
    elif found and found.get("source") == "name":
        text, tone = f"The release name looks like {scene_ref(found)}; the file's hashes do not confirm it.", "warn"
    elif found:
        where = [*(["already in your library"] if found.get("in_library") else []),
                 *({"wishlist": ["on your wishlist"], "upgrade": ["on your upgrade list"]}.get(found.get("list"), []))]
        text, tone = f"A different video: {scene_ref(found)}{' -- ' + ' and '.join(where) if where else ''}.", "bad"
    elif check and check.get("checked"):
        text = "No other scene is known for this file."
        if check.get("name_fits") is True:
            text += " The release name fits the wanted scene: probably an encode nobody has registered."
        elif check.get("name_fits") is False:
            text += " The release name does not fit the wanted scene either."
        tone = "info"
    else:
        text, tone = "It is not known yet which scene this file is.", "info"
    if found_local and found_local.get("how") == "phash":
        text, tone = f"{text} Your library has a video that looks the same: {found_local.get('title') or 'scene ' + str(found_local['id'])!r}.", "bad" if tone == "bad" else "warn"
    mine, theirs = (local or {}).get("file") or {}, (downloaded or {}).get("file") or {}
    if mine.get("duration") and theirs.get("duration") and mine["duration"] - theirs["duration"] > 30:
        text += f" The download is {_clock(mine['duration'] - theirs['duration'])} min shorter than your file."
    return {"text": text, "tone": tone}


def wrong_file_view(db, stash_client, stashdb_client, provider, stash_id, get_provider_client=None):
    """Everything the compare dialog of an Import-failed row shows (v0.285.0): `downloaded` (the Stash scene made from the download, as a card),
    `local` (the scene already in the library -- the file an upgrade would replace, or the scene that carries this provider id -- or None),
    `found` (the scene the file really is, with its performers) and a one-sentence `verdict`. Returns {...} or {"error"}."""
    row = failed_import_row(db, stash_client, provider, stash_id)
    if row is None:
        return {"error": "no failed import with a recorded file for this release"}
    scene = stash_client.find_scene_by_path(row["pending_import_path"])
    if scene is None:
        return {"error": GONE_FROM_STASH}
    downloaded = stash_client.scene_card(scene["id"])
    if downloaded is not None:
        downloaded["release_name"] = row.get("grabbed_title") or ""
    provider_client = _provider_client(provider, stashdb_client, get_provider_client)
    local = None
    try:
        if row.get("upgrade_of"):
            old = stash_client.find_scene_by_path(row["upgrade_of"])
            local = stash_client.scene_card(old["id"]) if old else None
            why = "the file this download would replace"
        else:
            endpoint = _provider_endpoint(provider, stash_client, provider_client)
            in_library = stash_client.stash_ids_in_library(endpoint or stash_client.stashdb_endpoint, [stash_id]).get(stash_id)
            local = stash_client.scene_card(in_library) if in_library and str(in_library) != str(scene["id"]) else None
            why = "already in your library"
        if local:
            local["why"] = why
    except Exception:
        logger.exception("wrong_file_view: looking up the library scene failed")
        local = None
    found = stored_found(row)
    try:
        check = json.loads(row.get("mismatch_found") or "null")
    except ValueError:
        check = None
    if found and provider_client is not None:
        try:
            detail = provider_client.get_scene_detail(found["id"]) or {}
            found = {**found, "performers": [(p.get("performer") or {}).get("name") for p in detail.get("performers") or [] if (p.get("performer") or {}).get("name")]}
            found.setdefault("studio", (detail.get("studio") or {}).get("name"))
            found.setdefault("date", detail.get("date"))
        except Exception:
            logger.exception("wrong_file_view: provider lookup of the found scene failed")
    found_list = (found or {}).get("list")
    # The library scene that holds the same video as the download: its file is shown next to it. Asked for every found scene, also one that is on a list
    # (a scene on the upgrade list IS in the library), and by PHASH when no id leads there (v0.329.0).
    found_local = None
    if found:
        found = {k: v for k, v in found.items() if k != "in_library"}  # as it is now, not as it was when the file was looked up
    owned = _owned_scenes(stash_client, provider, provider_client, [found["id"]], scene) if found else {}
    held, how = _library_version(stash_client, scene, row["pending_import_path"], found, owned)
    if how == "id":
        found["in_library"] = held
    if held and held != str((local or {}).get("id")):
        try:
            found_local = stash_client.scene_card(held)
            if found_local:
                found_local["how"] = how
        except Exception:
            logger.exception("wrong_file_view: reading the library scene of the found video failed")
    return {
        "downloaded": downloaded, "local": local, "found": found, "found_local": found_local, "checked": bool(check and (check.get("checked") or check.get("id"))),
        "verdict": _failed_verdict(found, check, local, downloaded, found_local),
        "is_upgrade": bool(row.get("upgrade_of")), "release_name": row.get("grabbed_title") or "",
        # which decisions make sense (the dialog hides the others)
        "can_use_for_found": bool(found and found.get("source") != "name" and not found.get("duplicate_of") and found_list in (None, "wishlist")),
        "wanted_elsewhere": bool(found and found_list in ("wishlist", "upgrade")),
    }


def upgrade_compare(db, stash_client, provider, stash_id):
    """The numbers behind "File is correct" on a failed UPGRADE download: the library file that would be replaced and the download, each
    {"width", "height", "duration", "size"} (None when Stash doesn't have the file under that path). Returns {"old", "new"} or {"error"}."""
    row = failed_import_row(db, stash_client, provider, stash_id, upgrade=True)
    if row is None:
        return {"error": "no failed upgrade download recorded for this release"}
    return {"old": stash_client.file_details(row["upgrade_of"]), "new": stash_client.file_details(row["pending_import_path"])}


def _confirm_upgrade(db, stash_client, provider, stash_id, old_path, new_path, new_scene, submit):
    """"File is correct" for an upgrade download (v0.262.2): the same replacement a verified upgrade gets (upgrades.on_upgrade_imported():
    merged into the existing library scene, the new file primary, the old one to the recycle bin). Refused, with nothing changed, when the
    file to replace is not in Stash under its recorded path: then it is not certain what would be replaced. Caller holds _finalize_lock."""
    if upgrade_import_hook is None:
        return {"error": "upgrade replacement is not available"}
    if old_path != new_path and stash_client.find_scene_by_path(old_path) is None:
        return {"error": f"the file this upgrade should replace is not in Stash under its recorded path any more ({old_path}) -- nothing was changed"}

    def restore():  # the hook forgets what it replaces first: keep the row retryable
        with db.connect() as conn:
            conn.execute("UPDATE release SET upgrade_of = ? WHERE provider = ? AND scene_stashdb_id = ?", (old_path, provider, stash_id))

    try:
        target = upgrade_import_hook(provider, stash_id, new_path, True)
    except Exception as e:
        logger.exception("confirm: replacing the file of upgrade %s failed", stash_id)
        restore()
        return {"error": f"couldn't replace the old file: {type(e).__name__}: {e}"}
    if target is None:
        restore()
        return {"error": "couldn't replace the old file (no Stash scene to put the download into)"}
    _trigger_generate(stash_client, target)
    release_repo.set_pending_import_path_for_scene(db, provider, stash_id, None)
    release_repo.set_status_for_scene(db, provider, stash_id, "imported")
    release_repo.set_import_error_for_scene(db, provider, stash_id, "user_confirmed",
                                            f"Confirmed by you although the file matches none of {_provider_label(provider)}'s fingerprints")
    history.scene("warning", "import", "Upgrade confirmed by you although its fingerprints don't match -- old file replaced",
                  provider, stash_id, details={"old": old_path, "new": new_path, "scene": target})
    result = {"ok": True, "scene_id": target, "submitted": False, "upgrade": True}
    if submit:
        try:
            result["submitted"] = stash_client.submit_fingerprints(target)
            history.scene("info", "import", "Fingerprints of the confirmed file submitted to StashDB", provider, stash_id, details={"scene": target})
        except Exception as e:
            logger.exception("confirm: fingerprint submission for scene %s failed", target)
            result["submit_error"] = f"{type(e).__name__}: {e}"
    return result


def recheck_failed_import(db, stash_client, stashdb_client, provider, stash_id, get_provider_client=None):
    """"Re-check fingerprints" on an Import-failed row (v0.235.0, 'fingerprint_mismatch'): asks the provider again for the scene's fingerprints
    -- somebody may have submitted ones since the download was judged -- and compares them with the file's. An exact match imports the file
    like a verified one (the normal verification path, incl. tagging). Anything else changes nothing and says what was found: how many
    fingerprints the provider has now and how close the nearest perceptual hash is (0 = identical; up to PHASH_TOLERANCE bits is how another
    encode of the same video looks -- reported as a hint only, the import needs an exact match), so the user can decide on "File is correct" with facts.
    Returns {"result": "verified" | "still_mismatch" | "no_fingerprints" | "unknown", "message", ...} or {"error"}."""
    with _finalize_lock:
        row = failed_import_row(db, stash_client, provider, stash_id)
        if row is None:
            return {"error": "no failed import with a recorded file for this release"}
        path = row["pending_import_path"]
        client = _provider_client(provider, stashdb_client, get_provider_client)
        verified, found_title = verify_downloaded_file(stash_client, client, stash_id, path)
        if verified is True:
            result = _finalize_verification(db, stash_client, client, provider, stash_id, path)
            history.scene("info", "import", "Verified on a re-check (fingerprints are on the provider now)", provider, stash_id,
                          details={"path": path})
            return {"result": "verified", "message": "The file matches the provider's fingerprints now -- imported.",
                    "status": (result or {}).get("status")}
        remote = {(fp["algorithm"].lower(), fp["hash"]) for fp in (client.get_scene_fingerprints(stash_id) or []) if fp.get("hash")}
        scene = stash_client.find_scene_by_path(path)
        matching = next((f for f in (scene or {}).get("files", []) if f["path"] == path), None)
        local = {(fp["type"].lower(), fp["value"]) for fp in (matching or {}).get("fingerprints", []) if fp.get("value")}
        bits = phash_distance(local, remote) if local and remote else 99
        bits = None if bits == 99 else bits
        info = {"remote_fingerprints": len(remote), "closest_phash_bits": bits}
        if verified is False:
            near = ""
            likely = bits is not None and bits <= PHASH_TOLERANCE
            if bits is not None:
                near = f"; the closest perceptual hash is {bits} bits away (0 = identical)"
            if likely:
                near += (f". {bits} of 64 bits is very likely the same video in another encode, but only an exact match imports it "
                         "automatically -- if you have looked at the file and it is the scene, use \"File is correct\"")
            return {"result": "still_mismatch", **info, "likely_same_video": likely,
                    "message": f"Still no exact match: {_provider_label(provider)} has {len(remote)} fingerprint(s) for this scene{near}."}
        if not remote:
            return {"result": "no_fingerprints", **info,
                    "message": f"{_provider_label(provider)} still has no fingerprints for this scene."}
        return {"result": "unknown", **info, "message": "Not decidable yet (Stash has not finished fingerprinting the file, or the lookup failed)."}


def verify_created_scene(db, stash_client, stashdb_client, scene_id, get_provider_client=None):
    """Stash Scene.Create.Post hook target (2026-09-25): if the newly
    created scene is one of this pipeline's own pending imports,
    verify + tag it right now instead of waiting for the next import
    run. Cheap no-op for the normal case -- the hook fires for EVERY
    scene Stash creates (library scans included): with nothing pending
    it returns before touching Stash at all, otherwise it costs one
    small scene lookup. A still-unknown answer (e.g. phash not computed
    yet) just stays pending for retry_pending_verifications()."""
    pending = release_repo.list_pending_sidecar_verifications(db)
    if not pending:
        return {"matched": False}
    paths = set(stash_client.scene_file_paths(scene_id))
    release = next((r for r in pending if r["pending_import_path"] in paths), None)
    if release is None:
        return {"matched": False}
    stash_id = release["scene_stashdb_id"]
    with _finalize_lock:
        still_pending = any(r["scene_stashdb_id"] == stash_id
                            for r in release_repo.list_pending_sidecar_verifications(db))
        if not still_pending:
            return {"matched": True, "result": "already_done"}
        provider = release["provider"]
        result = _finalize_verification(db, stash_client,
                                        _provider_client(provider, stashdb_client, get_provider_client),
                                        provider, stash_id, release["pending_import_path"])
    logger.info("scene-created hook: scene %s (%s) -> %s", scene_id, stash_id,
                result["status"] if result else "not verifiable yet, left pending")
    return {"matched": True, "result": result["status"] if result else "pending"}


TAG_READBACK_DELAY = 3.0  # seconds to wait before the tagged scene is read back (set to 0 by the tests)


def _metadata_problems(stash_client, scene_id, scraped):
    """What of the scraped metadata the Stash scene does not carry (read back now): [] when it is complete (v0.338.0). The cover cannot be read back."""
    d = stash_client._graphql("query($id: ID!) { findScene(id: $id) { title date studio { id } performers { id } } }", {"id": str(scene_id)}).get("findScene") or {}
    problems = []
    want = (scraped.get("title") or "").strip()
    if want and (d.get("title") or "").strip() != want:
        problems.append(f"the title is still {d.get('title')!r}, not {want!r}")
    if scraped.get("date") and d.get("date") != scraped["date"]:
        problems.append("the date is missing")
    if (scraped.get("studio") or {}).get("name") and not d.get("studio"):
        problems.append(f"the studio {scraped['studio']['name']!r} is not linked")
    wanted = len(scraped.get("performers") or [])
    if wanted and len(d.get("performers") or []) < wanted:
        problems.append(f"{wanted - len(d.get('performers') or [])} of {wanted} performers are not linked")
    return problems


def _tag_imported_scene(stash_client, stash_id, remote_target_path, endpoint=None, provider=None):
    """Applies full StashDB metadata (title/date/details/studio/
    performers/stash_ids) to a freshly-imported scene -- added
    2026-09-19 after a real gap found live: this pipeline only ever
    scanned a new file into Stash and fingerprint-verified it
    (verify_downloaded_file() above), it never tagged it, so every
    scene this sidecar has imported since Milestone 2 (2026-09-17,
    when file handling moved off Whisparr) landed in Stash completely
    blank -- no title, no studio, no performers -- and effectively
    invisible browsing normally (Whisparr's own import used to leave
    scenes properly tagged; nothing replaced that step once this
    project took over). Reuses library_check.apply_fix()'s exact
    scrape-by-id + conflict-check + retag sequence -- the same "Fix
    mismatch" maintenance tool, just applied to a brand new scene
    instead of a wrongly-tagged existing one, with
    `create_missing_performers=True` (2026-09-19, per the user's own
    request after noticing a performer StashDB knows about but Stash
    didn't yet got silently dropped instead of created -- see
    stash_client.py's create_performer_from_scraped()/retag_scene()
    docstrings; opted in ONLY here, not for the Library Check
    maintenance tool's own default use of apply_fix(), which can touch
    many scenes at once and keeps its existing conservative behavior).
    Best-effort: a tagging failure here doesn't fail the import itself
    (the file is already correctly placed and fingerprint-verified
    either way) -- a still-untagged scene can be caught and retried
    later by a Library Check maintenance pass. Returns the local scene
    id on success (so the caller can also trigger `_trigger_generate()`
    without a second find_scene_by_path() lookup), or None if the
    scene couldn't be found/tagged."""
    scene = stash_client.find_scene_by_path(remote_target_path)
    if scene is None:
        logger.warning("_tag_imported_scene: scene not found at %s right after a successful scan+verify, "
                        "skipping tagging", remote_target_path)
        return None
    try:
        result = library_check.apply_fix(stash_client, scene["id"], stash_id, create_missing_performers=True, create_missing_studios=True,
                                         endpoint=endpoint, keep_other_endpoints=True)
    except Exception:
        logger.exception("_tag_imported_scene: failed to tag newly-imported scene %s (stashdb %s)",
                          scene["id"], stash_id)
        if provider:
            history.scene("warning", "import", "Imported, but the metadata could not be applied (see the log): the scene keeps the name of its file",
                          provider, stash_id, details={"path": remote_target_path})
        return scene["id"]
    # v0.338.0: read the scene back and compare with the scrape. 34 of 62 scenes tagged this way kept the title Stash made of the file name although the
    # rest of the same update was there; History said "Imported and verified" all the same. One more try, then the warning says what is missing.
    scraped = (result or {}).get("scraped")
    if scraped:
        try:
            time.sleep(TAG_READBACK_DELAY)
            problems = _metadata_problems(stash_client, scene["id"], scraped)
            logger.info("tagged scene %s: title sent %r, answer %r, read back %s", scene["id"], scraped.get("title"), (result or {}).get("title"),
                        problems or "complete")
            if problems:
                logger.warning("_tag_imported_scene: scene %s is not complete after the update (%s): applying it again", scene["id"], "; ".join(problems))
                library_check.apply_fix(stash_client, scene["id"], stash_id, create_missing_performers=True, create_missing_studios=True,
                                        endpoint=endpoint, keep_other_endpoints=True)
                time.sleep(TAG_READBACK_DELAY)
                problems = _metadata_problems(stash_client, scene["id"], scraped)
            if problems and provider:
                history.scene("warning", "import", "Imported, but the metadata is incomplete: " + "; ".join(problems), provider, stash_id,
                              details={"path": remote_target_path, "scene": scene["id"]})
        except Exception:
            logger.exception("_tag_imported_scene: reading scene %s back failed", scene["id"])
    return scene["id"]


def _trigger_generate(stash_client, scene_id):
    """Triggers Stash's own Generate task (covers/sprites/previews) for
    a freshly-imported scene -- added 2026-09-19 per the user's own
    request after noticing a newly-imported scene had no thumbnail/
    preview even once correctly scanned and tagged (scan_paths()'s own
    `scanGeneratePhashes` only covers the fingerprint verification
    needs, not the actual UI media). Fire-and-forget (see
    stash_client.py's generate_metadata_for_scenes() docstring for why
    this deliberately does NOT wait_for_job() on it) -- best-effort,
    same reasoning as _tag_imported_scene() above: a failure here
    doesn't fail the import, the file is already correctly placed and
    verified either way."""
    try:
        stash_client.generate_metadata_for_scenes([scene_id])
    except Exception:
        logger.exception("_trigger_generate: failed to queue Generate for scene %s", scene_id)


def run_file_import(db, whisparr_client, stash_client, stashdb_client, source,
                     source_remote_root, source_local_mount, whisparr_root_folder_path,
                     local_media_mount, scene_format, scene_folder_format, use_hardlinks, recycle_bin_path,
                     set_permissions, chmod_folder, chown_group, get_provider_client=None):
    """Runs `source.list_completed_downloads()` and imports each one.
    Returns {"checked", "imported": [...], "import_failed": [...], "errors": [...]}.

    `source_remote_root`/`source_local_mount` are the pair matching
    whichever `source` was passed in (see download_sources.py and
    main.py's run_file_import() wrapper, which picks the right pair for
    the active `file_import_source` setting)."""
    items = source.list_completed_downloads()
    imported, failed, errors = [], [], []

    for item in items:
        try:
            result = import_one(db, stash_client, stashdb_client, item, source_remote_root,
                                 source_local_mount, whisparr_root_folder_path, local_media_mount,
                                 scene_format, scene_folder_format, use_hardlinks, recycle_bin_path,
                                 set_permissions, chmod_folder, chown_group, get_provider_client)
        except Exception as e:
            logger.exception("run_file_import: unexpected failure importing scene %s", item.get("stash_id"))
            errors.append({"stash_id": item.get("stash_id"), "error": str(e)})
            continue

        if result["status"] == "imported":
            imported.append(result)
            # SabnzbdSource items never have a Whisparr queue entry to
            # clear (queue_id is always None there, see
            # download_sources.py) -- only WhisparrQueueSource items do.
            if item.get("queue_id"):
                whisparr_client.clear_queue_item(item["queue_id"])
        elif result["status"] in ("failed", "import_failed"):
            failed.append(result)
        # "moved_unverified": left in Whisparr's queue, retried next run

    if imported:
        logger.info("file import: %d download(s) imported: %s", len(imported), imported)
    if failed:
        logger.warning("file import: %d download(s) failed: %s", len(failed), failed)

    retry_result = retry_pending_verifications(db, stash_client, stashdb_client, get_provider_client)
    recheck_unverified_imports(db, stash_client, stashdb_client, get_provider_client)
    imported.extend(retry_result["imported"])
    failed.extend(retry_result["import_failed"])

    return {"checked": len(items) + retry_result["checked"], "imported": imported,
            "import_failed": failed, "errors": errors}


def retry_pending_verifications(db, stash_client, stashdb_client, get_provider_client=None):
    """Retries verification for every 'sent_to_whisparr' release whose
    file this pipeline already moved into place (import_one() recorded
    `pending_import_path` right after the move, before verification)
    but couldn't yet confirm -- the `moved_unverified` outcome above,
    e.g. Stash's own phash generation lagging behind its scan job.

    Added 2026-09-19 (v0.41.12) as a purely ADDITIVE companion to
    import_check.py's check_import_status() -- that check is the
    original Milestone 1 path, reading Whisparr's own `movieFileId`,
    and stays completely untouched here: it's correct and still needed
    for anyone running this project with Whisparr's own native
    Completed Download Handling back ON (`file_import_source =
    "whisparr_built_in"`), where Whisparr does its own import and this
    sidecar's pipeline never runs at all, so `pending_import_path` is
    never set in that mode either -- this function has nothing to do
    for that setup and stays a no-op. Under the `sidecar_sabnzbd`
    default, though, Whisparr's CDH is off and never learns about a
    file this sidecar moved itself, so `movieFileId` never gets set --
    found live 2026-09-19: a release stuck at 'sent_to_whisparr'
    forever despite its file already sitting correctly in the library,
    with nothing able to notice. This is the missing other half,
    scoped to exactly the releases import_one() itself flagged as
    still-pending.

    Returns {"checked", "imported": [...], "import_failed": [...]},
    same shape run_file_import() merges its own result with."""
    imported, failed, unscanned = [], [], []
    unscanned_rows = {}
    scan_busy = None  # asked once per run, and only when a file needs it
    pending = release_repo.list_pending_sidecar_verifications(db)
    for release in pending:
        stash_id = release["scene_stashdb_id"]
        path = release["pending_import_path"]
        try:
            with _finalize_lock:
                # Re-checked under the lock: the scene-created hook may
                # have finished this one while this loop was running.
                if not any(r["scene_stashdb_id"] == stash_id
                           for r in release_repo.list_pending_sidecar_verifications(db)):
                    continue
                provider = release["provider"]
                result = _finalize_verification(db, stash_client,
                                                _provider_client(provider, stashdb_client, get_provider_client),
                                                provider, stash_id, path)
        except Exception:
            logger.exception("retry_pending_verifications: verification failed for scene %s", stash_id)
            continue
        if result is None:
            # Still not ready -- pending_import_path stays set, retried again next run. If Stash does not list the file at that path, it is
            # (1) moved by another plugin (a rename plugin acts the moment the scene exists): followed by its Stash file id, or
            # (2) still waiting for its scan in Stash's one-job-at-a-time queue: nothing to do, or
            # (3) lost (Stash restarted between the move and the scan, 2026-11-07): collect the path for ONE new scan below.
            try:
                result, path_now = _look_for_moved_file(db, stash_client, stashdb_client, get_provider_client, release, path)
                if result is not None:
                    _rescan_count.pop(path, None)
                    (imported if result["status"] == "imported" else failed).append(result)
                    continue
                if stash_client.find_scene_by_path(path_now) is None:
                    if scan_busy is None:
                        scan_busy = _scan_queue_busy(stash_client)
                    if not _scan_still_expected(release, scan_busy):
                        unscanned.append(path_now)
                        unscanned_rows[path_now] = release
            except Exception:
                logger.exception("retry_pending_verifications: Stash lookup failed for %s", path)
            continue
        _rescan_count.pop(path, None)
        (imported if result["status"] == "imported" else failed).append(result)

    _rescan_unknown(stash_client, unscanned, unscanned_rows)
    return {"checked": len(pending), "imported": imported, "import_failed": failed}


SCAN_WAIT_MAX = 60 * 60  # seconds a file may wait for a scan that Stash's queue still shows before one more is asked for (a stuck queue, a lost scan)
MAX_RESCANS = 2  # scans asked for a file Stash never lists; then the Queue says so instead of asking again


def _scan_queue_busy(stash_client):
    """Is a Stash scan job waiting or running? False when Stash cannot be asked (then the safety net acts as it did before v0.297.1)."""
    try:
        return bool(stash_client.scan_jobs_active())
    except Exception:
        logger.exception("retry_pending_verifications: could not read Stash's job queue")
        return False


def _scan_still_expected(release, scan_busy):
    """A scan job is in Stash's queue and the file has not waited an hour: its own scan is most likely one of them. A second scan of the
    same file only ran for milliseconds after the first and made Stash tell its pages twice within a few ms (v0.297.1)."""
    waited = time.time() - (release.get("pending_import_at") or time.time())
    return bool(scan_busy) and waited < SCAN_WAIT_MAX


def _look_for_moved_file(db, stash_client, stashdb_client, get_provider_client, release, path):
    """(result, path now) for a pending file that another plugin may have moved after the scene was created: it is followed by its Stash file id
    as for a failed import, and verified at the new path. `result` is the verification outcome (None when not decided yet or when the file
    is where it was put); `path now` is where Stash has the file."""
    healed = heal_pending_path(db, stash_client, release, what="the import")
    new_path = healed.get("pending_import_path") or path
    if new_path == path:
        return None, path
    provider = release["provider"]
    with _finalize_lock:
        return _finalize_verification(db, stash_client, _provider_client(provider, stashdb_client, get_provider_client),
                                      provider, release["scene_stashdb_id"], new_path), new_path


_rescan_last = {}  # path -> time of the last re-scan request (memory; a restart allows one extra scan, harmless)
_rescan_count = {}  # path -> scans asked for it by this safety net (memory)
_RESCAN_MIN_SECONDS = 20 * 60  # a scan of a busy Stash queue can take a while: do not stack scan jobs on top of each other


def _rescan_unknown(stash_client, paths, rows=None):
    """One Stash scan job for the moved files Stash has not picked up (lost scan job), at most once per path and 20 minutes. A file that Stash
    still does not list after MAX_RESCANS scans is reported (the download's "verifying" line in the Queue, and History) and left alone."""
    now = time.time()
    due = []
    for p in paths:
        if _rescan_count.get(p, 0) >= MAX_RESCANS:
            _give_up_on_scan(p, (rows or {}).get(p))
        elif now - _rescan_last.get(p, 0) >= _RESCAN_MIN_SECONDS:
            due.append(p)
    if not due:
        return None
    try:
        job = stash_client.scan_paths(due)
    except Exception:
        logger.exception("retry_pending_verifications: re-scan of %d unknown file(s) failed", len(due))
        return None
    for p in due:
        _rescan_last[p] = now
        _rescan_count[p] = _rescan_count.get(p, 0) + 1
    logger.info("retry_pending_verifications: Stash did not know %d moved file(s), scan job %s started", len(due), job)
    return job


def _give_up_on_scan(path, release):
    """Says why a moved file stays unverified when Stash does not list it after repeated scans: it is no scan problem any more."""
    import verification
    message = (f"Stash still does not list the file after {MAX_RESCANS} scans: check the library path and the exclusion settings, "
               "or whether another plugin moved it")
    verification.wait_reasons[path] = message
    if release:
        history.scene("warning", "import", message, release["provider"], release["scene_stashdb_id"], details={"path": path}, dedupe_minutes=24 * 60)


# Last re-check per scene id (in-memory, resets on restart -- then one
# extra check, harmless). Keeps the provider API calls for unverified
# imports to one per scene per _UNVERIFIED_RECHECK_SECONDS, although
# recheck_unverified_imports() is called on every import run.
_unverified_last_check = {}
_UNVERIFIED_RECHECK_SECONDS = 6 * 3600


def recheck_unverified_imports(db, stash_client, stashdb_client, get_provider_client=None):
    """Re-verifies imports that went in unverified (provider had no
    fingerprints yet, 2026-09-25). Match -> the marker is cleared;
    mismatch -> 'import_failed' + fingerprint_mismatch, so the Activity
    page offers "Fix wrong download"; still nothing on the provider ->
    stays unverified, checked again in 6h. Best-effort per scene."""
    now = time.time()
    for release in release_repo.list_unverified_imports(db):
        stash_id, provider, path = release["scene_stashdb_id"], release["provider"], release["pending_import_path"]
        if now - _unverified_last_check.get(stash_id, 0) < _UNVERIFIED_RECHECK_SECONDS:
            continue
        _unverified_last_check[stash_id] = now
        try:
            client = _provider_client(provider, stashdb_client, get_provider_client)
            verified, found_title = verify_downloaded_file(stash_client, client, stash_id, path)
        except Exception:
            logger.exception("recheck_unverified_imports: check failed for %s scene %s", provider, stash_id)
            continue
        if verified is True:
            release_repo.set_pending_import_path_for_scene(db, provider, stash_id, None)
            release_repo.set_import_error_for_scene(db, provider, stash_id, None, None)
            logger.info("recheck_unverified_imports: %s scene %s now verified", provider, stash_id)
            history.scene("info", "import", "Verified later (fingerprints appeared upstream)", provider, stash_id)
        elif verified is False:
            release_repo.set_status_for_scene(db, provider, stash_id, "import_failed")
            release_repo.set_import_error_for_scene(db, provider, stash_id, "fingerprint_mismatch",
                                                      f"Stash has it as {found_title!r}")
            logger.warning("recheck_unverified_imports: %s scene %s turned out NOT to match (Stash has it as %r)",
                           provider, stash_id, found_title)
            history.scene("error", "import", "Imported file turned out NOT to match the scene's fingerprints",
                          provider, stash_id)


def blocklist_download(db, release):
    """Puts the release this sidecar downloaded for `release`'s scene on
    that scene's own blocklist (`review_rejected_titles`, checked by every
    later search), looked up via its recorded download job (SABnzbd's
    history `name` is the original release title). Returns the title, or
    None when it couldn't be determined. Split out of fix_wrong_download()
    2026-09-26 -- the VR check reuses it for a 2D download of a VR scene."""
    provider, scene_stashdb_id = release["provider"], release["scene_stashdb_id"]
    title = None
    if release.get("download_client_id") and release.get("download_job_id"):
        try:
            client_row = download_client_repo.get_one(db, release["download_client_id"])
            if client_row is not None and client_row["type"] == "sabnzbd":
                client = SabnzbdClient(client_row["url"], client_row["api_key"])
                job = client.find_history_by_nzo_id(release["download_job_id"])
                if job is not None:
                    title = job.get("name")
            elif client_row is not None and client_row["type"] == "qbittorrent":
                title = release.get("grabbed_title")  # the torrent's own name can differ from the release title the indexer showed
        except Exception:
            logger.exception("blocklist_download: couldn't look up the download job for scene %s", scene_stashdb_id)
    if not title:  # the entry may be gone from the client's history (removed after the import): our own records still know the name
        title = release.get("grabbed_title") or download_history_cleanup.ledger_title_for_job(db, release.get("download_job_id"))
    if title:
        release_repo.add_review_rejected_title(db, provider, scene_stashdb_id, title)
        logger.info("blocklisted %r for scene %s (this sidecar's own list)", title, scene_stashdb_id)
        history.scene("warning", "blocklist", f"Blocklisted {title}", provider, scene_stashdb_id)
    else:
        logger.warning("couldn't determine the downloaded release's own title for scene %s -- this sidecar's "
                       "own blocklist won't exclude it", scene_stashdb_id)
    return title


def fix_wrong_download(db, stash_client, whisparr_client, provider, scene_stashdb_id, entity_type,
                        entity_stashdb_id, whisparr_root_folder_path, local_media_mount, recycle_bin_path,
                        file_path=None, discard=False, stashdb_client=None, get_provider_client=None):
    """"Fix wrong download" retry action for a 'fingerprint_mismatch'
    'import_failed' release (2026-09-23) -- see project_roadmap_todo.md
    memory's "Import-failed reason + conditional Retry" entry for the
    full design discussion. Distinct from handoff.fix_mismatched_download()
    (built for a DIFFERENT scenario -- Whisparr's own `hasFile: true`
    pointing at wrong content): this is for a release THIS sidecar's own
    pipeline imported and then found doesn't match StashDB's own
    fingerprints (see verify_downloaded_file(), import_one()'s
    `verified is False` branch above).

    1. Blocklist the exact wrong release so it doesn't get grabbed
       again. ALWAYS added to this sidecar's own
       `release.review_rejected_titles` (release_repo.
       add_review_rejected_title() -- the same list _select_best() now
       also checks, see indexer_search.py's own 2026-09-23 fix) --
       looked up via the release's recorded `download_client_id`/
       `download_job_id` (SabnzbdClient.find_history_by_nzo_id()'s own
       `name` field is the original release title). Best-effort ALSO
       pushed to Whisparr's OWN blocklist
       (whisparr_client.find_grabbed_history_event()+
       mark_history_failed(), same pattern handoff.
       fix_mismatched_download() already uses) -- only actually does
       anything if Whisparr itself made the original grab
       (search_sidecar_import/full_whisparr presets); silently no-ops
       for a sidecar-initiated grab (bookkeeping_only, via Whisparr's
       /release OR Prowlarr), since Whisparr has no history record of a
       grab it never initiated.
    2. Removes the wrong file SAFELY, not a hard delete: deletes just
       the Stash scene record (`stash_client.destroy_scene(delete_file=
       False)`), then moves the actual file into the recycle bin via
       the same `_recycle_existing_target()` mechanism already used for
       an overwrite -- reversible, matching why the recycle bin exists
       at all (user's own explicit choice over a hard delete).
    3. Puts the release back on the wishlist ('sent_to_whisparr' since
       2026-09-26, was 'backlog' -- which is never searched automatically;
       clears
       download_client_id/download_job_id/import_error_code/
       import_error_detail/pending_import_path) so the next search
       cycle retries fresh, now excluding the just-blocklisted title.

    Best-effort throughout except for the release lookup itself --
    a missing download-job/Stash-scene/Whisparr-history piece just
    means that one part of the cleanup has nothing to do, not a reason
    to fail the whole retry. Returns a small summary dict."""
    release = release_repo.get_release(db, provider, scene_stashdb_id, entity_type, entity_stashdb_id)
    if release is None:
        raise ValueError(f"No release found for scene {scene_stashdb_id} / {entity_type} {entity_stashdb_id}")
    if not file_path and release.get("import_error_code") == "fingerprint_mismatch":
        release = heal_pending_path(db, stash_client, release)  # a rename plugin may have moved the file: it goes to the recycle bin where it is now

    # Is the "wrong" file one we want for ANOTHER scene (wishlist / upgrade list)? Then it is not thrown away unasked (v0.260.14): the answer
    # stored at the mismatch is used, else the provider is asked now; `discard` (the "Discard anyway" click) skips this.
    found = None
    if not discard and not file_path and release.get("import_error_code") == "fingerprint_mismatch" and release.get("pending_import_path"):
        found = stored_found(release)
        already_checked = False
        try:
            already_checked = bool(json.loads(release.get("mismatch_found") or "null"))  # an empty check is stored too: not repeated
        except ValueError:
            pass
        if not found and not already_checked:
            try:
                found = identify_wrong_file(db, stash_client, _provider_client(provider, stashdb_client, get_provider_client), provider,
                                            scene_stashdb_id, release["pending_import_path"])
            except Exception:
                logger.exception("fix_wrong_download: looking up the wrong file failed for scene %s -- going on", scene_stashdb_id)
                found = None
        if found:
            found = {**found, "list": _list_of_scene(db, provider, found.get("id"))}  # as it is NOW (the scene may have been imported meanwhile)
        if found and found.get("list") in ("wishlist", "upgrade"):
            return {"wanted_elsewhere": found, "status": release.get("status")}

    blocklisted_title = blocklist_download(db, release)

    # The hashes and the fetch data of a wrong file are kept (v0.260.15) although the file goes: they live in Stash's scene record, which is
    # destroyed below. A file that was identified as another scene is recorded for THAT scene already (identify_wrong_file); one that matches no
    # known scene is recorded under the scene it was fetched for, with source 'wrong' (= a release that is NOT that scene's).
    if not file_path and release.get("pending_import_path") and release.get("import_error_code") == "fingerprint_mismatch":
        identified = bool(found) or bool(stored_found(release))
        if not identified:
            known_release.record(db, stash_client, provider, scene_stashdb_id, release["pending_import_path"],
                                 blocklisted_title or release.get("grabbed_title"), "wrong", _grab_info_of(db, provider, scene_stashdb_id))

    try:
        movie = whisparr_client.find_by_stash_id(scene_stashdb_id)
        if movie is not None:
            history_id = whisparr_client.find_grabbed_history_event(movie["id"])
            if history_id is not None:
                whisparr_client.mark_history_failed(history_id)
                logger.info("fix_wrong_download: blocklisted grab %s on Whisparr too, movie %s",
                            history_id, movie["id"])
    except Exception:
        logger.exception("fix_wrong_download: best-effort Whisparr blocklist failed for scene %s, continuing",
                          scene_stashdb_id)

    # `file_path` (2026-09-26, VR check): the flagged file's own Stash path
    # -- a verified import no longer has pending_import_path set.
    path = file_path or release["pending_import_path"]
    if path:
        try:
            scene = stash_client.find_scene_by_path(path)
            if scene is not None:
                stash_client.destroy_scene(scene["id"], delete_file=False, delete_generated=True)
                logger.info("fix_wrong_download: deleted Stash scene %s (kept the file for the recycle bin)",
                            scene["id"])
            local_path = _to_local_path(path, whisparr_root_folder_path, local_media_mount)
            _recycle_existing_target(local_path, local_media_mount, recycle_bin_path)
        except Exception:
            logger.exception("fix_wrong_download: couldn't clean up the wrong file at %s for scene %s",
                              path, scene_stashdb_id)

    # v0.326.3: the wrong download itself leaves the client too (a torrent with its data; a Usenet job from its history) when "Remove completed downloads"
    # is on: the library copy is in the recycle bin now, and nothing would ever take the rest out -- the job id is cleared just below, so the
    # periodic cleanup does not know it any more, and it stayed in the completed folder for good. Not when another scene's row uses the same download.
    if release.get("download_job_id") and not _download_of_other_rows(db, release):
        _remove_download_now(db, release)

    # Back on the WISHLIST (2026-09-26, was 'backlog'): the button promises
    # "let this sidecar search again", but nothing ever searches the
    # backlog automatically -- 'sent_to_whisparr' without a download job
    # is exactly what the periodic indexer search picks up (the
    # blocklisted title stays excluded).
    release_repo.set_status_for_scene(db, provider, scene_stashdb_id, "sent_to_whisparr")
    release_repo.set_download_job_for_scene(db, provider, scene_stashdb_id, None, None)
    release_repo.set_import_error_for_scene(db, provider, scene_stashdb_id, None, None)
    release_repo.set_pending_import_path_for_scene(db, provider, scene_stashdb_id, None)

    release_repo.set_mismatch_found_for_scene(db, provider, scene_stashdb_id, None)
    import upgrades
    if upgrades.return_to_upgrade_list(db, provider, scene_stashdb_id):  # an upgrade download: wanted again there, not on the wishlist
        history.scene("info", "upgrade", "Fix wrong download: wrong file to the recycle bin, the upgrade is wanted again",
                      provider, scene_stashdb_id)
        return {"blocklisted_title": blocklisted_title, "status": "upgrade_wanted"}
    history.scene("info", "wishlist", "Fix wrong download: wrong file to the recycle bin, back on the wishlist",
                  provider, scene_stashdb_id)
    return {"blocklisted_title": blocklisted_title, "status": "sent_to_whisparr"}


def identify_failed_import(db, stash_client, stashdb_client, provider, stash_id, get_provider_client=None):
    """"Which scene is it?" on an Import-failed row (older rows have no lookup stored): see identify_wrong_file()."""
    row = failed_import_row(db, stash_client, provider, stash_id)
    if row is None:
        return {"error": "no failed import with a recorded file for this release"}
    found = identify_wrong_file(db, stash_client, _provider_client(provider, stashdb_client, get_provider_client), provider, stash_id,
                                row["pending_import_path"])
    return {"found": found}
