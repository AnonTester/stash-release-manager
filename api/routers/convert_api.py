"""Maintenance > Convert (v0.245.0, see convert.py): the list, the buttons, and the hook the encode worker's "done" report calls."""
import logging
import threading
import time

from fastapi import APIRouter, HTTPException

import convert
import encode_queue
import transcode
from routers.settings import encoder_enabled, get_setting_value

router = APIRouter(prefix="/maintenance/convert", tags=["maintenance-convert"])
_db = None
_get_stash_client = None
_to_local = None
_recycle = None
_refresh_lock = threading.Lock()
logger = logging.getLogger(__name__)


def init_convert_router(db, get_stash_client, to_local, recycle):
    global _db, _get_stash_client, _to_local, _recycle
    _db, _get_stash_client, _to_local, _recycle = db, get_stash_client, to_local, recycle


def finish_row(row):
    """Called in the background after a worker reported a finished file (routers/encode_worker.py)."""
    convert.finish(_db, _get_stash_client(), _to_local, _recycle, row)


def claim_job(worker, auto=False):
    return convert.claim_next(_db, worker, _to_local, auto=auto, stash_client=_get_stash_client())


def resume():
    convert.resume(_db, _get_stash_client(), _to_local, _recycle)


def target():
    """Where Convert jobs run: 'worker' (an encode worker, the default), 'nas' (this sidecar) or 'off' (the video encoder is switched off)."""
    if not encoder_enabled(_db):
        return "off"
    return "nas" if get_setting_value(_db, "convert_target", "worker") == "nas" else "worker"


def _downloads_busy():
    """True while the sidecar's one encoder belongs to a 2160p download: those go first."""
    try:
        hours = float(get_setting_value(_db, "encode_worker_wait_hours", "0") or 0)
    except ValueError:
        hours = 0.0
    return transcode.busy() or encode_queue.local_pending(get_setting_value(_db, "encode_target", "nas") == "worker", hours)


def local_step():
    """One file, when Convert runs on this sidecar and no download waits for the encoder. False when there was nothing to do."""
    if target() != "nas" or _downloads_busy():
        return False
    return convert.run_local(_db, _to_local, finish_row, stash_client=_get_stash_client())


def _local_loop():
    while True:
        try:
            ran = local_step()
        except Exception:  # noqa: BLE001
            logger.exception("convert on the sidecar failed")
            ran = False
        time.sleep(1 if ran else 5)


def start_local():
    convert.requeue_local(_db)
    threading.Thread(target=_local_loop, daemon=True, name="srm-convert").start()


def worker_maps():
    """Where the worker machine mounts the folders the sidecar knows (settings `encode_worker_media_path` / `encode_worker_downloads_path`), as
    [{"remote", "local"}]; sent with every job so nobody has to repeat them on the command line. Empty values are left out."""
    out = []
    for remote_key, remote_default, local_key in (("local_media_mount", "/media", "encode_worker_media_path"),
                                                  ("local_downloads_mount", "/downloads", "encode_worker_downloads_path")):
        local = (get_setting_value(_db, local_key, "") or "").strip()
        if local:
            out.append({"remote": get_setting_value(_db, remote_key, remote_default), "local": local})
    return out


@router.get("")
def convert_list():
    rows = convert.rows(_db)
    return {"rows": rows, "target": target(), "worker": encode_queue.worker_status(), "media_path_set": bool((get_setting_value(_db, "encode_worker_media_path", "") or "").strip()),
            "done": len(convert.history_rows(_db, "done")), "dismissed": len(convert.history_rows(_db, "dismissed"))}


@router.get("/history")
def convert_history(status: str = "done"):
    return {"rows": convert.history_rows(_db, status if status in ("done", "dismissed") else "done")}


@router.post("/refresh")
def convert_refresh():
    if not _refresh_lock.acquire(blocking=False):
        return {"skipped": True, "reason": "a refresh is already running"}
    try:
        return convert.refresh(_db, _get_stash_client())
    finally:
        _refresh_lock.release()


@router.post("/queue")
def convert_queue(body: dict):
    return {"queued": convert.queue(_db, body.get("ids") or [])}


@router.post("/accept-length")
def convert_accept_length(body: dict):
    """Body {"items": [{"id", "seconds"}]}: a source whose header is longer than what it holds; convert again and check against `seconds`."""
    return {"queued": convert.accept_length(_db, body.get("items") or [])}


@router.post("/accept-sound")
def convert_accept_sound(body: dict):
    """Body {"ids"}: files whose sound cannot be read in full are converted anyway, the gaps silent."""
    return {"queued": convert.accept_sound(_db, body.get("ids") or [])}


@router.post("/check-length")
def convert_check_length(body: dict):
    """Body {"id"}: a row that failed on the length -- measures the source and queues the file again when the converted file had all it holds."""
    result = convert.check_length(_db, body.get("id") or 0, _to_local, stash_client=_get_stash_client())
    if result.get("error"):
        raise HTTPException(400, result["error"])
    return result


@router.post("/cancel")
def convert_cancel(body: dict):
    return {"cancelled": convert.cancel(_db, body.get("ids") or [])}


@router.post("/dismiss")
def convert_dismiss(body: dict):
    return {"changed": convert.dismiss(_db, body.get("ids") or [], restore=bool(body.get("restore")))}
