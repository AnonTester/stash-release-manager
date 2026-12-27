"""Is a wanted scene in the library already, without this provider's id (v0.274.1)? The other checks compare provider ids, or the releases SRM itself
imported; a file tagged only at ThePornDB was therefore "missing" at StashDB and downloaded again. Here the Stash scenes of the same date (same
studio or same title) are compared with the file fingerprints the provider has for the wanted scene.

check(...) -> {provider scene id: {"match": "owned" | "maybe", "local_id": Stash scene id}}
  owned: a fingerprint matches and the length fits (an exact file hash counts without a length).
  maybe: title, date and studio are the same, but no fingerprint proves it: never downloaded automatically, never linked."""
import logging
import re
import statistics
import time

from file_importer import _provider_endpoint
from release_repo import _normalize_title

logger = logging.getLogger(__name__)

_CACHE_SECONDS = 6 * 3600
_cache = {}  # (provider, scene id) -> (read at, [fingerprints]): the display asks again on every page


def _compact(text):
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _fingerprints(provider_client, provider, scene_id):
    hit = _cache.get((provider, scene_id))
    if hit and time.time() - hit[0] < _CACHE_SECONDS:
        return hit[1]
    found = provider_client.get_scene_fingerprints(scene_id)
    _cache[(provider, scene_id)] = (time.time(), found)
    return found


def _proven(candidate, fingerprints):
    """True when one of the candidate's files is a file the provider knows for the scene."""
    remote = {(f["algorithm"].lower(), f["hash"].lower()) for f in fingerprints if f.get("hash")}
    durations = [f["duration"] for f in fingerprints if f.get("duration")]
    length = statistics.median(durations) if durations else None
    for file in candidate.get("files") or []:
        matched = {fp["type"].lower() for fp in file.get("fingerprints") or [] if (fp["type"].lower(), str(fp.get("value")).lower()) in remote}
        if not matched:
            continue
        if length and file.get("duration"):
            if abs(file["duration"] - length) <= max(15, length * 0.02):
                return True
        elif matched & {"oshash", "md5"}:
            return True
    return False


def check(stash_client, get_provider_client, releases):
    """`releases`: dicts with provider, scene_stashdb_id, title, scene_date, studio_name. Best-effort: a lookup that fails finds nothing."""
    wanted = [r for r in releases if len(str(r.get("scene_date") or "")) == 10]
    if not wanted:
        return {}
    by_date = stash_client.scenes_by_dates(sorted({r["scene_date"] for r in wanted}))
    out, clients = {}, {}
    for release in wanted:
        provider, scene_id = release["provider"], release["scene_stashdb_id"]
        scenes = by_date.get(release["scene_date"]) or []
        if not scenes:
            continue
        try:
            client = clients.get(provider) or clients.setdefault(provider, get_provider_client(provider))
            endpoint = _provider_endpoint(provider, stash_client, client) or stash_client.stashdb_endpoint  # None = StashDB
            if any(s["stash_id"] == scene_id and s["endpoint"] == endpoint for c in scenes for s in c.get("stash_ids") or []):
                continue  # tagged with this very id: the ordinary library check's business
            studio, title = _compact(release.get("studio_name")), _normalize_title(release.get("title"))
            candidates = []
            for c in scenes:
                if not c.get("files") or any(s["endpoint"] == endpoint for s in c.get("stash_ids") or []):
                    continue  # identified as another scene of this provider
                same_studio = bool(studio) and _compact((c.get("studio") or {}).get("name")) == studio
                same_title = bool(title) and _normalize_title(c.get("title")) == title
                if same_studio or same_title:
                    candidates.append((c, same_studio and same_title))
            if not candidates:
                continue
            fingerprints = _fingerprints(client, provider, scene_id)
            proven = next((c for c, _ in candidates if _proven(c, fingerprints)), None)
            likely = next((c for c, both in candidates if both), None)
            if proven or likely:
                out[scene_id] = {"match": "owned" if proven else "maybe", "local_id": (proven or likely)["id"], "endpoint": endpoint}
        except Exception:
            logger.exception("owned check failed for %s scene %s", provider, scene_id)
    return out


def link(stash_client, scene_id, found):
    """Gives the library scene the id of this provider (the existing ids stay). True when it worked."""
    try:
        stash_client.add_scene_stash_id(found["local_id"], found["endpoint"], scene_id)
        return True
    except Exception:
        logger.exception("couldn't add the id %s to library scene %s", scene_id, found["local_id"])
        return False
