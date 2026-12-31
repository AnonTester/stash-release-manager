"""Provider ids the user put on a scene by hand (v0.322.1). The Fingerprint check and "Several matches" leave them out: the user has already decided.
The setting fingerprint_check_own = true brings them back. Only choices made in SRM are known; Stash does not record who set an id."""
import logging

logger = logging.getLogger(__name__)

SETTING = "fingerprint_check_own"


def record(db, scene_id, stash_id, how=""):
    """Remembers one choice. Never raises: it must not break the assignment it describes."""
    if db is None or not scene_id or not stash_id:
        return
    try:
        with db.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO user_assigned_id (scene_id, stash_id, how) VALUES (?, ?, ?)", (str(scene_id), str(stash_id), how))
    except Exception:  # noqa: BLE001
        logger.exception("own ids: scene %s could not be remembered", scene_id)


def count(db):
    with db.connect() as conn:
        return conn.execute("SELECT COUNT(DISTINCT scene_id) AS n FROM user_assigned_id").fetchone()["n"]


def included(db):
    with db.connect() as conn:
        row = conn.execute("SELECT value FROM setting WHERE key = ?", (SETTING,)).fetchone()
    return bool(row) and row["value"] == "true"


def set_included(db, include):
    with db.connect() as conn:
        conn.execute("INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     (SETTING, "true" if include else "false"))


def hidden(db):
    """{(scene id, provider id)} to leave out of lists and checks; empty while the user wants them checked too."""
    if included(db):
        return set()
    with db.connect() as conn:
        return {(r["scene_id"], r["stash_id"]) for r in conn.execute("SELECT scene_id, stash_id FROM user_assigned_id")}
