"""Maintenance page: retroactive Library Check + bulk correction
(2026-09-16, see PROGRESS.md's "Maintenance page" section).

Backed by library_check.py's shared logic (also used standalone by
scripts/audit_library_fingerprints.py and
scripts/fix_library_mismatches.py) and library_check_repo.py's DB
persistence (library_check_run/library_check_finding, see db.py).

Deliberately does NOT use scan.py's pattern of letting FastAPI's own
threadpool block the triggering HTTP call until the whole job
finishes -- a full check took ~9 minutes against the real library
(2026-09-15/16), and the Maintenance page needs a genuinely live,
Stash-Tagger-style progress bar while it runs. `run_now()` below
explicitly spawns its own `threading.Thread` and returns immediately;
`/library-check/status` reads the run row's live progress from the DB,
pollable independently the whole time."""
import json
from indexer_search import public_candidate
import renamer_check
import logging
import threading
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import file_handling
import history
import fingerprint_provider
import shared_fingerprint
import studio_coupling
import library_check
import library_check_repo
import library_movies
import own_ids
import quality_profile_repo
import release_repo
import library_rename
import metadata_repair
import take_over
import upgrades
import vr_check
import duration_check
import group_compare
import kept_lists
import scene_compare

router = APIRouter(prefix="/maintenance", tags=["maintenance"])

logger = logging.getLogger(__name__)
_db = None
_get_stash_client = None
_get_stashdb_client = None
_get_provider_client = None
_to_local = None
_organizer = None
_importer = None
_movies = None
_organize_scene = None
_check_lock = threading.Lock()


_vr_job = None
_fix_wrong_download = None


_upgrade_search = None
_cutoff_resolution = None
_recycle = None


def init_maintenance_router(db, get_stash_client, get_stashdb_client, vr_job=None, fix_wrong_download=None,
                            upgrade_search=None, cutoff_resolution=None, get_provider_client=None, to_local=None,
                            organizer_factory=None, importer_factory=None, movies_factory=None, duration_job=None, readd=None, library_check_job=None, recycle=None,
                            organize_scene=None):
    global _db, _get_stash_client, _get_stashdb_client, _vr_job, _fix_wrong_download
    global _upgrade_search, _cutoff_resolution, _get_provider_client, _to_local, _organizer, _importer, _movies
    global _duration_job, _readd, _library_check_job, _recycle
    _recycle = recycle
    global _organize_scene
    _organize_scene = organize_scene
    _duration_job, _readd, _library_check_job = duration_job, readd, library_check_job
    _importer = importer_factory
    _movies = movies_factory
    _get_provider_client = get_provider_client
    _to_local = to_local
    _organizer = organizer_factory
    _db = db
    _get_stash_client = get_stash_client
    _get_stashdb_client = get_stashdb_client
    _vr_job = vr_job
    _fix_wrong_download = fix_wrong_download
    _upgrade_search = upgrade_search
    _cutoff_resolution = cutoff_resolution


# --- Upgrade search (2026-09-26, upgrades.py) ---

def _add_scene_info(candidates):
    """Studio + release date for the manual search prefill ("Studio.YY.MM.DD"), from the release rows when the scene has any."""
    with _db.connect() as conn:
        info = {(r["provider"], r["scene_stashdb_id"]): (r["studio_name"], r["scene_date"]) for r in conn.execute(
            "SELECT provider, scene_stashdb_id, studio_name, scene_date FROM release WHERE studio_name != ''")}
    for c in candidates:
        c["studio_name"], c["scene_date"] = info.get((c.get("provider"), c.get("provider_scene_id")), (None, None))


def _add_live_state(candidates):
    """What is true NOW (v0.339.1), not what the last search wrote down: `in_pipeline` = a download for the scene runs at this moment (the release is on the wishlist
    with a download job); `scene_gone` = the Stash scene of the entry does not exist any more (its file went with it), so there is nothing to search an upgrade for.
    Finished / dismissed entries are left out; when Stash cannot be asked nothing is flagged."""
    open_rows = [c for c in candidates if c.get("status") in ("wanted", "review", "check", "grabbed", "wishlist")]
    if not open_rows:
        return
    with _db.connect() as conn:
        running = {(r["provider"], r["scene_stashdb_id"]) for r in conn.execute(
            "SELECT provider, scene_stashdb_id FROM release WHERE status = 'sent_to_whisparr' AND download_job_id IS NOT NULL")}
    for c in open_rows:
        c["in_pipeline"] = (c.get("provider"), c.get("provider_scene_id")) in running
    try:
        alive = _get_stash_client().existing_scene_ids([c["scene_id"] for c in open_rows])
    except Exception:
        logger.warning("upgrade list: Stash could not be asked which scenes still exist", exc_info=True)
        return
    for c in open_rows:
        if c["status"] != "grabbed":  # a grabbed upgrade is being imported: its scene is looked after by the import
            c["scene_gone"] = str(c["scene_id"]) not in alive


def _public_upgrade(cand):
    """An upgrade row for the browser: its stored review candidate (a JSON string in the table) without the download / magnet links, which carry
    the indexer's API key. Accept uses the candidate stored on the server."""
    raw = cand.get("review_candidate")
    if not raw:
        return cand
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {**cand, "review_candidate": None}
    clean = public_candidate(parsed)
    return {**cand, "review_candidate": json.dumps(clean) if isinstance(raw, str) else clean}


@router.get("/upgrades")
def upgrades_list():
    from routers.settings import get_setting_value
    candidates = [_public_upgrade(c) for c in upgrades.list_candidates(_db, ("wanted", "grabbed", "review", "done", "dismissed", "wishlist", "check"))]
    _add_scene_info(candidates)
    _add_live_state(candidates)
    return {
        "candidates": candidates,
        "enabled": get_setting_value(_db, "upgrade_search_enabled", "false") == "true",
        "per_run": get_setting_value(_db, "upgrade_search_per_run", "20"),
        "interval_hours": get_setting_value(_db, "upgrade_search_interval_hours", "12"),
        "cutoff_resolution": _cutoff_resolution() if _cutoff_resolution else None,
        "dry_run_button": get_setting_value(_db, "upgrade_dry_run_button", "false") == "true",
        "profiles": [{"id": p["id"], "name": p["name"]} for p in quality_profile_repo.list_all(_db)],
        "active_profile_id": get_setting_value(_db, "quality_profile_id", ""),
    }


# declared before /upgrades/{cand_id}, which would take "leftovers" for an id
@router.get("/upgrades/leftovers")
def upgrades_leftovers():
    """Old files of finished upgrades that were not recycled (upgrades.leftover_old_files(), v0.339.1). Changes nothing."""
    return {"items": upgrades.leftover_old_files(_db, _get_stash_client(), _to_local)}


@router.post("/upgrades/leftovers/recycle")
def upgrades_leftovers_recycle(body: dict):
    return upgrades.recycle_leftover_files(_db, _get_stash_client(), _to_local, _recycle, body.get("paths") or [])


@router.get("/upgrades/{cand_id}")
def upgrades_get(cand_id: int):
    """One candidate in the shape of its entry in the list (the page redraws a row after an action without fetching the whole list)."""
    cand = upgrades.get_candidate(_db, cand_id)
    if not cand:
        return {"not_found": True}
    cand = _public_upgrade(cand)
    _add_scene_info([cand])
    _add_live_state([cand])
    return {"candidate": cand}


@router.post("/upgrades/refresh")
def upgrades_refresh():
    from routers.settings import get_setting_value
    return upgrades.refresh_candidates(_db, _get_stash_client(), lambda k, d: get_setting_value(_db, k, d),
                                       _cutoff_resolution() if _cutoff_resolution else None)


@router.post("/upgrades/finish-replacements")
def upgrades_finish_replacements():
    """Retires the old files of finished upgrades that are still in their scene (upgrades.finish_replacements(), v0.273.4)."""
    return upgrades.finish_replacements(_db, _get_stash_client(), _to_local, _recycle)


@router.post("/upgrades/{cand_id}/search")
def upgrades_search(cand_id: int, dry_run: bool = True):
    return _upgrade_search(cand_id, dry_run=dry_run)


@router.post("/upgrades/library-check/start")
def upgrades_library_check_start(force: bool = False):
    """One-time check of the whole library for upgrade candidates (upgrade_library_check.py); `force` asks the providers for every length again."""
    return _library_check_job.start(force)


@router.get("/upgrades/library-check/status")
def upgrades_library_check_status():
    from routers.settings import get_setting_value
    return {"job": _library_check_job.status, "last": _library_check_job.last_run(), "cutoff_resolution": _cutoff_resolution() if _cutoff_resolution else None,
            "vr_min_mbps": get_setting_value(_db, "vr_upgrade_min_mbps", "8"), **duration_check.summary(_db)}


# --- "Wrong length" candidates (v0.241.0): the Duration mismatch page moved into Upgrade wanted ---

_dur_sync = {"running": False, "phase": "", "done": 0, "total": 0, "result": None, "error": None, "finished_at": None}


@router.post("/upgrades/duration/sync")
def upgrades_duration_sync(body: dict | None = None):
    """Runs in the background: optionally the duration check itself (`run_check`: the providers are asked for the lengths of new scenes;
    `force` = every scene again), then the 'wrong length' candidates are made to match the stored comparison at `threshold` percent (saved)."""
    import threading
    import time
    import upgrade_library_check
    body = body or {}
    if _dur_sync["running"]:
        return {"started": False, "running": True}
    if body.get("threshold") is not None:
        try:
            upgrade_library_check.set_duration_threshold(_db, body["threshold"])
        except (TypeError, ValueError):
            raise HTTPException(400, "threshold must be a number (percent)")
    run_check, force = bool(body.get("run_check")), bool(body.get("force"))

    def work():
        _dur_sync.update(running=True, phase="", done=0, total=0, result=None, error=None)
        try:
            if run_check:
                _dur_sync["phase"] = "asking the providers for the lengths"
                res = _duration_job.run(force)
                if res.get("skipped"):  # one is already running: join it
                    while _duration_job.status.get("running"):
                        time.sleep(3)
                elif res.get("error"):
                    raise RuntimeError(f"the duration check failed: {res['error']}")
            _dur_sync["phase"] = "updating the list"
            _dur_sync["result"] = upgrade_library_check.sync_duration_candidates(
                _db, _get_stash_client(), upgrade_library_check.duration_threshold(_db), _dur_sync)
        except Exception as e:  # noqa: BLE001
            logger.exception("duration candidates failed")
            _dur_sync["error"] = f"{type(e).__name__}: {e}"
        finally:
            _dur_sync.update(running=False, phase="", finished_at=time.time())

    threading.Thread(target=work, daemon=True, name="duration-candidates").start()
    return {"started": True}


@router.get("/upgrades/duration/status")
def upgrades_duration_status():
    import upgrade_library_check
    return {"sync": dict(_dur_sync), "job": _duration_job.status, "threshold": upgrade_library_check.duration_threshold(_db), **duration_check.summary(_db)}


class UpgradeBulkBody(BaseModel):
    ids: list[int]
    action: str  # dismiss | restore | approve | wishlist | unwishlist | profile | search
    statuses: dict[str, str] | None = None  # restore: {id: status to go back to}
    profile_id: int | None = None  # profile: None / 0 = the profile of the Settings again
    previous: dict | None = None  # unwishlist: {id: {"status", "rows"}} as wishlist returned it


BULK_SEARCH_MAX = 10


@router.post("/upgrades/bulk")
def upgrades_bulk(body: UpgradeBulkBody):
    """Bulk actions on Upgrade wanted (v0.237.0). dismiss: returns the previous status of each (for the Undo); restore: back to those
    statuses; wishlist / unwishlist: to the normal wishlist and back (upgrades.to_wishlist); profile: sets / clears the candidates' own quality profile; search: real searches, one after the other, at most BULK_SEARCH_MAX."""
    ids = list(dict.fromkeys(int(i) for i in body.ids))
    if not ids:
        raise HTTPException(400, "no candidates selected")
    if body.action == "dismiss":
        previous = {}
        for i in ids:
            cand = upgrades.get_candidate(_db, i)
            if cand and cand["status"] in ("wanted", "review", "grabbed", "check"):
                previous[str(i)] = cand["status"]
                upgrades.set_candidate(_db, i, status="dismissed")
        return {"ok": True, "changed": len(previous), "previous": previous}
    if body.action == "restore":
        restored = 0
        for i in ids:
            cand = upgrades.get_candidate(_db, i)
            status = (body.statuses or {}).get(str(i), "wanted")
            if cand and cand["status"] == "dismissed" and status in ("wanted", "grabbed", "review", "check"):
                upgrades.set_candidate(_db, i, status=status)
                restored += 1
        return {"ok": True, "restored": restored}
    if body.action == "wishlist":
        previous, errors = {}, {}
        for i in ids:
            out = upgrades.to_wishlist(_db, i, _get_provider_client)
            if out.get("error"):
                errors[str(i)] = out["error"]
            else:
                previous[str(i)] = {"status": out["status_before"], "rows": out["previous"]}
        return {"ok": True, "changed": len(previous), "previous": previous, "errors": errors}
    if body.action == "unwishlist":
        undone = 0
        for i in ids:
            old = (body.previous or {}).get(str(i)) or {}
            if upgrades.undo_wishlist(_db, i, old.get("rows"), old.get("status")).get("ok"):
                undone += 1
        return {"ok": True, "restored": undone}
    if body.action == "approve":
        # 'check' -> 'wanted': the candidate found by the library check is released for the (automatic) upgrade search
        done = 0
        for i in ids:
            cand = upgrades.get_candidate(_db, i)
            if cand and cand["status"] == "check":
                upgrades.set_candidate(_db, i, status="wanted")
                done += 1
        return {"ok": True, "changed": done}
    if body.action == "profile":
        pid = body.profile_id or None
        if pid is not None and quality_profile_repo.get_one(_db, pid) is None:
            raise HTTPException(400, "unknown quality profile")
        for i in ids:
            upgrades.set_candidate(_db, i, quality_profile_id=pid)
        return {"ok": True, "changed": len(ids), "profile_id": pid}
    if body.action == "search":
        if len(ids) > BULK_SEARCH_MAX:
            raise HTTPException(400, f"at most {BULK_SEARCH_MAX} searches at a time (each asks the indexers); select fewer")
        results = []
        for i in ids:
            out = _upgrade_search(i, dry_run=False)
            results.append({"id": i, "grab": bool((out or {}).get("grab")), "result": (out or {}).get("result"), "error": (out or {}).get("error")})
        return {"ok": True, "results": results, "grabbed": sum(1 for r in results if r["grab"])}
    raise HTTPException(400, "unknown action")


# --- Duration mismatch (v0.209.0, duration_check.py) ---

@router.post("/duration-check/run")
def duration_check_run(force: bool = False):
    return _duration_job.start(force)


@router.get("/duration-check/status")
def duration_check_status():
    return {"job": _duration_job.status, **duration_check.summary(_db)}


@router.get("/duration-check/findings")
def duration_check_findings(threshold: float = 5.0, direction: str = "", ignored: bool = False, groups: str = "exclude"):
    if direction not in ("", "shorter", "longer"):
        raise HTTPException(400, "direction must be '', 'shorter' or 'longer'")
    if groups not in ("exclude", "only"):
        raise HTTPException(400, "groups must be 'exclude' or 'only'")
    rows = duration_check.list_findings(_db, threshold, direction, include_ignored=ignored, groups=groups)
    # Which of them are already on the way (an upgrade candidate of this file is wanted / grabbed).
    with _db.connect() as conn:
        busy = {(r["scene_id"]): r["status"] for r in conn.execute(
            "SELECT scene_id, status FROM upgrade_candidate WHERE reason IN ('duration', 'readd') AND status IN ('wanted', 'grabbed', 'review')")}
    for r in rows:
        r["upgrade_status"] = busy.get(r["scene_id"])
    return {"findings": rows, "threshold": threshold}


@router.post("/duration-check/{scene_id}/ignore")
def duration_check_ignore(scene_id: str, restore: bool = False):
    if not duration_check.get_row(_db, scene_id):
        raise HTTPException(404, "scene not in the duration check")
    duration_check.set_status(_db, scene_id, "checked" if restore else "ignored")
    return {"ok": True}


@router.post("/duration-check/{scene_id}/readd")
def duration_check_readd(scene_id: str, search: bool = True):
    row = duration_check.get_row(_db, scene_id)
    if not row:
        raise HTTPException(404, "scene not in the duration check")
    return _readd(scene_id, "duration", row.get("provider_sec"), search)


# --- Organize the library: rename / move (2026-09-28, library_organize.py) ---

@router.post("/renamer-override")
def renamer_override(body: dict):
    """The tick box of the safety check (v0.338.0): "on" stores the renamers that are enabled right now as confirmed (permanent, until revoked), anything
    else revokes it. Bound to the plugin ids: a renamer enabled later warns again."""
    import datetime
    from routers.settings import set_setting_value
    importer = _importer()
    put = lambda key, value: set_setting_value(importer.db, key, value)  # noqa: E731
    if body.get("on"):
        stored = renamer_check.confirm_override(importer.stash, put, datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
        history.event("info", "settings", "Renamer override confirmed for: " + (", ".join(stored.get("ids") or []) or "(no other renamer is enabled)"))
    else:
        renamer_check.revoke_override(put)
        history.event("info", "settings", "Renamer override revoked")
    return {"ok": True, "override": renamer_check.override_of(importer.setting)}


@router.get("/sanity")
def sanity():
    """The safety check for the moving/renaming functions (renamer_check.py): other renaming plugins in Stash, target folders inside a Stash
    library, formats that give every scene one name, Whisparr scope, files moved again. Read-only."""
    importer = _importer()
    return renamer_check.sanity(importer.stash, importer.setting, importer.db)


@router.get("/organize/studios")
def organize_studios(refresh: bool = False):
    import library_organize
    data = _organizer().overview(refresh=refresh)
    at = library_organize.stored_checked_at(_db)
    return {"studios": data, "verified": at is not None, "at": at}


@router.post("/organize/studios/recount")
def organize_recount():
    """Starts the background Recount: every studio with local candidates gets its real plan; only studios with something to do stay (v0.240.17)."""
    return _organizer().start_recount()


@router.get("/organize/studios/recount-status")
def organize_recount_status():
    return _organizer().recount_status()


@router.get("/organize/plan")
def organize_plan(studio_id: str, fresh: bool = False):
    """The studio's stored plan (instant), or a new one with fresh=true / when none is stored (v0.240.27)."""
    return _organizer().plan_for_studio(studio_id, fresh=fresh)


@router.get("/organize/shared")
def organize_shared(status: str = "open"):
    """Files registered at several provider scenes that the length could not settle (shared_fingerprint.py): the list, counts, the last scan."""
    return _organizer().shared_overview(status if status in ("open", "kept", "retagged", "dismissed", "resolved") else "open")


@router.post("/organize/shared/scan")
def organize_shared_scan():
    return _organizer().start_shared_scan()


@router.post("/organize/shared/{scene_id}/use")
def organize_shared_use(scene_id: str, body: dict):
    row = shared_fingerprint.get(_db, scene_id)
    result = _importer().shared_use(scene_id, body.get("candidate_id") or "")
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    result["organized"] = _organize_after_use(scene_id, (row or {}).get("file_path") or "")
    return result


def _organize_after_use(scene_id, path):
    """Renames / moves the file to the scene it has just been given. Only for a file of the library folder scenes/: a film file keeps its place. None
    when nothing was tried; a failure is told in the result, the new tag stays."""
    if _organize_scene is None or not path.startswith(_organizer()._root() + "/scenes/"):
        return None
    try:
        return _organize_scene(scene_id)
    except Exception as e:  # noqa: BLE001
        logger.exception("shared fingerprint: scene %s could not be renamed", scene_id)
        return {"done": [], "failed": [{"reason": f"{type(e).__name__}: {e}"}]}


@router.get("/organize/shared/{scene_id}/candidates")
def organize_shared_candidates(scene_id: str):
    result = _organizer().shared_candidates(scene_id)
    if result.get("error"):
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.post("/organize/shared/{scene_id}/keep")
def organize_shared_keep(scene_id: str):
    """The scene's tag is right although the file is registered at other scenes too: it is not listed again (and Organize trusts it)."""
    row = shared_fingerprint.get(_db, scene_id)
    if row is None:
        raise HTTPException(status_code=404, detail="this scene is not on the list")
    scene = _get_stash_client().scene_for_fingerprint_check(scene_id)  # the tag it carries NOW (it may have been changed since the row was made)
    endpoint = _organizer().endpoint_of(row["provider"])
    tag = next((x["stash_id"] for x in (scene or {}).get("stash_ids") or [] if x["endpoint"] == endpoint), row["tag_id"])
    return {"changed": shared_fingerprint.set_status(_db, scene_id, "kept", tag_id=tag)}


@router.post("/organize/shared/keep-safe")
def organize_shared_keep_safe(body: dict | None = None):
    """"Confirm the harmless ones": open rows where the length fits the tag, all other fitting scenes are at the SAME studio, the file already sits in
    that studio's folder and the scene carries the tag's title (shared_fingerprint.is_harmless). `dry` only counts. The tag and the file path are read
    from Stash again first, so a scene changed since the scan is left alone."""
    dry = bool((body or {}).get("dry"))
    candidates = [r for r in shared_fingerprint.rows(_db) if shared_fingerprint.is_harmless(r)]
    stash = _get_stash_client()
    organizer = _organizer()
    safe = []
    for i in range(0, len(candidates), 50):
        chunk = candidates[i:i + 50]
        data = stash._graphql("query($ids: [Int!]) { findScenes(scene_ids: $ids, filter: {per_page: -1}) { scenes { id stash_ids { endpoint stash_id } files { path } } } }",
                              {"ids": [int(r["scene_id"]) for r in chunk]})["findScenes"]["scenes"]
        now = {str(s["id"]): s for s in data}
        for r in chunk:
            s = now.get(str(r["scene_id"]))
            endpoint = organizer.endpoint_of(r["provider"])
            tag = next((x["stash_id"] for x in (s or {}).get("stash_ids") or [] if x["endpoint"] == endpoint), None)
            if s and tag == r["tag_id"] and any(f["path"] == r["file_path"] for f in s["files"]):
                safe.append(r)
    if not dry:
        for r in safe:
            shared_fingerprint.set_status(_db, r["scene_id"], "kept", note="confirmed in bulk (harmless)", tag_id=r["tag_id"])
    return {"count": len(safe), "of_open": len(shared_fingerprint.rows(_db)) + (0 if dry else len(safe)), "dry": dry}


@router.post("/organize/shared/{scene_id}/dismiss")
def organize_shared_dismiss(scene_id: str):
    return {"changed": shared_fingerprint.set_status(_db, scene_id, "dismissed")}


# --- Coupled studios (v0.321.0, studio_coupling.py) ---

@router.get("/organize/coupling")
def coupling_overview():
    return studio_coupling.overview(_db, _get_stash_client())


@router.post("/organize/coupling/link")
def coupling_link(body: dict):
    result = studio_coupling.link(_db, body.get("a_id"), body.get("a_name"), body.get("b_id"), body.get("b_name"))
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.post("/organize/coupling/unlink")
def coupling_unlink(body: dict):
    return studio_coupling.unlink(_db, body.get("a_id"), body.get("b_id"))


@router.post("/organize/coupling/refuse")
def coupling_refuse(body: dict):
    return studio_coupling.refuse(_db, body.get("scene_id"))


@router.post("/organize/coupling/check")
def coupling_check():
    client = _get_stashdb_client()
    if client is None:
        raise HTTPException(status_code=400, detail="StashDB is not configured")
    return studio_coupling.start(_db, _get_stash_client(), client)


@router.post("/organize/apply")
def organize_apply(body: dict):
    kinds = [k for k in (body.get("kinds") or ["rename", "move"]) if k in ("rename", "move", "check")]
    return _organizer().apply(body.get("studio_id"), body.get("file_ids") or [], kinds=kinds, force=bool(body.get("force")))


@router.post("/organize/check-file")
def organize_check_file(body: dict):
    """"Check" on a plan row that waits for a fingerprint check (v0.240.15): asks StashDB what the scene's file is, like the Fingerprint check page does,
    and only reports (nothing is written)."""
    scene_id = str(body.get("scene_id") or "")
    stash = _get_stash_client()
    scene = stash.scene_for_fingerprint_check(scene_id) if scene_id else None
    if scene is None:
        raise HTTPException(status_code=404, detail="Stash has no scene with this id any more")
    # The provider whose id the scene carries (StashDB first); a scene without any of the set-up providers' ids is looked up at the first one set up.
    rows = _fingerprint_providers()
    ids = {sid["endpoint"] for sid in scene["stash_ids"]}
    row = next((r for r in rows if r["endpoint"] in ids), rows[0] if rows else None)
    if row is None:
        return {"result": "unverifiable", "message": "No metadata provider is set up (Settings > Connections)."}
    lookup, row = _resolve_provider(row["key"])
    name = row["name"]
    matches, mismatches, ambiguous, unverifiable = library_check.find_library_mismatches(
        lookup, [scene], row["endpoint"], delay=0, provider_name=name, judge=shared_fingerprint.make_judge(_db, lookup, row["key"]))
    if matches:
        return {"result": "match", "message": f"{name} has this file's fingerprints on the scene it is tagged with -- the tag is right. Press \"Check again\" to plan it."}
    if mismatches:
        names = ", ".join(c.get("title") or c["id"] for c in mismatches[0]["found_as"])
        return {"result": "mismatch", "message": f"{name} identifies the file as another scene: {names}. The tag looks wrong -- fix it on the Fingerprint check page."}
    if ambiguous:
        return {"result": "ambiguous", "message": (ambiguous[0].get("reason") + ". " if ambiguous[0].get("reason") else "") + f"{name} lists {len(ambiguous[0]['found_as'])} scenes for this file: "
                + ", ".join(c.get("title") or c["id"] for c in ambiguous[0]["found_as"])}
    reason = unverifiable[0]["reason"] if unverifiable else "unknown"
    return {"result": "unverifiable", "message": f"{name} cannot tell: {reason}."}


@router.get("/organize/movies/plan")
def organize_movies_plan():
    """Existing films (Stash groups in the movie folders) against the movie folder/file templates. Read-only."""
    return _organizer().movies_plan()


@router.post("/organize/movies/apply")
def organize_movies_apply(body: dict):
    kinds = [k for k in (body.get("kinds") or ["rename", "move"]) if k in ("rename", "move")]
    return _organizer().movies_apply(body.get("file_ids") or [], kinds=kinds, force=bool(body.get("force")))


# --- Folder import: the source folders of the setting import_sources (2026-09-29, library_import.py) ---

def _saved_key(root):
    return f"import_analysis:{root.rstrip('/')}"


def _save_analysis(root, r, at):
    """The analysis of one source folder is kept in the database until a new one replaces it (v0.270.5; before: one slot in the browser)."""
    with _db.connect() as conn:
        conn.execute("INSERT INTO maintenance_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     (_saved_key(root), json.dumps({"at": at, "r": r})))


@router.get("/import/sources")
def import_sources():
    sources = _importer().sources()
    with _db.connect() as conn:
        for src in sources:
            row = conn.execute("SELECT json_extract(value, '$.at') AS at FROM maintenance_state WHERE key = ?", (_saved_key(src["root"]),)).fetchone()
            src["saved_at"] = row["at"] if row else None
    return {"sources": sources}


def _prune_saved(root, saved):
    """Rows of a kept analysis that are done are taken out (v0.270.9): the scene is gone from Stash, its file lies elsewhere now (imported,
    parked, moved) or it was sent to Review. What is left is unchanged; nothing is analysed. Returns the number removed."""
    importer = _importer()
    current = {str(s["id"]): s for s in importer._scenes_in(root.rstrip("/"))}
    items = saved["r"].get("items") or []
    keep = []
    for i in items:
        s = current.get(str(i["scene_id"]))
        if s is None or s["files"][0]["path"] != i.get("path") or importer._waits_in_review(s):
            continue
        keep.append(i)
    gone = len(items) - len(keep)
    saved["r"]["waiting"] = [importer.waiting_row(s) for s in current.values() if importer._waits_in_review(s)]  # as they are now
    if gone:
        counts = {}
        for i in keep:
            counts[i["kind"]] = counts.get(i["kind"], 0) + 1
        saved["r"]["items"], saved["r"]["counts"] = keep, counts
        _save_analysis(root, saved["r"], saved.get("at"))
    return gone


@router.get("/import/saved")
def import_saved(root: str):
    if root.rstrip("/") not in _importer().roots():
        raise HTTPException(status_code=400, detail="not an import source")
    with _db.connect() as conn:
        row = conn.execute("SELECT value FROM maintenance_state WHERE key = ?", (_saved_key(root),)).fetchone()
    saved = json.loads(row["value"]) if row else None
    removed = _prune_saved(root, saved) if saved else 0
    if saved:
        _add_scene_fields((saved["r"].get("items") or []) + (saved["r"].get("waiting") or []))
    return {"saved": saved, "removed": removed}


@router.get("/import/group-files")
def import_group_files(group_id: str, scene_id: str):
    return _importer().group_files(group_id, scene_id)


@router.post("/import/reanalyse")
def import_reanalyse(body: dict):
    """Only these scenes are analysed again (a Group was made for one of them); their rows replace the old ones in the kept analysis."""
    importer = _importer()
    root = (body.get("root") or "").rstrip("/")
    if root not in importer.roots():
        raise HTTPException(status_code=400, detail="not an import source")
    res = importer.reanalyse(root, body.get("scene_ids") or [])
    with _db.connect() as conn:
        row = conn.execute("SELECT value FROM maintenance_state WHERE key = ?", (_saved_key(root),)).fetchone()
    if row:
        saved = json.loads(row["value"])
        ids = set(res["scene_ids"])
        saved["r"]["items"] = [i for i in saved["r"].get("items", []) if str(i["scene_id"]) not in ids] + res["items"]
        counts = {}
        for i in saved["r"]["items"]:
            counts[i["kind"]] = counts.get(i["kind"], 0) + 1
        saved["r"]["counts"] = counts
        _save_analysis(root, saved["r"], saved.get("at"))
    _add_scene_fields(res["items"])
    return res


@router.post("/import/saved")
def import_saved_put(body: dict):
    """The page changed the analysis it shows (rows left after an import, "Wrong match"): the kept copy follows."""
    root = (body.get("root") or "").rstrip("/")
    if root not in _importer().roots() or not isinstance(body.get("r"), dict):
        raise HTTPException(status_code=400, detail="not an import source / no analysis")
    _save_analysis(root, body["r"], body.get("at"))
    return {"ok": True}


@router.post("/import/discard")
def import_discard(body: dict):
    importer = _importer()
    root = (body.get("root") or "").rstrip("/")
    if root not in importer.roots():
        raise HTTPException(status_code=400, detail="not an import source")
    return importer.discard_file(root, body.get("scene_id"), force=bool(body.get("force")))


@router.post("/import/saved/forget")
def import_saved_forget(body: dict):
    with _db.connect() as conn:
        conn.execute("DELETE FROM maintenance_state WHERE key = ?", (_saved_key(body.get("root") or ""),))
    return {"ok": True}


@router.post("/import/analyse")
def import_analyse_post(body: dict):
    """The same as the GET, for a folder choice too long for a URL."""
    folders = body.get("folders")
    return import_analyse(body.get("root") or "", None if folders is None else json.dumps(folders))


@router.get("/import/analyse")
def import_analyse(root: str, folders: str | None = None):
    """`folders` = JSON list of folders relative to the source, all levels ("" = files directly in the source); left out = everything."""
    importer = _importer()
    if root.rstrip("/") not in importer.roots():
        raise HTTPException(status_code=400, detail="not an import source")
    try:
        chosen = None if folders is None else [str(f) for f in json.loads(folders)]
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="folders must be a JSON list")
    result = importer.analyse(root, chosen)
    result["scope"] = None if chosen is None else sorted(set(chosen))  # what THIS run looked at: the page shows these rows
    if chosen is not None:  # a part of the source: the rows of the other folders stay from the kept analysis, these are replaced
        with _db.connect() as conn:
            row = conn.execute("SELECT value FROM maintenance_state WHERE key = ?", (_saved_key(root),)).fetchone()
        old = json.loads(row["value"])["r"] if row else None
        if old:
            mine = set(chosen)
            def folder(item):
                rel = item["path"][len(root.rstrip("/")) + 1:]
                return rel.rsplit("/", 1)[0] if "/" in rel else ""
            result["items"] = sorted([i for i in old.get("items", []) if folder(i) not in mine] + result["items"],
                                     key=lambda x: ({"ready": 0, "movie": 1, "identify": 2, "review": 3, "unknown": 4}.get(x["kind"], 5), x["path"].lower()))
            counts = {}
            for i in result["items"]:
                counts[i["kind"]] = counts.get(i["kind"], 0) + 1
            result["counts"] = counts
            result["folders"] = sorted(set(old.get("folders") or []) | mine) if old.get("folders") is not None else None
    result["saved_at"] = int(time.time() * 1000)
    _save_analysis(root, result, result["saved_at"])
    _add_scene_fields(result["items"] + (result.get("waiting") or []))  # for the list's filters; read fresh each time, not kept
    return result


@router.post("/import/apply")
def import_apply(body: dict):
    importer = _importer()
    root = (body.get("root") or "").rstrip("/")
    if root not in importer.roots():
        raise HTTPException(status_code=400, detail="not an import source")
    return importer.apply(root, body.get("scene_ids") or [], picks=body.get("picks") or {}, force=bool(body.get("force")), trust=body.get("trust") or [])


def _keep_unorganized_list_current(importer, scene_id):
    """The hook fires for EVERY update of a scene, so the kept list of Maintenance > Not organized follows what is done in Stash
    itself (v0.249.3): a scene now Organized leaves it, a scene with an id that is not Organized (any more) makes it new at the next reading."""
    try:
        sc = importer._scene_by_id(scene_id)
        if sc is None:
            return
        if sc.get("organized"):
            kept_lists.update(_db, scene_compare.UNORGANIZED_LIST, lambda rows: [r for r in rows if str(r["id"]) != str(scene_id)])
        elif sc.get("stash_ids"):
            kept_lists.invalidate(_db, scene_compare.UNORGANIZED_LIST)
        _slow_counts["at"] = 0.0
    except Exception:
        logger.info("organized hook: could not update the kept list", exc_info=True)


@router.post("/import/resolve")
def import_resolve(body: dict):
    """A file of a scene you already have (v0.268.0): {root, scene_id, action: keep | replace}."""
    importer = _importer()
    root = (body.get("root") or "").rstrip("/")
    if root not in importer.roots():
        raise HTTPException(status_code=400, detail="not an import source")
    if body.get("scene_id") is None or body.get("action") not in ("keep", "replace"):
        raise HTTPException(status_code=400, detail="scene_id and action (keep | replace) are required")
    return importer.resolve_held(root, body["scene_id"], body["action"], force=bool(body.get("force")))


@router.post("/import/reject")
def import_reject(body: dict):
    """"Wrong match" on Import folder (v0.267.0): {scene_id, provider, provider_id, undo}. Changes nothing in Stash."""
    if body.get("scene_id") is None or (not body.get("undo") and not (body.get("provider") and body.get("provider_id"))):
        raise HTTPException(status_code=400, detail="scene_id, provider and provider_id are required")
    return _importer().reject(body["scene_id"], body.get("provider"), body.get("provider_id"), undo=bool(body.get("undo")))


@router.post("/import/organized-hook")
def import_organized_hook(body: dict):
    """The plugin's Scene.Update.Post hook calls this when a scene was marked Organized in Stash (v0.191.0): what happens is decided by the
    setting organized_hook (off / preview / on), see library_import.Importer.organized_scene()."""
    importer = _importer()
    scene_id = body.get("scene_id")
    if scene_id is None:
        raise HTTPException(status_code=400, detail="scene_id is required")
    _keep_unorganized_list_current(importer, scene_id)
    return importer.organized_scene(scene_id, (importer.setting("organized_hook") or "off").strip())


@router.get("/import/add-check")
def import_add_check(path: str):
    """Dry run of "add this folder as an import source" (v0.226.0): problems, video count, whether Stash gets a new library path."""
    return _importer().add_check(path)


@router.post("/import/add")
def import_add(body: dict):
    if body.get("confirm") is not True:
        raise HTTPException(status_code=400, detail="confirm=true required")
    importer = _importer()
    return importer.add_source(body.get("path") or "", importer.backup_dir)


@router.post("/import/remove")
def import_remove(body: dict):
    return _importer().remove_source(body.get("root") or "")


@router.get("/import/finish-check")
def import_finish_check(root: str):
    return _importer().finish_check(root)


@router.post("/import/finish")
def import_finish(body: dict):
    importer = _importer()
    root = (body.get("root") or "").rstrip("/")
    if root not in importer.roots():
        raise HTTPException(status_code=400, detail="not an import source")
    if body.get("confirm") is not True:
        raise HTTPException(status_code=400, detail="confirm=true required")
    return importer.finish_source(root, importer.backup_dir)


# --- Movies & groups lists (2026-09-29, library_movies.py) ---

@router.get("/movies/no-group")
def movies_no_group(refresh: bool = False):
    folders, at = kept_lists.get(_db, "movies_no_group4", lambda: _movies().videos_without_group(), refresh)
    listed, dismissed = group_compare.split_dismissed(_db, folders)
    return {"folders": listed, "dismissed": dismissed, "kept_at": at}


@router.post("/movies/single-scene/preview")
def movies_single_scene_preview(body: dict):
    """"Single scene" on "Videos without a group": where the files would go, or why not (up to 50 per call). Changes nothing."""
    return _importer().single_scene_plans((body.get("scene_ids") or [])[:50])


@router.post("/movies/single-scene")
def movies_single_scene(body: dict):
    """Moves up to 20 of them into their studio's folder and marks them Organized; they leave the lists."""
    result = _importer().single_scenes((body.get("scene_ids") or [])[:20])
    if result.get("error"):
        return result
    done = set(result["done"])
    if done:
        left = lambda rows: [x for x in ({**f, "videos": [v for v in f["videos"] if str(v["scene_id"]) not in done]} for f in rows) if x["videos"]]  # noqa: E731
        kept_lists.update(_db, "movies_no_group4", left)
        kept_lists.update(_db, scene_compare.UNORGANIZED_LIST, lambda rows: [r for r in rows if str(r["id"]) not in done])
        _slow_counts["at"] = 0.0
    return result


@router.post("/movies/no-group/dismiss")
def movies_no_group_dismiss(body: dict):
    """"Dismiss" (no film) for one or many entries of "Videos without a group"; undo=true takes it back."""
    changed = group_compare.dismiss_folders(_db, [str(k) for k in (body.get("keys") or [])][:BULK_FINDINGS_MAX], bool(body.get("undo")))
    _slow_counts["at"] = 0.0  # the badge of the side menu counts again
    return {"ok": True, "changed": len(changed), "previous": [{"key": k} for k in changed]}


@router.post("/movies/create-group")
def movies_create_group(body: dict):
    try:
        if body.get("tpdb_scene_id"):  # the Group is made from the file's own ThePornDB scene entry (it stands for the whole film)
            client = _get_provider_client("theporndb") if _get_provider_client else None
            if client is None:
                raise HTTPException(status_code=400, detail="ThePornDB is not configured")
            sid = str(body["tpdb_scene_id"])
            detail = client.get_scene_detail(sid)
            if not detail or not detail.get("title"):
                raise HTTPException(status_code=404, detail="ThePornDB does not know this scene")
            ids = [str(i) for i in body.get("scene_ids") or []]
            if not ids:
                raise ValueError("at least one scene is required")
            movies = _movies()
            seconds = (client.scene_durations([sid]) or {}).get(sid)
            res = movies.create_from_tpdb_scene(detail, sid, seconds, ids, movies.local_studio_index())
            history.add("info", "history", "movies", f"Group {res['name']!r} created from the ThePornDB entry {sid} ({len(ids)} scene(s))",
                        details={"group": res["group_id"], "tpdb_scene": sid, "scenes": ids})
            kept_lists.invalidate(_db, *kept_lists.MOVIE_LISTS)
            return {"group_id": res["group_id"], "title": res["name"], "scenes": len(ids), "notes": res["notes"]}
        if body.get("tpdb_id"):  # the Group is made from the chosen ThePornDB movie (Import folder, "Make a movie from the ThePornDB entry")
            client = _get_provider_client("theporndb") if _get_provider_client else None
            if client is None:
                raise HTTPException(status_code=400, detail="ThePornDB is not configured")
            movie = client._get(f"/movies/{body['tpdb_id']}").json().get("data")
            if not movie:
                raise HTTPException(status_code=404, detail="ThePornDB does not know this movie")
            ids = [str(i) for i in body.get("scene_ids") or []]
            if not ids:
                raise ValueError("at least one scene is required")
            movies = _movies()
            res = movies.create_from_tpdb(movie, ids, movies.local_studio_index())
            history.add("info", "history", "movies", f"Group {res['name']!r} created from ThePornDB movie {movie.get('title')!r} ({len(ids)} scene(s))",
                        details={"group": res["group_id"], "tpdb": body["tpdb_id"], "scenes": ids})
            kept_lists.invalidate(_db, *kept_lists.MOVIE_LISTS)
            return {"group_id": res["group_id"], "title": res["name"], "scenes": len(ids), "notes": res["notes"]}
        result = _movies().create_group(body.get("title"), body.get("scene_ids") or [], group_id=body.get("group_id"),
                                        scrape_url=body.get("scrape_url"))
        if result.get("page"):
            library_movies.confirm_group(_db, result["group_id"], result["page"])
        kept_lists.invalidate(_db, *kept_lists.MOVIE_LISTS)  # the video has a group now, a group has a scene
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/movies/tpdb-search")
def movies_tpdb_search(body: dict):
    """ThePornDB movie search for a Group that still lacks the link ("Complete this group")."""
    client = _get_provider_client("theporndb") if _get_provider_client else None
    if client is None:
        raise HTTPException(status_code=400, detail="ThePornDB is not configured")
    q = (body.get("q") or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="q is required")
    try:
        return {"query": q, "results": _movies().tpdb_search(client, q, body.get("minutes"))}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"ThePornDB did not answer: {type(e).__name__}: {str(e)[:200]}")


@router.post("/movies/link-tpdb")
def movies_link_tpdb(body: dict):
    """The chosen ThePornDB movie becomes the Group's link; empty fields of the Group are filled (library_movies.link_group_to_tpdb)."""
    client = _get_provider_client("theporndb") if _get_provider_client else None
    if client is None:
        raise HTTPException(status_code=400, detail="ThePornDB is not configured")
    if body.get("tpdb_scene_id") and body.get("group_id"):  # the file's own ThePornDB scene entry is the film (v0.270.10)
        sid = str(body["tpdb_scene_id"])
        detail = client.get_scene_detail(sid)
        if not detail or not detail.get("title"):
            raise HTTPException(status_code=404, detail="ThePornDB does not know this scene")
        try:
            res = _movies().link_group_to_tpdb_scene(body["group_id"], detail, sid, (client.scene_durations([sid]) or {}).get(sid))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        history.add("info", "history", "movies", f"Group {res['name']!r} linked to the ThePornDB entry {detail.get('title')!r}"
                    + (f" (filled: {', '.join(res['filled'])})" if res["filled"] else ""), details={"group": res["group_id"], "tpdb_scene": sid})
        kept_lists.invalidate(_db, *kept_lists.MOVIE_LISTS)
        return res
    if not body.get("group_id") or not body.get("tpdb_id"):
        raise HTTPException(status_code=400, detail="group_id and tpdb_id are required")
    movie = client._get(f"/movies/{body['tpdb_id']}").json().get("data")
    if not movie:
        raise HTTPException(status_code=404, detail="ThePornDB does not know this movie")
    try:
        res = _movies().link_group_to_tpdb(movie, body["group_id"])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    history.add("info", "history", "movies", f"Group {res['name']!r} linked to ThePornDB movie {movie.get('title')!r}"
                + (f" (filled: {', '.join(res['filled'])})" if res["filled"] else ""), details={"group": res["group_id"], "tpdb": body["tpdb_id"]})
    return res


@router.get("/movies/compare-groups")
def movies_compare_groups(refresh: bool = False):
    """Film folders without a group next to the empty groups they may belong to (suggestions only, group_compare.py). The two lists it is made
    from are the kept ones of Movies & groups (v0.241.7); the pairing itself is quick and always uses the current "Not this" choices."""
    m = _movies()
    folders, at1 = kept_lists.get(_db, "movies_no_group4", lambda: m.videos_without_group(), refresh)
    groups, at2 = kept_lists.get(_db, "movies_groups_empty2", lambda: m.groups_without_files(), refresh)
    folders = group_compare.split_dismissed(_db, folders)[0]
    return {**group_compare.build(_db, folders, groups), "kept_at": min(at1, at2)}


@router.post("/movies/compare-groups/ignore")
def movies_compare_groups_ignore(body: dict):
    """"Not this" for one suggested pair (undo=true takes it back)."""
    key, gid = body.get("folder_key"), body.get("group_id")
    if not key or not gid:
        raise HTTPException(status_code=400, detail="folder_key and group_id are required")
    group_compare.set_ignored(_db, key, gid, not body.get("undo"))
    return {"ok": True}


@router.get("/movies/group-sources")
def movies_group_sources():
    """The title-search sources and the installed Stash group scrapers (which page addresses work)."""
    return _movies().group_sources()


@router.get("/movies/group-pages/{group_id}")
def movies_group_pages(group_id: int):
    """The links of a group that a group scraper reads, and what the group lacks ("Complete this group")."""
    try:
        return _movies().group_pages(group_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/movies/complete-group")
def movies_complete_group(body: dict):
    """The chosen page fills the empty fields of the group, becomes one of its links and confirms the movie for the import."""
    if not body.get("group_id") or not body.get("url"):
        raise HTTPException(status_code=400, detail="group_id and url are required")
    try:
        res = _movies().complete_group_from_page(body["group_id"], body["url"])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    library_movies.confirm_group(_db, res["group_id"], res["link"])
    history.add("info", "history", "movies", f"Group {res['name']!r} completed from the page of {res['page_title']!r}"
                + (f" (filled: {', '.join(res['filled'])})" if res["filled"] else ""), details={"group": res["group_id"], "url": res["link"]})
    kept_lists.invalidate(_db, *kept_lists.MOVIE_LISTS)
    return res


@router.get("/movies/group-search")
def movies_group_search(source: str, q: str):
    """Title search at one source (Stash's group scrapers only read a page): [{id, title, url, image, type}]."""
    try:
        return {"results": _movies().group_search(source, q)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"search failed: {e}")


@router.get("/movies/performers-empty")
def movies_performers_empty():
    return {"performers": _movies().performers_without_scenes()}


@router.post("/movies/performers/{performer_id}/unwatch")
def movies_performer_unwatch(performer_id: str):
    """Takes a performer off the watchlist (the tag, or the Favorite flag, by Settings > watchlist source). The performer stays in Stash."""
    import watchlist_source
    try:
        watchlist_source.set_watched(_db, _get_stash_client(), "performer", performer_id, False)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"{type(e).__name__}: {e}")
    return {"ok": True}


@router.post("/movies/performers/{performer_id}/delete")
def movies_performer_delete(performer_id: str):
    """Deletes a performer that has no scene from Stash (re-checked here; the next watchlist sync drops it from the watchlist)."""
    try:
        result = _movies().delete_empty_performer(performer_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"{type(e).__name__}: {e}")
    history.event("info", "maintenance", f"Performer \"{result['name']}\" (no scenes) deleted from Stash", details={"performer": performer_id})
    return result


_slow_counts = {"at": 0.0, "data": {}}


@router.get("/slow-counts")
def slow_counts():
    """Badge numbers of the Maintenance side menu that need Stash (v0.239.1): Performers without scenes (the ones NOT on the watchlist), Unidentified
    scenes, Compare groups (open suggestions), Movies & groups (videos without a group). Kept for a minute; a number that cannot be read is left out (no badge)."""
    import routers.compare as compare_router
    if time.time() - _slow_counts["at"] < 60:
        return _slow_counts["data"]
    out = {}
    for key, count in (
        ("performers", lambda: len([p for p in _movies().performers_without_scenes() if not p["on_watchlist"]])),
        ("unidentified", lambda: sum(1 for s in compare_router._compare().unidentified_list()["scenes"] if not s.get("has"))),
        # Movies & groups: the videos in the movie folders that are in no group yet (v0.241.8), from the kept list of that page. (Compare groups is
        # a tab of that page since v0.242.0; its number is in the tab.)
        ("movies", lambda: len(group_compare.split_dismissed(_db, kept_lists.get(_db, "movies_no_group4", lambda: _movies().videos_without_group())[0])[0])),
        # Not organized (v0.248.0; since v0.299.0 without the untitled scenes that have no id -- those are on Unidentified scenes only)
        ("untitled", lambda: len(kept_lists.get(_db, scene_compare.UNORGANIZED_LIST, lambda: compare_router._compare().unorganized_list()["scenes"])[0])),
    ):
        try:
            out[key] = count()
        except Exception:
            logger.info("slow badge count %s failed", key, exc_info=True)
    _slow_counts.update(at=time.time(), data=out)
    return out


@router.get("/movies/group-namesakes")
def movies_group_namesakes(refresh: bool = False):
    """Empty groups that have a namesake with files (kept like the other lists of the Movies pages)."""
    rows, at = kept_lists.get(_db, "movies_group_namesakes2", lambda: _movies().group_namesakes(), refresh)
    # What the user dismissed ("not the same film") is left out when the answer is given, so the kept list needs no change for it.
    ignored = group_compare.ignored_pairs(_db)
    shown, hidden = [], 0
    for r in rows:
        rest = [n for n in r["namesakes"] if (f"group:{r['group']['id']}", str(n["id"])) not in ignored]
        if rest:
            shown.append({**r, "namesakes": rest})
        else:
            hidden += 1
    return {"namesakes": shown, "kept_at": at, "hidden": hidden}


@router.post("/movies/group-namesakes/dismiss")
def movies_group_namesakes_dismiss(body: dict):
    """"Dismiss": the empty group is NOT the same film as these namesakes (undo=true takes it back)."""
    gid, ids = body.get("group_id"), body.get("namesake_ids") or []
    if not gid or not ids:
        raise HTTPException(status_code=400, detail="group_id and namesake_ids are required")
    for nid in ids:
        group_compare.set_ignored(_db, f"group:{gid}", str(nid), not body.get("undo"))
    return {"ok": True}


@router.post("/movies/groups/{group_id}/delete")
def movies_group_delete(group_id: str):
    try:
        result = _movies().delete_empty_group(group_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Stash refused: {e}")
    kept_lists.invalidate(_db, *kept_lists.MOVIE_LISTS, "movies_group_namesakes2")
    history.event("info", "movies", f"Empty group \"{result['name']}\" deleted from Stash (a namesake with files exists)", details={"group": group_id})
    return result


@router.get("/movies/groups-empty")
def movies_groups_empty(refresh: bool = False):
    groups, at = kept_lists.get(_db, "movies_groups_empty2", lambda: _movies().groups_without_files(), refresh)
    return {"groups": groups, "kept_at": at}


@router.post("/import/suggest")
def import_suggest(body: dict):
    importer = _importer()
    root = (body.get("root") or "").rstrip("/")
    if root not in importer.roots():
        raise HTTPException(status_code=400, detail="not an import source")
    return {"suggestions": importer.suggest(root, body.get("scene_ids") or [])}


# --- File names with "Unknown" as quality (2026-09-28, library_rename.py) ---

@router.get("/unknown-quality")
def unknown_quality():
    return {"items": library_rename.proposals(_db, _get_stash_client())}


# --- Incomplete metadata (v0.338.0, metadata_repair.py): scenes with a provider id whose title is still the file name / no studio / no date ---

@router.get("/incomplete-metadata")
def incomplete_metadata():
    return {"items": metadata_repair.scan(_get_stash_client())}


@router.post("/incomplete-metadata/repair")
def incomplete_metadata_repair(body: dict):
    ids = [str(i) for i in (body.get("scene_ids") or [])][:200]  # bounded: a repair is one provider call per scene
    return metadata_repair.repair(_get_stash_client(), ids)


@router.post("/unknown-quality/apply")
def unknown_quality_apply(body: dict):
    off = file_handling.refusal(_importer().setting)  # v0.339.0: renames files
    if off:
        return off
    return library_rename.apply(_db, _get_stash_client(), _to_local, body.get("paths") or [])


@router.post("/upgrades/{cand_id}/review/accept")
def upgrades_review_accept(cand_id: int):
    """Activity > Needs review (2026-09-28): grab the stored candidate."""
    return upgrades.accept_review(_db, cand_id, _get_provider_client)


@router.post("/upgrades/{cand_id}/review/reject")
def upgrades_review_reject(cand_id: int):
    return upgrades.reject_review(_db, cand_id)


@router.post("/upgrades/{cand_id}/manual-grab")
def upgrades_manual_grab(cand_id: int, body: dict):
    """Grab of a result the user picked from a typed search on Upgrade wanted (the search itself is releases/.../manual-search)."""
    result = upgrades.manual_grab(_db, cand_id, _get_provider_client, body.get("candidate") or {})
    if result.get("error"):
        raise HTTPException(400, result["error"])
    return result


@router.post("/upgrades/{cand_id}/dismiss")
def upgrades_dismiss(cand_id: int):
    cand = upgrades.get_candidate(_db, cand_id)
    upgrades.set_candidate(_db, cand_id, status="dismissed")
    return {"ok": True, "previous": cand["status"] if cand else None}


class RestoreBody(BaseModel):
    status: str


@router.post("/upgrades/{cand_id}/restore")
def upgrades_restore(cand_id: int, body: RestoreBody):
    """Undo of "Dismiss" on Upgrade wanted: back to the status the candidate had before."""
    cand = upgrades.get_candidate(_db, cand_id)
    if not cand or cand["status"] != "dismissed" or body.status not in ("wanted", "grabbed", "review", "check"):
        raise HTTPException(400, "nothing to restore")
    upgrades.set_candidate(_db, cand_id, status=body.status)
    return {"ok": True}


# --- VR check: "VR scene, but the file is 2D" (2026-09-26, vr_check.py) ---

@router.post("/vr-check/run")
def vr_check_run(mode: str = "quick", force: bool = False):
    if mode not in ("quick", "full"):
        raise HTTPException(400, "mode must be 'quick' or 'full'")
    return _vr_job.start(mode, force)


@router.get("/vr-check/status")
def vr_check_status():
    return {"job": _vr_job.status, "last_run": vr_check.last_run(_db)}


def _sidecar_release(finding):
    """The release THIS sidecar downloaded for the finding's scene, if any
    -- only then can "Fix wrong download" blocklist + re-search it. Only for what looks wrong (v0.333.0): StashDB calls the scene VR, or the
    file has none of the scene's fingerprints. A flat file of a flat scene is the right download."""
    if not finding.get("provider_scene_id") or not (finding.get("provider_vr") == 1 or finding.get("phash_match") == 0):
        return None
    with _db.connect() as conn:
        row = conn.execute(
            """SELECT provider, scene_stashdb_id, entity_type, entity_stashdb_id FROM release
               WHERE provider = ? AND scene_stashdb_id = ? AND download_client_id IS NOT NULL
                 AND status IN ('imported', 'import_failed') LIMIT 1""",
            (finding["provider"], finding["provider_scene_id"])).fetchone()
    return dict(row) if row else None


@router.get("/vr-check/findings")
def vr_check_findings(status: str = "pending"):
    if status in ("pending", "dismissed"):
        try:
            vr_check.prune_stale(_db, _get_stash_client())
        except Exception:
            logger.exception("VR check: couldn't prune stale findings")
    if status == "pending":
        try:
            vr_check.refresh_provider_vr(_db, _get_stash_client())
        except Exception:
            logger.exception("VR check: couldn't look up which scenes are VR")
    findings = vr_check.list_findings(_db, status)
    for f in findings:
        f["sidecar_release"] = _sidecar_release(f)
    return {"findings": findings, "plain_2d": vr_check.count_plain_2d(_db) if status == "pending" else 0}


@router.get("/vr-check/findings/{finding_id}/frame")
def vr_check_frame(finding_id: int):
    """A frame from the middle of the flagged file as a data: URL (goes
    through the plugin bridge like every other call, hence JSON)."""
    import base64
    finding = vr_check.get_finding(_db, finding_id)
    if finding is None:
        raise HTTPException(404, "finding not found")
    try:
        jpeg = vr_check.frame_jpeg(_vr_job.to_local_path(finding["file_path"]))
    except Exception as e:
        raise HTTPException(500, f"couldn't read a frame: {e}")
    return {"data_url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}


@router.post("/vr-check/findings/{finding_id}/dismiss")
def vr_check_dismiss(finding_id: int):
    finding = vr_check.get_finding(_db, finding_id)
    vr_check.set_finding_status(_db, finding_id, "dismissed")
    return {"ok": True, "previous": finding["finding_status"] if finding else None}


class VerdictBody(BaseModel):
    verdict: str


@router.post("/vr-check/findings/{finding_id}/verdict")
def vr_check_set_verdict(finding_id: int, body: VerdictBody):
    """The user's own verdict for a file: 2D ('mono'), 'vr_mono' or 'unclear' (v0.105.0). Kept over re-judging/re-analysis of the
    same file. Answers with the previous state for the Undo."""
    if body.verdict not in vr_check.MANUAL_VERDICTS:
        raise HTTPException(400, "verdict must be one of: " + ", ".join(vr_check.MANUAL_VERDICTS))
    before = vr_check.set_verdict(_db, finding_id, body.verdict)
    if before is None:
        raise HTTPException(404, "finding not found")
    return {"ok": True, "previous": before}


class VerdictRestoreBody(BaseModel):
    verdict: str
    manual: bool = False
    finding_status: str = "pending"


@router.post("/vr-check/findings/{finding_id}/verdict-restore")
def vr_check_restore_verdict(finding_id: int, body: VerdictRestoreBody):
    if not vr_check.get_finding(_db, finding_id):
        raise HTTPException(404, "finding not found")
    vr_check.restore_verdict(_db, finding_id, body.verdict, body.manual, body.finding_status)
    return {"ok": True}


@router.post("/vr-check/findings/{finding_id}/restore")
def vr_check_restore(finding_id: int, body: RestoreBody):
    """Undo of "Dismiss" on a VR finding: back to the status it had before."""
    finding = vr_check.get_finding(_db, finding_id)
    if not finding or finding["finding_status"] != "dismissed" or body.status in ("dismissed", "none", ""):
        raise HTTPException(400, "nothing to restore")
    vr_check.set_finding_status(_db, finding_id, body.status)
    return {"ok": True}


@router.post("/vr-check/findings/{finding_id}/fix")
def vr_check_fix(finding_id: int):
    """"Fix wrong download" for a flagged file this sidecar downloaded:
    blocklist the release, move the file to the recycle bin, reset the
    release so it gets searched again (file_importer.fix_wrong_download()
    with the flagged file's own path)."""
    finding = vr_check.get_finding(_db, finding_id)
    if finding is None:
        raise HTTPException(404, "finding not found")
    release = _sidecar_release(finding)
    if release is None:
        raise HTTPException(409, "not a wrong download of this sidecar -- nothing to re-search")
    result = _fix_wrong_download(release["provider"], release["scene_stashdb_id"], release["entity_type"],
                                 release["entity_stashdb_id"], finding["file_path"])
    vr_check.set_finding_status(_db, finding_id, "fixed")
    return result


@router.get("/library-paths")
def library_paths():
    """Stash's own configured top-level library directories -- shown
    as quick-jump shortcuts above the directory browser (see
    /directory-browse below), same starting points Stash's native
    task dialogs offer before you navigate into a subdirectory."""
    return {"paths": _get_stash_client().list_library_paths()}


@router.get("/directory-browse")
def directory_browse(path: str | None = None):
    """Backs the Maintenance page's directory picker -- mirrors Stash's
    own "Select folders" dialog (used by Scan/Clean/Generate's
    "Selective..." buttons) exactly: browse via `directory`, add the
    current path to a selection list client-side (see
    stash_client.browse_directory())."""
    return _get_stash_client().browse_directory(path)


def _fingerprint_providers():
    import metadata_provider_repo
    return fingerprint_provider.available(_get_stash_client(), _get_provider_client, metadata_provider_repo.list_all(_db, enabled_only=True))


def _resolve_provider(key):
    """(lookup client, provider row) for the Fingerprint check; HTTP 400 when that provider is not set up."""
    import metadata_provider_repo
    try:
        return fingerprint_provider.resolve(key, _get_stash_client(), _get_provider_client, metadata_provider_repo.list_all(_db, enabled_only=True))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _run_check(run_id, paths, provider="stashdb"):
    stash_client = _get_stash_client()
    try:
        stashdb_client, prow = _resolve_provider(provider)
        scenes = library_check.list_scenes_in_scope(stash_client, paths, prow["endpoint"])
        import convert
        made_here = convert.converted_paths(_db)  # files the Convert page produced have new hashes (the provider cannot know them): not judged
        scenes = [s for s in scenes if not (s.get("files") and all(f["path"] in made_here for f in s["files"]))]
        own = own_ids.hidden(_db)
        scenes = [s for s in scenes if not any(x["endpoint"] == prow["endpoint"] and (str(s["id"]), x["stash_id"]) in own for x in s.get("stash_ids") or [])]
        library_check_repo.update_run_progress(_db, run_id, 0, len(scenes))
        matches, mismatches, ambiguous, unverifiable = library_check.find_library_mismatches(
            stashdb_client, scenes, prow["endpoint"],
            progress_cb=lambda current, total: library_check_repo.update_run_progress(_db, run_id, current, total),
            provider_name=prow["name"], judge=shared_fingerprint.make_judge(_db, stashdb_client, prow["key"]),
        )
        for m in mismatches:
            library_check_repo.insert_finding(
                _db, run_id, m["id"], m["title"], "mismatch",
                expected_stashdb_id=m["expected_stashdb_id"], candidates=m["found_as"], file_paths=m["paths"],
            )
        for a in ambiguous:
            if a.get("shared"):  # registered at several scenes, the tag among them: the judge put it on "Several matches" -- one list, not two
                continue
            library_check_repo.insert_finding(
                _db, run_id, a["id"], a["title"], "ambiguous",
                expected_stashdb_id=a["expected_stashdb_id"], candidates=a["found_as"], file_paths=a["paths"], reason=a.get("reason"),
            )
        for u in unverifiable:
            library_check_repo.insert_finding(
                _db, run_id, u["id"], u["title"], "unverifiable", reason=u["reason"], file_paths=u["paths"],
            )
        library_check_repo.finish_run(
            _db, run_id, "done",
            match_count=len(matches), mismatch_count=len(mismatches), unverifiable_count=len(unverifiable) + len(ambiguous),
        )
    except Exception as e:
        library_check_repo.finish_run(_db, run_id, "failed", error=str(e))
    finally:
        _check_lock.release()


@router.post("/library-check/run")
def run_now(body: dict | None = None):
    paths = (body or {}).get("paths") or []
    provider = (body or {}).get("provider") or "stashdb"
    _resolve_provider(provider)
    if not _check_lock.acquire(blocking=False):
        return {"skipped": True, "reason": "a library check is already running"}
    run_id = library_check_repo.create_run(_db, paths, provider)
    threading.Thread(target=_run_check, args=(run_id, paths, provider), daemon=True).start()
    return {"run_id": run_id}


@router.get("/library-check/providers")
def library_check_providers():
    """The providers the Fingerprint check can ask (set up in Settings > Connections) and the one used last, which is the default. `batch` false =
    asked one file at a time (ThePornDB): a whole-library run takes long, a single re-check does not."""
    rows = _fingerprint_providers()
    last = (library_check_repo.get_latest_run(_db) or {}).get("provider")
    default = last if any(r["key"] == last for r in rows) else (rows[0]["key"] if rows else None)
    return {"providers": rows, "default": default, "include_own": own_ids.included(_db), "own_count": own_ids.count(_db)}


@router.post("/library-check/own")
def library_check_own(body: dict | None = None):
    """Whether the ids the user assigned by hand are checked and listed as well (own_ids.py)."""
    own_ids.set_included(_db, bool((body or {}).get("include")))
    return {"include_own": own_ids.included(_db)}


@router.get("/library-check/status")
def status():
    run = library_check_repo.get_latest_run(_db)
    if not run:
        return {"phase": "idle"}
    phase = "running" if run["status"] == "running" else run["status"]
    return {
        "phase": phase,
        "run_id": run["id"],
        "provider": run.get("provider") or "stashdb",
        "current": run["current"],
        "total": run["total"],
        "match_count": run["match_count"],
        "mismatch_count": run["mismatch_count"],
        "unverifiable_count": run["unverifiable_count"],
        "error": run["error"],
        "started_at": run["started_at"],
        "finished_at": run["finished_at"],
        "scope_paths": json.loads(run.get("scope_paths") or "[]"),
    }


@router.get("/library-check/findings")
def findings(status: str = "pending", kind: str | None = None):
    rows = library_check_repo.list_findings(_db, status=status, kind=kind)
    _add_scene_fields(rows)
    return {"findings": rows}


def _movie_folder_roots():
    from routers import compare as compare_router
    try:
        return compare_router._compare()._movie_roots()
    except Exception:  # not set up: only the groups tell
        logging.getLogger(__name__).warning("movie folders not read", exc_info=True)
        return []


def _add_scene_fields(rows):
    """What the list works on (v0.309.2): date, studio, description and tags of each finding's scene, and whether it is a movie scene (v0.310.0, as on Not
    organized: it has a group or lies in a movie folder). One request (an alias per id, so a deleted scene answers null); without Stash the list comes
    without them."""
    ids = sorted({str(r["scene_id"]) for r in rows if str(r["scene_id"]).isdigit()})
    if not ids:
        return
    try:
        data = _get_stash_client()._graphql(
            "query {" + " ".join(f's{i}: findScene(id: "{i}") {{ date details studio {{ name }} performers {{ name }} tags {{ name }} groups {{ group {{ name }} }} files {{ path duration }} }}' for i in ids) + " }", {})
    except Exception:
        logging.getLogger(__name__).warning("scene fields of the library check findings not read", exc_info=True)
        return
    roots = _movie_folder_roots()
    for r in rows:
        sc = data.get(f"s{r['scene_id']}") or {}
        groups = [g["group"]["name"] for g in sc.get("groups") or []]
        r.update(groups=groups, movie=bool(groups) or scene_compare._in_folders(sc.get("files"), roots),
                 seconds=next((f.get("duration") for f in sc.get("files") or []), None))
        r.update(scene_date=sc.get("date"), scene_studio=(sc.get("studio") or {}).get("name"), scene_details=sc.get("details"),
                 scene_tags=", ".join(t["name"] for t in sc.get("tags") or []),
                 scene_performers=", ".join(p["name"] for p in sc.get("performers") or []))


@router.post("/library-check/findings/{finding_id}/apply")
def apply_finding(finding_id: int):
    finding = library_check_repo.get_finding(_db, finding_id)
    if not finding:
        raise HTTPException(status_code=404, detail="finding not found")
    if finding["kind"] != "mismatch":
        raise HTTPException(status_code=400, detail=f"finding is '{finding['kind']}', not an actionable mismatch")
    candidates = finding["candidates"]
    target_id = candidates[0]["id"]
    provider = library_check_repo.provider_of_finding(_db, finding)
    endpoint = None if provider == "stashdb" else _resolve_provider(provider)[1]["endpoint"]
    try:
        result = library_check.apply_fix(_get_stash_client(), finding["scene_id"], target_id, endpoint=endpoint,
                                         keep_other_endpoints=endpoint is not None)
        own_ids.record(_db, finding["scene_id"], target_id, "fingerprint check")
        library_check_repo.set_finding_status(_db, finding_id, "applied", applied_title=result["title"])
        return {"applied": True, "title": result["title"]}
    except Exception as e:
        library_check_repo.set_finding_status(_db, finding_id, "failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


def _finding_provider(finding):
    """(lookup client, provider row, endpoint for Stash calls -- None = StashDB) of the run that made a finding."""
    key = library_check_repo.provider_of_finding(_db, finding)
    lookup, prow = _resolve_provider(key)
    return lookup, prow, None if key == "stashdb" else prow["endpoint"]


@router.get("/library-check/findings/{finding_id}/details")
def finding_details(finding_id: int):
    """What a row shows besides the stored finding (v0.309.0): the scene's studio, date and length, and per candidate its cover, length, cast (v0.325.6), whether the scene carries that id now
    and which other scene has it."""
    finding = library_check_repo.get_finding(_db, finding_id)
    if not finding:
        raise HTTPException(status_code=404, detail="finding not found")
    lookup, prow, endpoint = _finding_provider(finding)
    stash = _get_stash_client()
    sc = stash._graphql("query($id: ID!) { findScene(id: $id) { date studio { name } files { duration } stash_ids { endpoint stash_id } } }",
                        {"id": str(finding["scene_id"])})["findScene"]
    if not sc:
        return {"missing": True, "candidates": []}
    current = next((i["stash_id"] for i in sc["stash_ids"] if i["endpoint"] == prow["endpoint"]), None)
    candidates = []
    for c in finding["candidates"]:
        try:
            d = lookup.get_scene_detail(c["id"]) or {}
        except Exception:  # the row still shows what the run stored
            logging.getLogger(__name__).warning("details of candidate %s not read", c["id"], exc_info=True)
            d = {}
        other = stash.find_scene_by_stashdb_id(c["id"], endpoint)
        candidates.append({"id": c["id"], "title": d.get("title") or c.get("title"), "date": d.get("date") or d.get("release_date") or c.get("date"),
                           "studio": ((d.get("studio") or c.get("studio")) or {}).get("name"),
                           "image_url": d.get("image_url") or next((i.get("url") for i in d.get("images") or []), None),
                           "minutes": round(d["duration"] / 60) if d.get("duration") else None, "current": c["id"] == current,
                           "performers": [n for n in ((p.get("performer") or {}).get("name") for p in d.get("performers") or []) if n],
                           "held_by": str(other["id"]) if other and str(other["id"]) != str(finding["scene_id"]) else None})
    seconds = next((f.get("duration") for f in sc["files"]), None)
    return {"studio": (sc.get("studio") or {}).get("name"), "date": sc.get("date"), "minutes": round(seconds / 60) if seconds else None,
            "seconds": seconds, "current_id": current, "candidates": candidates}


def _movies_tool():
    from routers import compare as compare_router
    return compare_router._compare()._movies()


@router.get("/library-check/findings/{finding_id}/group")
def finding_group(finding_id: int):
    """"Add to group" on a movie scene without a group (v0.311.0): its movie folder as Movies & groups lists it (videos without a group, fitting groups).
    Adding is movies/create-group."""
    finding = library_check_repo.get_finding(_db, finding_id)
    if not finding:
        raise HTTPException(status_code=404, detail="finding not found")
    film = next((r for r in _movies_tool().videos_without_group() if any(str(v["scene_id"]) == str(finding["scene_id"]) for v in r["videos"])), None)
    if not film:
        return {"error": "this scene is in a group by now, or its file lies in no movie folder"}
    return film


@router.post("/library-check/findings/{finding_id}/choose")
def choose_candidate(finding_id: int, body: dict):
    """"That's it" on one candidate of a finding (v0.309.0): the id the scene already has closes the finding, another one is taken over like "Apply". A failure
    leaves the finding open. body {"candidate_id": ...}"""
    finding = library_check_repo.get_finding(_db, finding_id)
    if not finding or finding.get("status") != "pending":
        raise HTTPException(status_code=404, detail="no open finding with this id")
    target = str(body.get("candidate_id") or "")
    if target not in [c["id"] for c in finding["candidates"]]:
        raise HTTPException(status_code=400, detail="this is not one of the finding's candidates")
    _lookup, prow, endpoint = _finding_provider(finding)
    stash = _get_stash_client()
    scene = stash.scene_for_fingerprint_check(finding["scene_id"])
    if scene is None:
        raise HTTPException(status_code=400, detail="Stash has no scene with this id any more")
    if any(i["endpoint"] == prow["endpoint"] and i["stash_id"] == target for i in scene["stash_ids"]):
        own_ids.record(_db, finding["scene_id"], target, "fingerprint check")
        library_check_repo.set_finding_status(_db, finding_id, "applied", applied_title="Confirmed by you")
        history.event("info", "maintenance", f"Fingerprint check: \"{finding.get('scene_title')}\" keeps its id (confirmed by the user)", details={"scene": finding.get("scene_id")})
        return {"ok": True, "changed": False}
    try:
        result = library_check.apply_fix(stash, finding["scene_id"], target, endpoint=endpoint, keep_other_endpoints=endpoint is not None)
    except Exception as e:
        logging.getLogger(__name__).warning("choosing %s for scene %s failed", target, finding["scene_id"], exc_info=True)
        raise HTTPException(status_code=400, detail=str(e))
    own_ids.record(_db, finding["scene_id"], target, "fingerprint check")
    library_check_repo.set_finding_status(_db, finding_id, "applied", applied_title=result["title"])
    history.event("info", "maintenance", f"Fingerprint check: \"{finding.get('scene_title')}\" is now \"{result['title']}\"", details={"scene": finding.get("scene_id")})
    return {"ok": True, "changed": True, "title": result["title"]}


# --- choosing a provider scene field by field (v0.325.0, take_over.py) ---

def _take_over_target(body):
    """(what it is about, scene id, endpoint, provider scene id) of {"kind": "finding" | "shared", "ref", "candidate_id"}."""
    kind, ref, target = body.get("kind"), body.get("ref"), str(body.get("candidate_id") or "")
    stash = _get_stash_client()
    if kind == "finding":
        finding = library_check_repo.get_finding(_db, int(ref))
        if not finding or finding.get("status") != "pending":
            raise HTTPException(status_code=404, detail="no open finding with this id")
        if target not in [c["id"] for c in finding["candidates"]]:
            raise HTTPException(status_code=400, detail="this is not one of the finding's candidates")
        _lookup, _prow, endpoint = _finding_provider(finding)
        return finding, finding["scene_id"], endpoint or stash.stashdb_endpoint, target
    if kind == "shared":
        row = next((r for r in shared_fingerprint.rows(_db) if str(r["scene_id"]) == str(ref)), None)
        if row is None:
            raise HTTPException(status_code=404, detail="this scene is not on the list (any more)")
        if target not in {c["id"] for c in row["candidates"]}:
            raise HTTPException(status_code=400, detail="that scene is not one of the candidates")
        endpoint = _importer().endpoint_of(row["provider"])
        if not endpoint:
            raise HTTPException(status_code=400, detail=f"provider {row['provider']} is not set up")
        return row, row["scene_id"], endpoint, target
    raise HTTPException(status_code=400, detail="kind must be 'finding' or 'shared'")


def _take_over_call(fn):
    try:
        return fn()
    except HTTPException:
        raise
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:  # noqa: BLE001
        logger.exception("take over failed")
        raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}")


@router.post("/take-over/preview")
def take_over_preview(body: dict):
    _about, scene_id, endpoint, target = _take_over_target(body)
    return _take_over_call(lambda: take_over.preview(_get_stash_client(), _organizer(), scene_id, endpoint, target))


@router.post("/take-over/name")
def take_over_name(body: dict):
    _about, scene_id, endpoint, target = _take_over_target(body)
    return _take_over_call(lambda: take_over.filename(_get_stash_client(), _organizer(), scene_id, endpoint, target, body.get("choice") or {}))


@router.post("/take-over/apply")
def take_over_apply(body: dict):
    about, scene_id, endpoint, target = _take_over_target(body)
    importer = _importer()
    result = _take_over_call(lambda: take_over.apply(_get_stash_client(), _organizer(), scene_id, endpoint, target, body.get("choice") or {},
                                                     backup=lambda: importer._backup_scene(scene_id, "take-over")))
    if result["took_id"]:
        own_ids.record(_db, scene_id, target, "fingerprint check" if body["kind"] == "finding" else "several matches")
    title = about.get("scene_title") if body["kind"] == "finding" else about.get("local_title")
    if body["kind"] == "finding":
        library_check_repo.set_finding_status(_db, about["id"], "applied", applied_title=result["title"] or "Saved by you")
    elif result["took_id"]:
        shared_fingerprint.set_status(_db, scene_id, "retagged", note=about["tag_id"], tag_id=target)
    else:
        shared_fingerprint.set_status(_db, scene_id, "kept")
    history.event("info", "maintenance", f"Chosen by you: \"{title}\" saved as \"{result['title']}\"" + (" and renamed" if result["renamed"] else ""),
                  details={"scene": scene_id, "provider_scene": target if result["took_id"] else None})
    return result


@router.post("/library-check/findings/{finding_id}/recheck")
def recheck_finding(finding_id: int):
    """"Re-check fingerprints" on a Needs-manual-review finding: StashDB is asked again for this scene's file(s), see library_check.recheck_finding()."""
    finding = library_check_repo.get_finding(_db, finding_id)
    if not finding:
        raise HTTPException(status_code=404, detail="finding not found")
    if finding.get("status") != "pending":
        raise HTTPException(status_code=400, detail="only an open finding can be re-checked")
    lookup, prow = _resolve_provider(library_check_repo.provider_of_finding(_db, finding))
    result = library_check.recheck_finding(_db, _get_stash_client(), lookup, finding, endpoint=prow["endpoint"], provider_name=prow["name"],
                                             judge=shared_fingerprint.make_judge(_db, lookup, prow["key"]))
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.post("/library-check/findings/{finding_id}/confirm")
def confirm_finding(finding_id: int, body: dict | None = None):
    """"File is correct" on a Needs-manual-review finding that StashDB has no fingerprint match for (v0.238.2): the user says the scene's StashDB id is right,
    the finding closes (status 'applied', "Confirmed by you"). body {"submit": true} first submits the file's fingerprints to StashDB (public, not undoable;
    only while the setting fingerprint_upload_enabled is on) -- a failing submission leaves the finding open."""
    from routers.settings import get_setting_value
    finding = library_check_repo.get_finding(_db, finding_id)
    if not finding:
        raise HTTPException(status_code=404, detail="finding not found")
    if finding.get("status") != "pending" or finding.get("kind") != "unverifiable":
        raise HTTPException(status_code=400, detail="only an open 'needs manual review' finding can be confirmed")
    submitted = False
    if (body or {}).get("submit"):
        if get_setting_value(_db, "fingerprint_upload_enabled", "false") != "true":
            raise HTTPException(status_code=400, detail="fingerprint upload is switched off (Settings > Schedule & Import)")
        stash_client = _get_stash_client()
        prow = _resolve_provider(library_check_repo.provider_of_finding(_db, finding))[1]
        if not prow["submit"]:
            raise HTTPException(status_code=400, detail=f"{prow['name']} does not take fingerprints from Stash")
        scene = stash_client.scene_for_fingerprint_check(finding["scene_id"])
        if scene is None:
            raise HTTPException(status_code=400, detail="Stash has no scene with this id any more")
        if not any(sid["endpoint"] == prow["endpoint"] for sid in scene["stash_ids"]):
            raise HTTPException(status_code=400, detail=f"the scene carries no {prow['name']} id, there is nothing to submit the fingerprints to")
        try:
            submitted = stash_client.submit_fingerprints(finding["scene_id"], prow["endpoint"])
        except Exception as e:
            logging.getLogger(__name__).exception("fingerprint submission for scene %s failed", finding["scene_id"])
            raise HTTPException(status_code=400, detail=f"submitting the fingerprints failed: {type(e).__name__}: {e}")
    library_check_repo.set_finding_status(_db, finding_id, "applied", applied_title="Confirmed by you")
    history.event("info", "maintenance", f"Fingerprint check: \"{finding.get('scene_title')}\" confirmed by the user"
                  + (f" and its fingerprints submitted to {_fingerprint_provider_name(finding)}" if submitted else ""), details={"scene": finding.get("scene_id")})
    return {"ok": True, "submitted": submitted}


def _fingerprint_provider_name(finding):
    key = library_check_repo.provider_of_finding(_db, finding)
    return next((r["name"] for r in _fingerprint_providers() if r["key"] == key), key)


@router.post("/library-check/findings/{finding_id}/dismiss")
def dismiss_finding(finding_id: int):
    finding = library_check_repo.get_finding(_db, finding_id)
    if not finding:
        raise HTTPException(status_code=404, detail="finding not found")
    library_check_repo.set_finding_status(_db, finding_id, "dismissed")
    return {"dismissed": True, "previous": finding.get("status")}


# ---- bulk "Dismiss" for the findings lists (v0.250.1): the same pair "Dismiss N on this page" / "Dismiss all N matching" as on the release lists; each
# answer carries the previous state of what it changed, so ONE Undo (the bulk-restore of the same list) puts it back. ----
BULK_FINDINGS_MAX = 2000


@router.post("/library-check/findings/bulk-dismiss")
def bulk_dismiss_findings(body: dict):
    previous = []
    for fid in [int(x) for x in (body.get("ids") or [])][:BULK_FINDINGS_MAX]:
        finding = library_check_repo.get_finding(_db, fid)
        if finding and finding.get("status") == "pending":  # Dismiss is only offered from 'pending'
            library_check_repo.set_finding_status(_db, fid, "dismissed")
            previous.append({"id": fid, "status": "pending"})
    return {"ok": True, "changed": len(previous), "previous": previous}


@router.post("/library-check/findings/bulk-restore")
def bulk_restore_findings(body: dict):
    ids = [int(r["id"]) for r in (body.get("rows") or [])][:BULK_FINDINGS_MAX]
    restored = 0
    with _db.connect() as conn:
        for fid in ids:
            restored += conn.execute("UPDATE library_check_finding SET status = 'pending', resolved_at = NULL WHERE id = ? AND status = 'dismissed'", (fid,)).rowcount
    return {"ok": True, "restored": restored}


@router.post("/vr-check/findings/bulk-dismiss")
def bulk_dismiss_vr_findings(body: dict):
    previous = []
    for fid in [int(x) for x in (body.get("ids") or [])][:BULK_FINDINGS_MAX]:
        finding = vr_check.get_finding(_db, fid)
        if finding and finding.get("finding_status") not in ("dismissed", None, ""):
            previous.append({"id": fid, "status": finding["finding_status"]})
            vr_check.set_finding_status(_db, fid, "dismissed")
    return {"ok": True, "changed": len(previous), "previous": previous}


@router.post("/vr-check/findings/bulk-restore")
def bulk_restore_vr_findings(body: dict):
    restored = 0
    for r in (body.get("rows") or [])[:BULK_FINDINGS_MAX]:
        finding = vr_check.get_finding(_db, int(r["id"]))
        if finding and finding.get("finding_status") == "dismissed" and r.get("status") not in ("dismissed", "none", "", None):
            vr_check.set_finding_status(_db, int(r["id"]), r["status"])
            restored += 1
    return {"ok": True, "restored": restored}


@router.post("/duration-check/bulk-ignore")
def bulk_ignore_duration(body: dict):
    """Dismiss ("ignore") many scenes of the duration check at once; restore=true takes them back (status 'checked' again)."""
    restore = bool(body.get("restore"))
    changed = []
    for sid in [str(x) for x in (body.get("scene_ids") or [])][:BULK_FINDINGS_MAX]:
        row = duration_check.get_row(_db, sid)
        if row and (row.get("status") == "ignored") == restore:
            duration_check.set_status(_db, sid, "checked" if restore else "ignored")
            changed.append({"scene_id": sid})
    return {"ok": True, "changed": len(changed), "previous": changed}


@router.post("/movies/compare-groups/bulk-ignore")
def bulk_ignore_compare_groups(body: dict):
    """"Not this" for many suggested pairs at once (undo=true takes them back)."""
    undo = bool(body.get("undo"))
    pairs = [(p.get("folder_key"), p.get("group_id")) for p in (body.get("pairs") or [])][:BULK_FINDINGS_MAX]
    done = []
    for key, gid in pairs:
        if key and gid:
            group_compare.set_ignored(_db, key, gid, not undo)
            done.append({"folder_key": key, "group_id": gid})
    return {"ok": True, "changed": len(done), "previous": done}


@router.post("/library-check/findings/{finding_id}/restore")
def restore_finding(finding_id: int, body: RestoreBody):
    """Undo of "Dismiss" on a Library-check finding: back to 'pending' (the only status Dismiss is offered from)."""
    finding = library_check_repo.get_finding(_db, finding_id)
    if not finding or finding.get("status") != "dismissed" or body.status != "pending":
        raise HTTPException(400, "nothing to restore")
    with _db.connect() as conn:
        conn.execute("UPDATE library_check_finding SET status = 'pending', resolved_at = NULL WHERE id = ?", (finding_id,))
    return {"ok": True}
