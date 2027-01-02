"""Library > Incomplete metadata (v0.338.0): scenes that carry a provider id but not what the provider has for it.

Found live: 34 of 62 scenes imported by this sidecar kept the title Stash made of the file name ("Kimber - 2013-09-23 WEBDL-") next to a correct provider id,
studio, performers and description; 8 had no studio at all. This lists such scenes (title still the file name, no studio, no date) and re-scrapes them --
FILL ONLY: what is missing is set (title when it is still the file-name one, date, description, studio, performers, tags, and the cover when the title was
automatic); nothing anybody chose is replaced. Reading is free, writing happens only on "Re-scrape".
"""
import logging

import file_importer

logger = logging.getLogger(__name__)

PAGE = 500
_QUERY = """
query($f: FindFilterType, $sf: SceneFilterType) {
  findScenes(filter: $f, scene_filter: $sf) {
    count
    scenes { id title date details studio { id name } performers { id } tags { id } stash_ids { endpoint stash_id } files { basename path } }
  }
}
"""
_HAS_ID = {"stash_id_count": {"value": 0, "modifier": "GREATER_THAN"}}


def _provider_id(stash, scene):
    """(provider key, endpoint or None for StashDB, stash id) of the provider id this tool can scrape, StashDB first; None when the scene has none."""
    ids = {i["endpoint"]: i["stash_id"] for i in scene.get("stash_ids") or []}
    if stash.stashdb_endpoint in ids:
        return "stashdb", None, ids[stash.stashdb_endpoint]
    if stash.theporndb_endpoint in ids:
        return "theporndb", stash.theporndb_endpoint, ids[stash.theporndb_endpoint]
    return None


def reasons_of(scene):
    """Why the scene counts as incomplete: a list of short texts, empty when it is complete."""
    files = scene.get("files") or []
    basename = files[0].get("basename") if files else ""
    reasons = []
    if file_importer._title_is_automatic(scene.get("title"), basename):
        reasons.append("the title is the file name" if (scene.get("title") or "").strip() else "no title")
    if not scene.get("studio"):
        reasons.append("no studio")
    if not scene.get("date"):
        reasons.append("no date")
    return reasons


def scan(stash):
    """[{id, title, studio, date, provider, reasons, path}] of the scenes with a scrapable provider id that are incomplete, newest first."""
    found, page, total = [], 1, None
    while total is None or (page - 1) * PAGE < total:
        data = stash._graphql(_QUERY, {"f": {"page": page, "per_page": PAGE, "sort": "created_at", "direction": "DESC"}, "sf": _HAS_ID})["findScenes"]
        total = data["count"]
        for scene in data["scenes"]:
            ref = _provider_id(stash, scene)
            reasons = reasons_of(scene)
            if ref and reasons:
                found.append({"id": str(scene["id"]), "title": scene.get("title") or "", "studio": (scene.get("studio") or {}).get("name"), "date": scene.get("date"),
                              "provider": ref[0], "reasons": reasons, "path": ((scene.get("files") or [{}])[0]).get("path") or ""})
        page += 1
    return found


def _scene(stash, scene_id):
    return stash._graphql("query($id: ID!) { findScene(id: $id) { id title date details studio { id name } performers { id } tags { id } stash_ids { endpoint stash_id } "
                          "files { basename path } } }", {"id": str(scene_id)}).get("findScene")


def repair(stash, scene_ids):
    """Re-scrapes the given scenes, fill only. Returns {"results": [{id, ok, error?, remaining}]}; a failing scene does not stop the others."""
    results = []
    for sid in scene_ids:
        try:
            scene = _scene(stash, sid)
            ref = _provider_id(stash, scene) if scene else None
            if not scene:
                results.append({"id": str(sid), "ok": False, "error": "Stash has no scene with this id any more"})
                continue
            if not ref:
                results.append({"id": str(sid), "ok": False, "error": "the scene has no StashDB / ThePornDB id"})
                continue
            _provider, endpoint, stash_id = ref
            scraped = stash.scrape_scene_by_stashdb_id(stash_id, endpoint)
            if not scraped:
                results.append({"id": str(sid), "ok": False, "error": "the provider no longer has this scene"})
                continue
            files = scene.get("files") or []
            facts = {"title_is_auto": file_importer._title_is_automatic(scene.get("title"), files[0].get("basename") if files else ""),
                     "date": scene.get("date"), "details": scene.get("details"), "has_studio": bool(scene.get("studio")),
                     "has_performers": bool(scene.get("performers")), "has_tags": bool(scene.get("tags"))}
            stash.retag_scene(scene["id"], scraped, stash_id, create_missing_performers=True, endpoint=endpoint, keep_other_endpoints=True,
                              create_missing_studios=True, fill_only=facts)
            now = _scene(stash, sid)
            remaining = reasons_of(now) if now else []
            results.append({"id": str(sid), "ok": not remaining, "remaining": remaining, "title": (now or {}).get("title")})
        except Exception as e:
            logger.exception("metadata repair: scene %s failed", sid)
            results.append({"id": str(sid), "ok": False, "error": f"{type(e).__name__}: {e}"})
    return {"results": results}
