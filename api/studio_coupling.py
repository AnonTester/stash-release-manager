"""Coupled studios (v0.321.0): the same video sold by two studios is not "missing" at the second one.

A studio and its sub-studios (Stash's own hierarchy) are coupled; further pairs are set by the user (`studio_link`). StashDB often lists one video
under both, with another id and a date a year apart, so the library has it while the other entry shows as missing and could be downloaded again.
`run()` finds those entries for the scenes the library holds and records them in `scene_alias` (kind 'coupled', see scene_alias.py), which every
in-library check already honours. Nothing in Stash changes, and aliases the user made are never touched.

An entry counts only with proof:
  fingerprint  the file's fingerprint is registered (exactly, not just a similar picture) at the other studio's entry and the length fits
  cast         the other studio's entry (a release SRM knows) has the same title and the same performers
The title alone is not enough: a series often repeats one title for many different scenes."""
import json
import logging
import threading

import release_repo
import scene_alias
import shared_fingerprint
from library_import import _with_retry

logger = logging.getLogger(__name__)

KIND = "coupled"
_BATCH = 40

_state = {"running": False, "done": 0, "total": 0, "error": None, "found": None}
_lock = threading.Lock()

_STUDIOS = "query { findStudios(filter: {per_page: -1}) { studios { id name aliases scene_count parent_studio { id } stash_ids { endpoint stash_id } } } }"
_SCENES = """query($ids: [ID!]) { findScenes(scene_filter: {studios: {value: $ids, modifier: INCLUDES}}, filter: {per_page: -1}) { scenes {
  id title studio { id } performers { name stash_ids { endpoint stash_id } } stash_ids { endpoint stash_id }
  files { duration fingerprints { type value } } } } }"""


def _key(text):
    return "".join(ch for ch in (text or "").lower() if ch.isalnum())


def links(db):
    with db.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM studio_link ORDER BY lower(a_name), lower(b_name)")]


def link(db, a_id, a_name, b_id, b_name):
    if str(a_id) == str(b_id):
        return {"error": "pick two different studios"}
    (a_id, a_name), (b_id, b_name) = sorted([(str(a_id), a_name), (str(b_id), b_name)])
    with db.connect() as conn:
        conn.execute("INSERT OR REPLACE INTO studio_link (a_id, b_id, a_name, b_name) VALUES (?, ?, ?, ?)", (a_id, b_id, a_name, b_name))
    return {"ok": True}


def unlink(db, a_id, b_id):
    a_id, b_id = sorted([str(a_id), str(b_id)])
    with db.connect() as conn:
        conn.execute("DELETE FROM studio_link WHERE a_id = ? AND b_id = ?", (a_id, b_id))
    return {"ok": True}


def refuse(db, scene_id):
    """The user says this entry is not the video the library has: the alias goes and is not recorded again."""
    with db.connect() as conn:
        conn.execute("INSERT OR IGNORE INTO studio_coupling_no (scene_id) VALUES (?)", (str(scene_id),))
        if conn.execute("DELETE FROM scene_alias WHERE kind = ? AND alias_scene_id = ?", (KIND, str(scene_id))).rowcount:
            _missing_again(conn, str(scene_id))
    return {"ok": True}


def _missing_again(conn, scene_id):
    """The release search marks whatever the library has as 'imported'; an entry that no longer counts goes back to the catalog."""
    conn.execute("UPDATE release SET status = 'backlog', imported_at = NULL WHERE provider = 'stashdb' AND scene_stashdb_id = ? AND status = 'imported'", (scene_id,))


def groups(studios, pairs):
    """[set of local studio ids]: parent/child edges and the user's pairs, only groups of two or more."""
    root = {s["id"]: s["id"] for s in studios}

    def find(x):
        while root[x] != x:
            root[x] = root[root[x]]
            x = root[x]
        return x

    def join(a, b):
        if a in root and b in root:
            root[find(a)] = find(b)

    for s in studios:
        if s.get("parent_studio"):
            join(s["id"], s["parent_studio"]["id"])
    for p in pairs:
        join(p["a_id"], p["b_id"])
    out = {}
    for sid in root:
        out.setdefault(find(sid), set()).add(sid)
    return [g for g in out.values() if len(g) > 1]


def _cast(names):
    return frozenset(_key(n) for n in names if _key(n))


def match(db, stash, stashdb, progress=lambda done, total: None):
    """{StashDB scene id: {local_id, via, how, title, studio_stashdb_id, performers}} for the entries at a coupled studio of a scene the library has."""
    endpoint = stash.stashdb_endpoint
    studios = stash._graphql(_STUDIOS, {})["findStudios"]["studios"]
    by_id = {s["id"]: s for s in studios}
    found_groups = groups(studios, links(db))
    group_of = {sid: n for n, g in enumerate(found_groups) for sid in g}
    # a studio name a provider uses -> [local studio ids] (names and aliases)
    named = {}
    for sid in group_of:
        for name in [by_id[sid]["name"], *(by_id[sid].get("aliases") or [])]:
            named.setdefault(_key(name), []).append(sid)
    if not group_of:
        return {}
    scenes = stash._graphql(_SCENES, {"ids": sorted(group_of)})["findScenes"]["scenes"]
    scenes = [s for s in scenes if s.get("studio") and s["studio"]["id"] in group_of and s.get("files")]
    owned = {x["stash_id"] for s in scenes for x in s["stash_ids"] if x["endpoint"] == endpoint}

    def other_studio(scene, name):
        """The id of the studio called `name` when it is coupled with the scene's studio and is not that studio."""
        mine = scene["studio"]["id"]
        return next((i for i in named.get(_key(name), []) if i != mine and group_of[i] == group_of[mine]), None)

    def studio_box_id(sid):
        return next((x["stash_id"] for x in by_id[sid].get("stash_ids") or [] if x["endpoint"] == endpoint), None)

    def entry(scene, sid, how, title):
        return {"local_id": str(scene["id"]), "via": by_id[scene["studio"]["id"]]["name"], "how": how, "title": title, "studio": by_id[sid]["name"],
                "studio_stashdb_id": studio_box_id(sid),
                "performers": [x["stash_id"] for p in scene.get("performers") or [] for x in p.get("stash_ids") or [] if x["endpoint"] == endpoint]}

    out = {}
    # 1) by fingerprint
    rows = []
    for s in scenes:
        fps = [{"hash": x["value"], "algorithm": x["type"].upper()} for f in s["files"] for x in f.get("fingerprints") or [] if x["type"] in ("oshash", "phash", "md5")]
        if fps:
            rows.append((s, fps))
    for i in range(0, len(rows), _BATCH):
        progress(i, len(rows))
        chunk = rows[i:i + _BATCH]
        results = _with_retry(stashdb.find_scenes_by_fingerprints, [r[1] for r in chunk])
        wanted = []
        for (scene, fps), matches in zip(chunk, results):
            cands = []
            for m in matches or []:
                sid = other_studio(scene, (m.get("studio") or {}).get("name"))
                if sid and m["id"] not in owned:
                    cands.append((m, sid))
            if cands:
                wanted.append((scene, fps, cands))
        if not wanted:
            continue
        lengths = _with_retry(stashdb.scene_durations, sorted({m["id"] for _, _, cands in wanted for m, _ in cands}))
        for scene, fps, cands in wanted:
            fitting = [(m, sid) for m, sid in cands if any(shared_fingerprint.fits(f.get("duration"), lengths.get(m["id"])) for f in scene["files"])]
            if not fitting:
                continue
            # (the tag argument of split_exact() counts as exact by itself: there is none here)
            exact, _ = shared_fingerprint.split_exact(_Strict(stashdb), [(x["algorithm"], x["hash"]) for x in fps], [m for m, _ in fitting], None)
            for m, sid in fitting:
                if m in exact:
                    out.setdefault(m["id"], entry(scene, sid, "fingerprint", m.get("title")))
    progress(len(rows), len(rows))
    # 2) same title and same performers as a release SRM knows at a coupled studio
    mine = {}
    for s in scenes:
        cast, title = _cast(p["name"] for p in s.get("performers") or []), release_repo._normalize_title(s.get("title"))
        if cast and title:
            mine.setdefault((group_of[s["studio"]["id"]], title, cast), s)
    with db.connect() as conn:
        releases = conn.execute("SELECT scene_stashdb_id AS id, title, studio_name, cast_names FROM release WHERE provider = 'stashdb' AND cast_names IS NOT NULL "
                                "GROUP BY scene_stashdb_id").fetchall()
    for r in releases:
        if r["id"] in owned or r["id"] in out:
            continue
        cast, title = _cast((r["cast_names"] or "").split("|")), release_repo._normalize_title(r["title"])
        for sid in named.get(_key(r["studio_name"]), []):
            scene = mine.get((group_of[sid], title, cast))
            if scene and scene["studio"]["id"] != sid:
                out[r["id"]] = entry(scene, sid, "title and performers", r["title"])
                break
    return out


class _Strict:
    """split_exact() keeps a candidate whose fingerprints cannot be read (safe for a review list). Here a match hides a scene, so it must be proven."""
    def __init__(self, client):
        self.client = client

    def get_scene_fingerprints(self, scene_id):
        try:
            return self.client.get_scene_fingerprints(scene_id)
        except Exception:  # noqa: BLE001
            logger.exception("coupled studios: fingerprints of %s could not be read", scene_id)
            return []


def store(db, found):
    """Replaces the coupled aliases by `found`; an alias of another kind (made by the user) keeps its row. Returns how many are recorded."""
    with db.connect() as conn:
        before = {r["alias_scene_id"] for r in conn.execute("SELECT alias_scene_id FROM scene_alias WHERE kind = ?", (KIND,))}
        conn.execute("DELETE FROM scene_alias WHERE kind = ?", (KIND,))
        for scene_id in before - set(found):
            _missing_again(conn, scene_id)
        taken = {r["alias_scene_id"] for r in conn.execute("SELECT alias_scene_id FROM scene_alias WHERE provider = 'stashdb'")}
        taken |= {r["scene_id"] for r in conn.execute("SELECT scene_id FROM studio_coupling_no")}
    n = 0
    for scene_id, x in found.items():
        if scene_id in taken:
            continue
        scene_alias.add(db, scene_id, x["local_id"], title=x.get("title"), studio_stashdb_id=x.get("studio_stashdb_id"), performer_stashdb_ids=x.get("performers"),
                        note=json.dumps({"via": x["via"], "how": x["how"], "studio": x["studio"]}), kind=KIND)
        n += 1
    return n


def matches(db):
    """The recorded entries for the dialog."""
    out = []
    for r in scene_alias.list_all(db):
        if r.get("kind") != KIND:
            continue
        try:
            note = json.loads(r.get("note") or "{}")
        except ValueError:
            note = {}
        out.append({"scene_id": r["alias_scene_id"], "local_id": r["local_scene_id"], "title": r.get("title"), **note})
    return out


def via_map(db, ids):
    """{StashDB scene id: studio the library has it under} for the ids that are coupled matches."""
    wanted = set(ids)
    if not wanted:
        return {}
    try:
        return {m["scene_id"]: m.get("via") for m in matches(db) if m["scene_id"] in wanted}
    except Exception:  # noqa: BLE001 -- only the words of a badge
        logger.exception("coupled studios: could not be read")
        return {}


def status():
    return dict(_state)


def run(db, stash, stashdb):
    """One full pass; returns how many entries are recorded. A failed pass keeps what was recorded before."""
    if not _lock.acquire(blocking=False):
        return None
    _state.update(running=True, done=0, total=0, error=None)
    try:
        found = match(db, stash, stashdb, progress=lambda done, total: _state.update(done=done, total=total))
        _state["found"] = store(db, found)
        with db.connect() as conn:
            conn.execute("INSERT INTO organize_state (key, value) VALUES ('coupled_at', datetime('now')) ON CONFLICT(key) DO UPDATE SET value = excluded.value")
        return _state["found"]
    except Exception as e:  # noqa: BLE001
        logger.exception("coupled studios: check failed")
        _state["error"] = f"{type(e).__name__}: {e}"
        return None
    finally:
        _state["running"] = False
        _lock.release()


def overview(db, stash):
    """For the dialog: the studios to choose from, the pairs set by hand, the groups in force and the recorded entries."""
    studios = stash._graphql(_STUDIOS, {})["findStudios"]["studios"]
    by_id = {s["id"]: s for s in studios}
    pairs = links(db)
    with db.connect() as conn:
        at = conn.execute("SELECT value FROM organize_state WHERE key = 'coupled_at'").fetchone()
    return {"studios": sorted(({"id": s["id"], "name": s["name"]} for s in studios), key=lambda s: s["name"].lower()), "links": pairs,
            "groups": sorted((sorted((by_id[i]["name"] for i in g if by_id[i].get("scene_count")), key=str.lower) for g in groups(studios, pairs)), key=len, reverse=True),
            "matches": sorted(matches(db), key=lambda m: (m.get("studio") or "", m.get("title") or "")), "checked_at": at["value"] if at else None, "check": status()}


def start(db, stash, stashdb):
    if _state["running"]:
        return {"started": False, "running": True}
    threading.Thread(target=run, args=(db, stash, stashdb), daemon=True, name="studio-coupling").start()
    return {"started": True}


