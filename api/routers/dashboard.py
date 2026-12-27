"""Read-only endpoints for a homelab dashboard (v0.261.0): what Activity shows in a few numbers + short lists, and the release calendar in the
shape of the Radarr / Sonarr calendar. Nothing here changes anything, and nothing carries a download URL or an API key."""
import datetime
import json

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import film_repo
import release_repo
import torrent_health

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

_db = None
_download_progress = None  # routers.releases.download_progress
_reviews = None  # routers.releases.reviews


def init_dashboard_router(db, download_progress, reviews):
    global _db, _download_progress, _reviews
    _db, _download_progress, _reviews = db, download_progress, reviews


def _scene_info(scene_id):
    """Title / studio / date of a scene by its provider id (the progress map is keyed by scene id only)."""
    with _db.connect() as conn:
        row = conn.execute("SELECT provider, title, studio_name, COALESCE(scene_date, substr(scene_created, 1, 10)) AS day, is_vr "
                           "FROM release WHERE scene_stashdb_id = ? LIMIT 1", (scene_id,)).fetchone()
    return dict(row) if row else {}


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@router.get("/activity")
def activity():
    """What Activity shows, as numbers and short lists: downloading, importing (the file is being checked / copied / encoded / waits for its
    import), needs review (a candidate waits for a yes / no) and failed (import failed). Scenes and movies together; "kind" says which."""
    progress = _download_progress() or {}
    films = {f"film:{f['id']}": f for f in film_repo.list_films(_db, ["grabbed"], per_page=0)["rows"]}
    downloading, importing = [], []
    for key, p in progress.items():
        if key.startswith("film:"):
            f = films.get(key) or {}
            item = {"kind": "movie", "id": key, "title": f.get("title") or key, "studio": f.get("studio_name"), "date": f.get("release_date")}
        else:
            info = _scene_info(key)
            item = {"kind": "scene", "id": key, "provider": info.get("provider"), "title": info.get("title") or key,
                    "studio": info.get("studio_name"), "date": info.get("day"), "vr": bool(info.get("is_vr"))}
        phase = p.get("phase")
        item["phase"] = phase
        if phase in ("downloading", "torrent_problem"):
            item.update(percentage=_num(p.get("percentage")), time_left=p.get("timeleft"), size_mb=_num(p.get("mb")),
                        left_mb=_num(p.get("mbleft")), client_status=p.get("status"))
            if phase == "torrent_problem":
                item["problem"] = p.get("health_detail") or p.get("health")
            downloading.append(item)
        else:
            if p.get("percentage") is not None:
                item["percentage"] = _num(p.get("percentage"))
            if p.get("seconds_left") is not None:
                item["seconds_left"] = p.get("seconds_left")
            importing.append(item)

    needs_review = []
    rv = _reviews() or {}
    for r in rv.get("wishlist") or []:
        c = r.get("review_candidate") or {}
        needs_review.append({"kind": "scene", "id": r.get("scene_stashdb_id"), "provider": r.get("provider"), "title": r.get("title"),
                             "studio": r.get("studio_name"), "date": r.get("scene_date"), "candidate": c.get("title"), "upgrade": False})
    for r in rv.get("upgrades") or []:
        c = r.get("review_candidate") or {}
        needs_review.append({"kind": "scene", "id": r.get("provider_scene_id") or r.get("scene_id"), "provider": r.get("provider"),
                             "title": r.get("scene_title"), "candidate": c.get("title"), "upgrade": True})
    try:
        for f in film_repo.list_films(_db, ["wanted", "imported"], per_page=0)["rows"]:
            if f.get("review_candidate") and (f["status"] == "wanted" or f.get("upgrade_wanted")):
                needs_review.append({"kind": "movie", "id": f"film:{f['id']}", "title": f.get("title"), "studio": f.get("studio_name"),
                                     "date": f.get("release_date"), "candidate": (f["review_candidate"] or {}).get("title") if isinstance(f["review_candidate"], dict) else None,
                                     "upgrade": f["status"] == "imported"})
    except Exception:  # noqa: BLE001 -- movies are optional
        pass

    failed = []
    seen = set()
    for r in release_repo.query_releases(_db, statuses=("import_failed",), per_page=0)["rows"]:
        k = (r["provider"], r["scene_stashdb_id"])
        if k in seen:
            continue
        seen.add(k)
        failed.append({"kind": "scene", "id": r["scene_stashdb_id"], "provider": r["provider"], "title": r["title"], "studio": r["studio_name"],
                       "date": r.get("scene_date"), "error_code": r.get("import_error_code"), "error": r.get("import_error_detail")})
    for f in film_repo.list_films(_db, ["import_failed"], per_page=0)["rows"]:
        failed.append({"kind": "movie", "id": f"film:{f['id']}", "title": f["title"], "studio": f.get("studio_name"),
                       "date": f.get("release_date"), "error_code": None, "error": f.get("import_error")})

    return {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "counts": {"downloading": len(downloading), "importing": len(importing), "needs_review": len(needs_review), "failed": len(failed)},
        "downloading": downloading, "importing": importing, "needs_review": needs_review, "failed": failed,
    }


STUCK_GRACE_DAYS = 1  # same rule as main.too_new_to_be_stuck and the plugin's Stuck tab: a scene of today / yesterday is not stuck yet


def _too_new(scene_date):
    try:
        released = datetime.date.fromisoformat(str(scene_date or "")[:10])
    except ValueError:
        return False
    return released >= datetime.date.today() - datetime.timedelta(days=STUCK_GRACE_DAYS)


HIDDEN_PROVIDERS_KEY = "home_hidden_providers"  # stored as what is left OUT, so a provider added later shows up by itself


def _hidden_providers():
    with _db.connect() as conn:
        row = conn.execute("SELECT value FROM setting WHERE key = ?", (HIDDEN_PROVIDERS_KEY,)).fetchone()
    try:
        return [str(x) for x in json.loads(row["value"])] if row else []
    except (ValueError, TypeError):
        return []


class HomeProvidersRequest(BaseModel):
    hidden: list[str] = []


@router.post("/home-providers")
def set_home_providers(req: HomeProvidersRequest):
    """Which providers' finds the Home page leaves out of "New from what you follow". Nothing else changes: scans and Discover keep all of them."""
    with _db.connect() as conn:
        conn.execute("INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                     (HIDDEN_PROVIDERS_KEY, json.dumps(sorted(set(req.hidden)))))
    return {"hidden": _hidden_providers()}


@router.get("/overview")
def overview(recent: int = 8):
    """Everything the plugin's Home page and the badges of its navigation need in ONE call (UI v2): how many things wait in each stage of the
    pipeline (the Queue), the newest finds on the watchlist, the latest imports, the running downloads and when the background jobs last ran.
    Scenes are counted once per scene (a scene found through several entities has several rows); movies are counted separately and added up
    in `queue`. The stage definitions are the ones the Activity tabs use (needs review / downloading / stuck / source missing / import failed),
    so the numbers on the Home page, in the navigation and on the pages agree."""
    recent = max(1, min(int(recent or 8), 30))
    hidden = _hidden_providers()
    not_hidden = f" AND r.provider NOT IN ({','.join('?' * len(hidden))})" if hidden else ""
    with _db.connect() as conn:
        per_status = {r["status"]: r["n"] for r in conn.execute(
            "SELECT status, COUNT(DISTINCT provider || ':' || scene_stashdb_id) AS n FROM release GROUP BY status")}
        wishlist = conn.execute(
            "SELECT provider, scene_stashdb_id, MAX(scene_date) AS scene_date, MAX(download_job_id) AS job, MAX(last_search_result) AS result, "
            "MAX(import_error_code) AS error_code FROM release WHERE status = 'sent_to_whisparr' GROUP BY provider, scene_stashdb_id").fetchall()
        late = conn.execute("SELECT COUNT(DISTINCT provider || ':' || scene_stashdb_id) AS n FROM release WHERE status = 'backlog'").fetchone()["n"]
        jobs = {r["key"][len("last_run:"):]: r["value"] for r in conn.execute("SELECT key, value FROM setting WHERE key LIKE 'last_run:%'")}
        watch = conn.execute("SELECT entity_type, COUNT(DISTINCT COALESCE(CAST(native_id AS TEXT), name)) AS n FROM watchlist GROUP BY entity_type").fetchall()
        newest = conn.execute(
            "SELECT provider, scene_stashdb_id, MIN(entity_type) AS entity_type, MIN(entity_stashdb_id) AS entity_stashdb_id, MAX(title) AS title, "
            "MAX(studio_name) AS studio_name, MAX(scene_date) AS scene_date, MAX(image_url) AS image_url, MAX(is_vr) AS is_vr, MAX(entity_name) AS entity_name "
            "FROM (SELECT r.*, (SELECT w.name FROM watchlist w WHERE w.provider = r.provider AND w.entity_type = r.entity_type "
            f"AND w.stashdb_id = r.entity_stashdb_id) AS entity_name FROM release r WHERE r.status = 'new'{not_hidden}) "
            "GROUP BY provider, scene_stashdb_id ORDER BY MAX(scene_date) DESC LIMIT ?", (*hidden, recent)).fetchall()
        done = conn.execute(
            "SELECT provider, scene_stashdb_id, MAX(title) AS title, MAX(studio_name) AS studio_name, MAX(scene_date) AS scene_date, "
            "MAX(image_url) AS image_url, MAX(imported_at) AS imported_at FROM release WHERE status = 'imported' "
            "GROUP BY provider, scene_stashdb_id ORDER BY MAX(imported_at) DESC LIMIT ?", (recent,)).fetchall()
    stage = {"wanted": 0, "downloading": 0, "stuck": 0, "source_missing": 0, "review": 0, "failed": per_status.get("import_failed", 0)}
    for w in wishlist:
        if w["job"]:
            stage["downloading"] += 1
        elif w["error_code"] == "source_missing":
            stage["source_missing"] += 1
        elif w["result"] == "needs_review":
            stage["review"] += 1
        elif w["result"] and not _too_new(w["scene_date"]):
            stage["stuck"] += 1
        else:
            stage["wanted"] += 1
    films = {"wanted": 0, "downloading": 0, "stuck": 0, "source_missing": 0, "review": 0, "failed": 0, "imported": 0, "suggested": 0, "late": 0, "dismissed": 0}
    try:
        for f in film_repo.list_films(_db, per_page=0)["rows"]:
            st = f["status"]
            if st == "grabbed":
                films["source_missing" if (f.get("import_error") or "").startswith("Downloaded file not found") else "downloading"] += 1
            elif st == "import_failed":
                films["failed"] += 1
            elif st == "wanted":
                if f.get("review_candidate"):
                    films["review"] += 1
                elif f.get("last_search_result") in ("no_match", "rejected", "error"):
                    films["stuck"] += 1
                else:
                    films["wanted"] += 1
            elif st == "imported":
                films["imported"] += 1
                if f.get("upgrade_wanted") and f.get("review_candidate"):
                    films["review"] += 1
            elif st == "suggested" and f.get("source") == "catalog":  # loaded from a studio's back catalogue: not a new release
                films["late"] += 1
            elif st in ("suggested", "dismissed"):
                films[st] += 1
    except Exception:  # noqa: BLE001 -- movies are optional (Settings > Content)
        pass
    progress = _download_progress() or {}
    running = []
    for key, p in progress.items():
        if key.startswith("film:"):
            running.append({"kind": "movie", "id": key, "phase": p.get("phase"), "percentage": _num(p.get("percentage"))})
        else:
            info = _scene_info(key)
            running.append({"kind": "scene", "id": key, "provider": info.get("provider"), "title": info.get("title") or key, "studio": info.get("studio_name"),
                            "phase": p.get("phase"), "percentage": _num(p.get("percentage")), "time_left": p.get("timeleft")})
    try:  # the torrent monitor's flagged torrents: the same ones Activity > Stuck lists under "Torrents needing a look"
        torrent_problems = len(torrent_health.list_rows(_db, [torrent_health.STALLED, torrent_health.STUCK, torrent_health.ERROR, torrent_health.MISSING]))
    except Exception:  # noqa: BLE001
        torrent_problems = sum(1 for x in running if x.get("phase") == "torrent_problem")
    # `running` keeps the torrent_problem entries: they are downloads (Queue > Downloading lists them and the live count includes them)
    try:  # an upgrade candidate with a possible match waits for a yes / no too (Activity > Needs review lists it with the wishlist scenes)
        stage["review"] += len((_reviews() or {}).get("upgrades") or [])
    except Exception:  # noqa: BLE001
        pass
    needs_you = torrent_problems + stage["review"] + stage["stuck"] + stage["source_missing"] + stage["failed"] + films["review"] + films["stuck"] + films["source_missing"] + films["failed"]
    return {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "scenes": {**stage, "new": per_status.get("new", 0), "late": late, "imported": per_status.get("imported", 0), "dismissed": per_status.get("dismissed", 0)},
        "movies": films,
        "queue": {"wanted": stage["wanted"] + films["wanted"], "downloading": stage["downloading"] + films["downloading"],
                  "review": stage["review"] + films["review"], "stuck": stage["stuck"] + films["stuck"],
                  "source_missing": stage["source_missing"] + films["source_missing"], "failed": stage["failed"] + films["failed"],
                  "torrent_problems": torrent_problems, "needs_you": needs_you, "running": len(running)},
        "running": running,
        "newest": [dict(r) for r in newest],
        "hidden_providers": hidden,
        "recently_imported": [dict(r) for r in done],
        "watchlist": {r["entity_type"]: r["n"] for r in watch},
        "jobs": jobs,
    }


# What a calendar entry is, in Sonarr's words: downloaded / downloading / wanted (on the wishlist, not there yet) / failed / available (a
# new release of a watched studio or performer that is not on the wishlist).
def _state(row, downloading_ids):
    s = row["status"]
    if s == "imported":
        return "downloaded"
    if s == "import_failed":
        return "failed"
    if s == "sent_to_whisparr":
        return "downloading" if (row.get("download_job_id") or row["scene_stashdb_id"] in downloading_ids) else "wanted"
    return "available"


@router.get("/calendar")
def calendar(start: str = "", end: str = "", include_available: bool = False, vr: bool | None = None):
    """The release calendar between two dates (inclusive, YYYY-MM-DD; default: from 7 days ago to 30 days ahead; at most 366 days), like
    Radarr's / Sonarr's calendar: `days` has one entry per day that has releases, each with its items, `items` is the same flat.
    state: downloaded | downloading | wanted | failed | available. By default only what is on the wishlist or in the library; `include_available=true`
    adds the new releases of watched studios / performers that were not added. `vr` filters VR (true) or flat (false)."""
    today = datetime.date.today()
    try:
        d_from = datetime.date.fromisoformat(start) if start else today - datetime.timedelta(days=7)
        d_to = datetime.date.fromisoformat(end) if end else today + datetime.timedelta(days=30)
    except ValueError:
        raise HTTPException(400, "start and end must be dates like 2026-11-21")
    if d_to < d_from or (d_to - d_from).days > 366:
        raise HTTPException(400, "end must not be before start, and the range is at most 366 days")
    statuses = ("sent_to_whisparr", "imported", "import_failed") + (("new",) if include_available else ())
    rows = release_repo.query_releases(_db, statuses=statuses, date_from=d_from.isoformat(), date_until=d_to.isoformat(), per_page=0,
                                       vr={True: "vr", False: "non_vr"}.get(vr))["rows"]
    downloading_ids = {r["scene_stashdb_id"] for r in release_repo.list_grabbed_awaiting_import(_db)}
    items, seen = [], {}
    order = {"downloaded": 0, "downloading": 1, "failed": 2, "wanted": 3, "available": 4}
    for r in rows:
        key = (r["provider"], r["scene_stashdb_id"])
        state = _state(r, downloading_ids)
        if key in seen:  # one scene can have a row per watched entity: the furthest state wins
            if order[state] < order[seen[key]["state"]]:
                seen[key]["state"] = state
            continue
        day = r.get("scene_date") or str(r.get("scene_created") or "")[:10]
        item = {"id": r["scene_stashdb_id"], "provider": r["provider"], "title": r["title"], "date": day, "studio": r["studio_name"],
                "vr": bool(r.get("is_vr")), "state": state, "image_url": r.get("image_url")}
        seen[key] = item
        items.append(item)
    items.sort(key=lambda i: (i["date"] or "", i["studio"] or "", i["title"] or ""))
    days = {}
    for it in items:
        days.setdefault(it["date"], []).append(it)
    return {"start": d_from.isoformat(), "end": d_to.isoformat(), "total": len(items),
            "days": [{"date": d, "items": v} for d, v in days.items()], "items": items}
