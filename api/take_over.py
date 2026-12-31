"""Choosing a provider scene field by field (v0.325.0): "That's it" shows what the provider has, what the scene has now and what will be saved, and
only that is written. Before, the scene was overwritten outright -- own tags and performers the provider does not list were lost.

preview() builds the three columns, filename() the name a rename would give the chosen values, apply() writes the choice. The browser only says
WHICH values it wants: performers, tags, studio, cover and ids are looked up again here; title, date and description are free text."""
import logging
import os
import re
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

_SCENE_QUERY = """
query($id: ID!) {
  findScene(id: $id) {
    id title date details
    studio { id name stash_ids { endpoint stash_id } }
    performers { id name }
    tags { id name }
    stash_ids { endpoint stash_id }
    files { id path width height duration }
  }
}
"""
_TEXT_FIELDS = ("title", "date", "details")


def _load(stash, scene_id, endpoint, stash_id):
    """(the scene as Stash has it, the provider's scene). RuntimeError with a reason the user can read."""
    scene = stash._graphql(_SCENE_QUERY, {"id": str(scene_id)}).get("findScene")
    if not scene:
        raise RuntimeError("Stash has no scene with this id any more")
    scraped = stash.scrape_scene_by_stashdb_id(stash_id, endpoint)
    if not scraped:
        raise RuntimeError(f"The metadata provider no longer has scene {stash_id}")
    return scene, scraped


def _same(name):
    return "".join(c for c in (name or "").casefold() if c.isalnum())


def _entries(current, found):
    """Performers or tags: what the scene has and what the provider lists, one entry each. Preselected: everything the scene has, plus what the provider
    lists and Stash already knows; something that would have to be created is not."""
    out = {str(c["id"]): {"key": str(c["id"]), "id": str(c["id"]), "name": c["name"], "current": True, "new": False, "scraped": None} for c in current}
    by_name = {_same(e["name"]): e for e in out.values()}
    for f in found:
        stored = str(f["stored_id"]) if f.get("stored_id") else None
        entry = out.get(stored) if stored else by_name.get(_same(f.get("name")))
        if entry is None:
            key = stored or f"new:{f.get('remote_site_id') or f.get('name')}"
            entry = out.setdefault(key, {"key": key, "id": stored, "name": f.get("name"), "current": False, "new": False, "scraped": f})
        entry["new"] = True
        entry["scraped"] = f
    for e in out.values():
        e["known"] = bool(e["id"])
        e["checked"] = e["current"] or e["known"]
    return sorted(out.values(), key=lambda e: (not e["current"], (e["name"] or "").casefold()))


def _studio(stash, scene, scraped):
    current, found = scene.get("studio"), scraped.get("studio")
    new_id = None
    if found:
        new_id = str(found["stored_id"]) if found.get("stored_id") else stash.find_studio_id_by_name(found.get("name"))
    return {"current": current["name"] if current else None, "current_id": str(current["id"]) if current else None,
            "new": found.get("name") if found else None, "new_id": str(new_id) if new_id else None, "new_known": bool(new_id),
            "default": "new" if new_id else "current"}


def _endpoint_name(stash, endpoint):
    if endpoint == stash.stashdb_endpoint:
        return "StashDB"
    if endpoint == stash.theporndb_endpoint:
        return "ThePornDB"
    return urlparse(endpoint).hostname or endpoint


def _ids(stash, scene, endpoint, stash_id):
    """The chosen id, and every id the scene has. The same provider's old id cannot be kept next to the new one; ids of other providers stay."""
    out = [{"key": f"{endpoint}|{stash_id}", "endpoint": endpoint, "stash_id": stash_id, "label": _endpoint_name(stash, endpoint),
            "new": True, "current": False, "checked": True}]
    for s in scene["stash_ids"]:
        key = f"{s['endpoint']}|{s['stash_id']}"
        if key == out[0]["key"]:
            out[0]["current"] = True
            continue
        out.append({"key": key, "endpoint": s["endpoint"], "stash_id": s["stash_id"], "label": _endpoint_name(stash, s["endpoint"]),
                    "new": False, "current": True, "checked": s["endpoint"] != endpoint})
    return out


def _build(stash, scene, scraped, endpoint, stash_id):
    fields = []
    for key in _TEXT_FIELDS:
        current, new = scene.get(key) or "", scraped.get(key) or ""
        fields.append({"key": key, "current": current, "new": new, "default": "new" if new else "current"})
    return {"fields": fields, "studio": _studio(stash, scene, scraped),
            "performers": _entries(scene.get("performers") or [], scraped.get("performers") or []),
            "tags": _entries(scene.get("tags") or [], scraped.get("tags") or []),
            "ids": _ids(stash, scene, endpoint, stash_id),
            "cover": {"new": scraped.get("image"), "default": "new" if scraped.get("image") else "current"}}


def default_choice(data):
    return {**{f["key"]: f[f["default"]] for f in data["fields"]}, "studio": data["studio"]["default"], "cover": data["cover"]["default"],
            "performers": [e["key"] for e in data["performers"] if e["checked"]], "tags": [e["key"] for e in data["tags"] if e["checked"]],
            "ids": [e["key"] for e in data["ids"] if e["checked"]]}


def _name_for(organizer, scene, data, choice):
    """{current, new, reason, item}: the file name the chosen values give, by the same naming function Organize uses. `item` is what a rename moves."""
    files = scene.get("files") or []
    current = files[0]["path"].rsplit("/", 1)[1] if files else ""
    result = {"current": current, "new": None, "reason": None, "item": None}
    studio = data["studio"]
    if len(files) != 1:
        result["reason"] = "the scene has several files"
    elif not files[0]["path"].startswith(organizer._root() + "/scenes/"):
        result["reason"] = "only files in the scenes folder are renamed here"
    elif not choice.get("title") or not choice.get("date"):
        result["reason"] = "a name needs a title and a date"
    else:
        if choice.get("studio") == "new" and studio["new"]:
            folder = studio["new"]
        else:
            folder = organizer._studio_folder_name(scene["studio"]) if scene.get("studio") else None
        if not folder:
            result["reason"] = "a name needs a studio"
        else:
            picked = set(choice.get("tags") or [])
            tags = [{"name": e["name"]} for e in data["tags"] if e["key"] in picked]
            path = organizer.expected_path({"title": choice["title"], "date": choice["date"], "tags": tags}, files[0], folder)
            result["new"] = path[len(organizer._root()):].lstrip("/")
            if path == files[0]["path"]:
                result["reason"] = "the file already has this name"
            else:
                result["item"] = {"scene_id": str(scene["id"]), "file_id": files[0]["id"], "studio_id": studio["current_id"], "title": choice["title"],
                                  "date": choice["date"], "stashdb_id": None, "path": files[0]["path"], "new_path": path, "check": "chosen by you",
                                  "duplicate": False}
    result["current"] = files[0]["path"][len(organizer._root()):].lstrip("/") if len(files) == 1 else current
    return result


def _public(name):
    return {k: name[k] for k in ("current", "new", "reason")} | {"possible": name["item"] is not None}


def preview(stash, organizer, scene_id, endpoint, stash_id):
    scene, scraped = _load(stash, scene_id, endpoint, stash_id)
    data = _build(stash, scene, scraped, endpoint, stash_id)
    filename = _public(_name_for(organizer, scene, data, default_choice(data)))
    for key in ("performers", "tags"):
        data[key] = [{k: v for k, v in e.items() if k != "scraped"} for e in data[key]]
    return {**data, "scene_id": str(scene_id), "provider": _endpoint_name(stash, endpoint), "filename": filename}


def filename(stash, organizer, scene_id, endpoint, stash_id, choice):
    scene, scraped = _load(stash, scene_id, endpoint, stash_id)
    return _public(_name_for(organizer, scene, _build(stash, scene, scraped, endpoint, stash_id), choice))


def apply(stash, organizer, scene_id, endpoint, stash_id, choice, backup=None):
    """Writes the choice. {"title", "took_id", "renamed", "rename_problem"}; RuntimeError with a reason when nothing was written."""
    scene, scraped = _load(stash, scene_id, endpoint, stash_id)
    data = _build(stash, scene, scraped, endpoint, stash_id)
    date = (choice.get("date") or "").strip()
    if date and not re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", date):
        raise RuntimeError(f"“{date}” is not a date (YYYY-MM-DD)")
    picked_ids = set(choice.get("ids") or [])
    ids = [{"endpoint": e["endpoint"], "stash_id": e["stash_id"]} for e in data["ids"] if e["key"] in picked_ids]
    if len({i["endpoint"] for i in ids}) != len(ids):
        raise RuntimeError("a scene can have only one id per provider")
    took_id = any(i["endpoint"] == endpoint and i["stash_id"] == stash_id for i in ids)
    if took_id:
        holder = stash.find_scene_by_stashdb_id(stash_id, endpoint)
        if holder and str(holder["id"]) != str(scene_id):
            raise RuntimeError(f"Scene id {stash_id} is already claimed by local scene {holder['id']} \"{holder['title']}\"")
    if backup:
        backup()
    update = {"id": str(scene_id), "title": (choice.get("title") or "").strip(), "date": date, "details": choice.get("details") or "", "stash_ids": ids}
    studio, found = data["studio"], scraped.get("studio")
    if choice.get("studio") == "new" and studio["new"]:
        update["studio_id"] = studio["new_id"] or stash.create_studio(found["name"], endpoint, found.get("remote_site_id"))
    for key, field, create in (("performers", "performer_ids", lambda f: stash.create_performer_from_scraped(f, endpoint)),
                               ("tags", "tag_ids", lambda f: stash.ensure_tag(f["name"]))):
        picked = set(choice.get(key) or [])
        update[field] = [e["id"] or str(create(e["scraped"])) for e in data[key] if e["key"] in picked]
    if choice.get("cover") == "new" and data["cover"]["new"]:
        update["cover_image"] = data["cover"]["new"]
    stash.update_scene(update)
    result = {"title": update["title"], "took_id": took_id, "renamed": False, "rename_problem": None}
    if choice.get("rename"):
        result.update(_rename(stash, organizer, scene_id, data, {**choice, "title": update["title"], "date": date}))
    return result


def _rename(stash, organizer, scene_id, data, choice):
    """Renames / moves the file to the saved values. A problem is told, what was saved stays."""
    try:
        scene = stash._graphql(_SCENE_QUERY, {"id": str(scene_id)})["findScene"]
        name = _name_for(organizer, scene, data, choice)
        if name["item"] is None:
            return {"rename_problem": name["reason"]}
        blocked = organizer.renamer_guard(False) or organizer.queue_guard(False)
        if blocked:
            return {"rename_problem": blocked["error"]}
        if os.path.exists(organizer.to_local(name["item"]["new_path"])):
            return {"rename_problem": "a file with the new name exists already"}
        moved = organizer._organize_items([name["item"]], "(chosen by you)")
        if moved["failed"]:
            return {"rename_problem": moved["failed"][0]["reason"]}
        return {"renamed": True}
    except Exception as e:  # noqa: BLE001
        logger.exception("take over: scene %s could not be renamed", scene_id)
        return {"rename_problem": f"{type(e).__name__}: {e}"}
