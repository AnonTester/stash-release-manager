"""A movie in PARTS (v0.335.0): old rips lie in Stash as DVD1 / DVD2 or part 1 / part 2. Such a file holds several scenes of the movie, so no single
StashDB scene is right for it: it gets a name, the order in the group, studio, date and the performers of what is in it -- never a StashDB id.

Which StashDB scenes lie in which part is kept (group_part_scene), so that they count as owned in the StashDB check of the group.
Whether a group is a movie in parts is read from the file names and lengths (is_in_parts) unless the user said it (group_parts_mode)."""
import json
import os
import re
import statistics
import time

PART_NAME = re.compile(r"(?i)(?:^|[\s._\-\[(])(?:cd|dvd|dis[ck]|part|pt)[\s._\-]?0?(\d{1,2}|[a-d])(?=$|[\s._\-\])])")
MIN_PART_MINUTES = 50  # files named "part N" that are shorter are usually single scenes (20-45 min); a DVD of a movie is longer
MODES = ("parts", "scenes")
_BLOCK = re.compile(r"\n*Scenes in this part:\n(?:- [^\n]*(?:\n|$))*")


def part_number(file_name):
    """'Film (2011) - part 2 DVD-480p.mp4' -> 2, '... DVD1.avi' -> 1, '... cd b' -> 2; None without one. The last one in the name counts."""
    hits = PART_NAME.findall(os.path.splitext(file_name or "")[0])
    if not hits:
        return None
    last = hits[-1].lower()
    return int(last) if last.isdigit() else ord(last) - ord("a") + 1


def is_in_parts(scene_list, mode=None):
    """`scene_list` as in film_groups._entry()."""
    files = [s for s in scene_list if s["file"]]
    if len(files) < 2:
        return False
    if mode in MODES:
        return mode == "parts"
    return all(part_number(s["file"]) for s in files) and statistics.median(s["minutes"] for s in files) >= MIN_PART_MINUTES


def modes(db):
    with db.connect() as conn:
        return {r["group_id"]: r["mode"] for r in conn.execute("SELECT group_id, mode FROM group_parts_mode")}


def set_mode(db, group_id, mode):
    if mode not in MODES:
        raise ValueError("unknown mode")
    with db.connect() as conn:
        conn.execute("INSERT INTO group_parts_mode (group_id, mode) VALUES (?, ?) ON CONFLICT(group_id) DO UPDATE SET mode = excluded.mode", (str(group_id), mode))


def contents(db, group):
    """{stashdb scene id: local scene id} of what was ticked as lying in a part; a part that left the group does not count."""
    here = {str(s["id"]) for s in group["scene_list"]}
    with db.connect() as conn:
        rows = conn.execute("SELECT scene_id, stashdb_id FROM group_part_scene WHERE group_id = ?", (str(group["id"]),)).fetchall()
    return {r["stashdb_id"]: r["scene_id"] for r in rows if r["scene_id"] in here}


def rows_of(db, group_id):
    with db.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT scene_id, stashdb_id FROM group_part_scene WHERE group_id = ?", (str(group_id),))]


def set_rows(db, group_id, rows, scene_ids=None):
    """Replaces the rows of the group (only those of `scene_ids` when given)."""
    with db.connect() as conn:
        if scene_ids is None:
            conn.execute("DELETE FROM group_part_scene WHERE group_id = ?", (str(group_id),))
        else:
            conn.executemany("DELETE FROM group_part_scene WHERE group_id = ? AND scene_id = ?", [(str(group_id), str(s)) for s in scene_ids])
        conn.executemany("INSERT OR IGNORE INTO group_part_scene (group_id, scene_id, stashdb_id) VALUES (?, ?, ?)",
                         [(str(group_id), str(r["scene_id"]), str(r["stashdb_id"])) for r in rows])


def mark_owned(db, group, check):
    """The scenes of a StashDB check that lie in a part of this group are owned. Changes and returns `check`."""
    inside = contents(db, group)
    order = {str(p["id"]): p["part"] for p in parts(group)}
    for c in check["scenes"]:
        if c["id"] in inside:
            c["owned"], c["in_part"] = True, order.get(inside[c["id"]])
    return check


def parts(group):
    """The files of the group in their order: [{id, file, minutes, title, part, name, performers}]; `name` = the title we propose."""
    rows = sorted((s for s in group["scene_list"] if s["file"]), key=lambda s: (part_number(s["file"]) or 99, s["file"].lower()))
    numbers = [part_number(s["file"]) for s in rows]
    plain = None in numbers or len(set(numbers)) != len(numbers)  # no or double numbers: just counted
    return [{**s, "part": i if plain else numbers[i - 1], "name": f"{group['name']} – Part {i if plain else numbers[i - 1]}"} for i, s in enumerate(rows, 1)]


def suggest(part_rows, scenes):
    """{local scene id: [stashdb ids]} by length: the scenes one after the other over the parts. Only when both are about equally long."""
    have, known = sum(p["minutes"] for p in part_rows), sum(c["minutes"] or 0 for c in scenes)
    if not have or not known or not all(c["minutes"] for c in scenes) or not 0.9 <= known / have <= 1.1:
        return {}
    out, at, ends, total = {}, 0.0, [], 0.0
    for p in part_rows:
        total += p["minutes"]
        ends.append((total, p["id"]))
    for c in scenes:
        middle = (at + c["minutes"] / 2) * have / known
        out.setdefault(next((pid for end, pid in ends if middle <= end), ends[-1][1]), []).append(c["id"])
        at += c["minutes"]
    return out


def details_with(details, scenes):
    """The description with (or, without scenes, free of) the list of what is in the part; the rest of the text stays."""
    rest = _BLOCK.sub("\n", details or "").strip()
    if not scenes:
        return rest
    lines = "\n".join(f"- {' '.join(str(s.get('title') or '?').split())}" + (f" ({round(s['minutes'])} min)" if s.get("minutes") else "") for s in scenes)
    return (rest + "\n\n" if rest else "") + "Scenes in this part:\n" + lines


def apply(db, stash_client, group, items, data_dir):
    """items: [{scene_id, title, performer_ids, scenes: [{id, title, minutes}]}] in the order of the parts. Sets title, order in the group, performers
    (the ticked ones + those of the ticked StashDB scenes; one Stash does not have yet is created as at an import) and the scene list in the
    description; studio and date of the group only where the part has none. Everything else stays, no StashDB id is set. Backup first.
    Returns {"backup", "applied": [{scene_id, snapshot}], "contents": the rows before, "errors"}."""
    import film_groups
    here = {str(s["id"]) for s in group["scene_list"]}
    items = [i for i in items if str(i.get("scene_id")) in here]
    if not items or len({str(i["scene_id"]) for i in items}) != len(items):
        return {"error": "nothing to apply"}
    snaps = {str(i["scene_id"]): film_groups.snapshot(stash_client, i["scene_id"]) for i in items}
    before = rows_of(db, group["id"])
    backup = os.path.join(data_dir, f"group_parts_{group['id']}_{time.strftime('%Y%m%d-%H%M%S')}.json")
    with open(backup, "w", encoding="utf-8") as fh:
        json.dump({"group": group["id"], "name": group["name"], "scenes": snaps, "contents": before}, fh, ensure_ascii=False, indent=1)
    if not os.path.exists(backup) or os.path.getsize(backup) == 0:
        return {"error": "the backup file could not be written -- nothing was changed"}
    cast, created = {}, {}  # stashdb scene id -> local performer ids; stashdb performer id -> the local one made here

    def cast_of(stashdb_id):
        if stashdb_id not in cast:
            scraped = stash_client.scrape_scene_by_stashdb_id(stashdb_id)
            if not scraped:
                raise RuntimeError(f"StashDB does not give scene {stashdb_id}")
            ids = []
            for p in scraped.get("performers") or []:
                remote = p.get("remote_site_id")
                if p.get("stored_id"):
                    ids.append(str(p["stored_id"]))
                elif remote:
                    if remote not in created:
                        created[remote] = str(stash_client.create_performer_from_scraped(p))
                    ids.append(created[remote])
            cast[stashdb_id] = ids
        return cast[stashdb_id]

    applied, errors = [], []
    for index, i in enumerate(items, 1):
        sid, snap, scenes = str(i["scene_id"]), snaps[str(i["scene_id"])], i.get("scenes") or []
        try:
            people = [str(p) for p in i.get("performer_ids") or []] + [p for s in scenes for p in cast_of(s["id"])]
            others = [g for g in snap["groups"] if str(g["group_id"]) != str(group["id"])]
            change = {"id": sid, "title": (i.get("title") or "").strip() or snap["title"], "performer_ids": list(dict.fromkeys(people)),
                      "details": details_with(snap["details"], scenes), "groups": others + [{"group_id": str(group["id"]), "scene_index": index}]}
            if group.get("studio_id") and not snap["studio_id"]:
                change["studio_id"] = group["studio_id"]
            if group.get("date") and not snap["date"]:
                change["date"] = group["date"]
            stash_client._graphql("mutation($i: SceneUpdateInput!) { sceneUpdate(input: $i) { id } }", {"i": change})
            set_rows(db, group["id"], [{"scene_id": sid, "stashdb_id": s["id"]} for s in scenes], scene_ids=[sid])
            applied.append({"scene_id": sid, "snapshot": snap})
        except Exception as e:  # noqa: BLE001
            errors.append({"scene_id": sid, "error": f"{type(e).__name__}: {e}"})
    return {"ok": True, "backup": os.path.basename(backup), "applied": applied, "contents": before, "errors": errors}


def undo(db, stash_client, group_id, applied, rows):
    import film_groups
    for a in applied:
        film_groups.restore_snapshot(stash_client, a["scene_id"], a["snapshot"])
    set_rows(db, group_id, rows)
    return {"ok": True, "restored": len(applied)}


def local_people(stash_client, people):
    """ThePornDB performers of a movie -> ([{id, name}] that Stash has, [names it does not have])."""
    by_id, by_name = stash_client.local_performer_lookup()
    found, missing = {}, []
    for p in people:
        parent = p.get("parent") if isinstance(p.get("parent"), dict) else {}
        name = parent.get("name") or p.get("name") or ""
        keys = ["".join(ch for ch in n.lower() if ch.isalnum()) for n in (name, p.get("name") or "")]
        local = next((x for x in (by_id.get(parent.get("id")), by_id.get(p.get("id")), *(by_name.get(k) for k in keys if k)) if x), None)
        if local:
            found.setdefault(str(local), {"id": str(local), "name": name})
        elif name:
            missing.append(name)
    return list(found.values()), missing
