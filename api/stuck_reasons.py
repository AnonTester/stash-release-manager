"""Why a wishlist scene is "stuck" (v0.264.0): the Stuck list on Activity holds everything that was searched and not grabbed, and that is a mix of
things that need nothing (not posted yet, waiting for an HD version, an old scene nobody posted) and things that do (the search could not run,
a download failed, a torrent was removed). This groups them from what the last search stored; nothing is searched here.

reasons(db, scenes) -> {"provider:scene id": {"group", "detail", "torrents"}}; GROUPS = [(key, label)] in the order the filter lists them
(the ones that may need you first, the plain "nothing there" last)."""
import json
from datetime import date, datetime

GROUPS = [
    ("problem", "Search or setup problem"),
    ("failed", "Download failed"),
    ("quality", "Found, but not in the quality profile"),
    ("blocklisted", "Everything found is blocklisted"),
    ("other_scenes", "Only other scenes found"),
    ("nothing", "Nothing found"),
    ("handled", "Already downloaded / in the library"),
    ("other", "Other"),
]

# last_search_result codes that are no "nothing found" but a search that could not run / a setup gap (mirrors SEARCH_RESULT_LABEL in core.js)
_PROBLEMS = {
    "no_quality_profile": "no quality profile configured",
    "vr_disabled": "VR search is not enabled",
    "search_failed": "the search failed",
    "provider_lookup_failed": "the scene could not be checked at the provider; tried again at the next run",
    "search_backend_unavailable": "the search backend is not available (Settings > Indexers)",
    "no_download_client": "no download client is configured",
    "client_not_implemented": "this download client type is not supported",
    "grab_failed": "the grab failed",
    "daily_grab_cap": "the daily grab limit is reached; raise \"Maximum grabs per day\" in Settings > Search & Quality",  # reasons() adds the number
}
_HANDLED = {
    "already_downloading": "a download for this scene is already running",
    "duplicate_download": "the same release was already sent to the download client",
    "already_in_library": "already in the library (via another provider)",
    "maybe_in_library": "a scene with the same title, date and studio is in the library; not downloaded by itself (Search > Grab takes one anyway)",
}
_VERDICT_TEXT = {
    "title_mismatch": "other title / cast", "other_scene": "another scene with the same names", "too_old": "released before the scene",
    "not_vr": "not a VR release",
}


def _age_days(scene_date, today):
    text = str(scene_date or "").strip()
    try:
        if len(text) == 4 and text.isdigit():
            return (today - date(int(text), 12, 31)).days
        return (today - datetime.strptime(text[:10], "%Y-%m-%d").date()).days
    except ValueError:
        return None


def _plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def _gb(size):
    return f"{size / 1e9:.2f} GB" if size >= 999.5e6 else f"{round(size / 1e6)} MB"


def _limit_gb(c, limits):
    """The size limit (bytes) that applied to this result: the VR limit, or the one of its resolution; None = unknown / none."""
    if not limits:
        return None
    if c.get("verdict") == "vr_too_large":
        return limits.get("vr")
    return limits.get(c.get("resolution"), limits.get("default"))


def too_large_results(candidates, limits=None):
    """The results the size limit refused, smallest first: [{title, indexer, size, resolution, protocol, info_hash, limit}] -- what "Accept anyway" offers."""
    out = []
    for c in candidates or []:
        if c.get("verdict") in ("too_large", "vr_too_large") and c.get("size"):
            out.append({"title": c.get("title"), "indexer": c.get("indexer"), "size": c.get("size"), "resolution": c.get("resolution"),
                        "protocol": c.get("protocol") or "usenet", "info_hash": c.get("info_hash"), "limit": _limit_gb(c, limits)})
    return sorted(out, key=lambda b: b["size"])[:3]


def classify(result, details, scene_date, fallback_days, today=None, limits=None):
    """(group, detail, torrent count) for one scene from its last_search_result and the stored search log (`details`, may be None).
    `limits` {"default": bytes, 2160: bytes, "vr": bytes} puts the size limit next to a refused size."""
    today = today or date.today()
    result = result or ""
    candidates = (details or {}).get("candidates") or []
    torrents = sum(1 for c in candidates if c.get("protocol") == "torrent")
    tnote = f"; {_plural(torrents, 'torrent')} among them" if torrents else ""
    if result.startswith("download failed"):
        why = result.partition(":")[2].strip()
        return "failed", why or "the download failed", torrents
    if result in _PROBLEMS:
        return "problem", _PROBLEMS[result], torrents
    if result in _HANDLED:
        return "handled", _HANDLED[result], torrents
    if result == "no_candidates":
        return "nothing", "the indexers returned nothing for this scene (not posted yet, or never posted)", torrents
    if result == "all_blocklisted":
        return "blocklisted", "every result is on this scene's blocklist or belongs to another scene" + tnote, torrents
    if result == "title_mismatch_only":
        counts = {}
        for c in candidates:
            counts[c.get("verdict")] = counts.get(c.get("verdict"), 0) + 1
        parts = [f"{n} {_VERDICT_TEXT.get(v, v)}" for v, n in sorted(counts.items(), key=lambda i: -i[1]) if v]
        return "other_scenes", (f"{len(candidates)} results, none is this scene: " + ", ".join(parts[:3]) if parts else "results found, none is this scene") + tnote, torrents
    if result == "not_better":
        counts = {}
        for c in candidates:
            counts[c.get("verdict")] = counts.get(c.get("verdict"), 0) + 1
        fits = counts.get("length_mismatch", 0) + counts.get("not_better", 0)
        what = "its size does not fit the scene's length" if counts.get("length_mismatch") else "it is not better than the file in the library"
        return "quality", f"{_plural(fits, 'result')} fit the scene, but {what} (open the search log and use Grab to take one anyway)" + tnote, torrents
    if result == "no_quality_match":
        counts = {}
        for c in candidates:
            counts[c.get("verdict")] = counts.get(c.get("verdict"), 0) + 1
        bits = []
        big = too_large_results(candidates, limits)
        n_big = counts.get("too_large", 0) + counts.get("vr_too_large", 0)
        if n_big and not big:  # a result without a size
            bits.append(f"{n_big} too large for the size limit")
        if big:
            bits.append(f"{len(big)} too large for the size limit: " + ", ".join(
                f"{_gb(b['size'])}" + (f" (limit {_gb(b['limit'])})" if b["limit"] else "") for b in big))
            cap = (limits or {}).get("source2160") or 0
            usable = [b for b in big if b.get("resolution") == 2160 and b["size"] <= cap]
            if usable and fallback_days > 0:  # v0.265.0: such a release is taken as the source of a re-encode once the last-resort qualities apply
                bits.append(f"{len(usable)} of them 2160p up to {_gb(cap)}: usable as a re-encode source "
                            + ("once the scene is old enough" if (_age_days(scene_date, today) or 0) < fallback_days else "(searched again at the next run)"))
        if counts.get("quality_not_allowed"):
            sizes = sorted({str(c.get("est_resolution") or c.get("resolution") or "?") + "p" for c in candidates if c.get("verdict") == "quality_not_allowed"})
            bits.append(f"{counts['quality_not_allowed']} outside the profile ({'/'.join(sizes)})")
        if counts.get("not_vr"):
            bits.append(f"{counts['not_vr']} not VR")
        text = "found: " + (", ".join(bits) if bits else "nothing that fits the quality profile")
        age = _age_days(scene_date, today)
        if fallback_days <= 0:
            text += "; accepting a last-resort quality is switched off"
        elif age is not None and age < fallback_days:
            left = fallback_days - age
            text += f"; a 2160p / SD version is accepted as a last resort in {_plural(left, 'day')}"
        return "quality", text + tnote, torrents
    return "other", result or "no result recorded", torrents


def reasons(db, scenes, today=None):
    """{"provider:scene id": {"group", "detail", "torrents"}} for these scenes ([{provider, scene_stashdb_id}], at most 1000)."""
    from routers.settings import get_setting_value  # (here: routers.settings imports half the app)
    import indexer_search
    limits = {**indexer_search.load_size_limits(db), "vr": indexer_search.load_vr_rules(db)["max_bytes"]}
    try:
        fallback_days = int(float(get_setting_value(db, "fallback_resolution_days", "10") or 0))
    except ValueError:
        fallback_days = 0
    out = {}
    with db.connect() as conn:
        for s in scenes[:1000]:
            provider, sid = s.get("provider"), s.get("scene_stashdb_id")
            if not provider or not sid:
                continue
            row = conn.execute("SELECT last_search_result, last_search_details, COALESCE(scene_date, substr(scene_created, 1, 10)) AS day FROM release "
                               "WHERE provider = ? AND scene_stashdb_id = ? AND last_search_result IS NOT NULL ORDER BY last_search_at DESC LIMIT 1",
                               (provider, sid)).fetchone()
            if row is None:
                continue
            try:
                details = json.loads(row["last_search_details"]) if row["last_search_details"] else None
            except ValueError:
                details = None
            group, detail, torrents = classify(row["last_search_result"], details, row["day"], fallback_days, today, limits)
            if row["last_search_result"] == "daily_grab_cap":
                detail = indexer_search.grab_cap_text(db)  # with the limit as it is set now
            out[f"{provider}:{sid}"] = {"group": group, "detail": detail, "torrents": torrents, "result": row["last_search_result"],
                                        "too_large": too_large_results((details or {}).get("candidates"), limits)}
    return out
