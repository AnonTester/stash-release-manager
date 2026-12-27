"""What the plugin shows on Stash's own scene page (v0.275.2): is this scene being downloaded / waiting / failed, and the button to upgrade
it. Keyed by the scene's id in Stash; the provider's id is read from the scene's stash ids."""
import logging

from fastapi import APIRouter

import release_repo
import upgrades

router = APIRouter(prefix="/scene-page", tags=["scene-page"])
logger = logging.getLogger(__name__)

_db = None
_download_progress = None
_get_stash_client = None
_readd = None


def init_scene_page_router(db, download_progress, get_stash_client, readd):
    global _db, _download_progress, _get_stash_client, _readd
    _db, _download_progress, _get_stash_client, _readd = db, download_progress, get_stash_client, readd


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _state(provider, pid, stash_scene_id):
    rows = release_repo.list_rows_for_scene(_db, provider, pid)
    with _db.connect() as conn:
        cands = [dict(r) for r in conn.execute("SELECT * FROM upgrade_candidate WHERE scene_id = ? ORDER BY id DESC", (str(stash_scene_id),))]
    progress = (_download_progress() or {}).get(pid)
    live = [r for r in rows if r["status"] in ("sent_to_whisparr", "import_failed")]
    if progress:
        phase = progress.get("phase")
        if phase == "downloading":
            return {"state": "downloading", "percentage": _num(progress.get("percentage")), "time_left": progress.get("timeleft")}
        if phase == "torrent_problem":
            return {"state": "problem", "detail": progress.get("health_detail") or progress.get("health")}
        return {"state": "importing", "detail": phase}
    if any(r.get("review_candidate") for r in live) or any(c["status"] == "wanted" and c.get("review_candidate") for c in cands):
        return {"state": "review"}
    failed = next((r for r in rows if r["status"] == "import_failed"), None)
    if failed:
        return {"state": "failed", "detail": failed.get("import_error_detail") or failed.get("import_error_code")}
    waiting = next((r for r in live if r["status"] == "sent_to_whisparr"), None)
    if waiting:
        return {"state": "upgrade_wanted" if waiting.get("upgrade_of") else "wanted", "detail": waiting.get("last_search_result")}
    cand = next((c for c in cands if c["status"] in ("wanted", "grabbed")), None)
    if cand:
        # 'grabbed' without a download is a leftover: it is put right when the upgrade is asked for again
        return {"state": "upgrade_wanted", "detail": cand.get("last_search_result")}
    return {"state": "none"}


@router.get("/{stash_scene_id}")
def scene_status(stash_scene_id: int):
    out = {"scene_id": stash_scene_id, "state": "none", "can_upgrade": False}
    try:
        client = _get_stash_client()
        data = client._graphql("query($id: ID!) { findScene(id: $id) { id stash_ids { endpoint stash_id } files { path } } }",
                               {"id": str(stash_scene_id)})
        scene = (data or {}).get("findScene")
    except Exception as exc:  # noqa: BLE001
        logger.warning("scene page: Stash did not answer for scene %s: %s", stash_scene_id, exc)
        return {**out, "error": "Stash did not answer"}
    if not scene:
        return out
    provider, pid = upgrades._provider_ref(scene, client)
    if not pid:
        return {**out, "reason": "no StashDB / ThePornDB id on this scene"}
    out.update(provider=provider, provider_scene_id=pid, has_file=bool(scene.get("files")))
    out.update(_state(provider, pid, stash_scene_id))
    out["can_upgrade"] = out["has_file"] and out["state"] in ("none", "upgrade_wanted", "failed")
    return out


@router.post("/{stash_scene_id}/upgrade")
def scene_upgrade(stash_scene_id: int, search: bool = True):
    """The same as the Search page's "Re-add": the scene's file is replaced after a verified download."""
    result = _readd(stash_scene_id, "readd", None, search)
    return result
