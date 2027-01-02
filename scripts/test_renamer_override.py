"""Tests (v0.338.0): the permanent renamer confirmation -- the Organized hook cannot be set to "on" while an enabled renamer is not confirmed, the generic
settings call cannot write the confirmation itself, and the route stores / revokes it. No network. Run: venv/bin/python scripts/test_renamer_override.py"""
import json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()
from fastapi import HTTPException  # noqa: E402
from db import Database  # noqa: E402
import history, renamer_check as rc  # noqa: E402
from routers import settings as rs, maintenance as mt  # noqa: E402

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

db = Database(os.path.join(os.environ["DATA_DIR"], "t.sqlite3"))
history._db = None
history.init(db)
PLUGINS = [{"id": "renamerOnUpdate", "name": "renamerOnUpdate", "description": "Rename/move filename based on a template.", "enabled": True,
            "hooks": [{"name": "Rename", "description": "Rename file", "hooks": ["Scene.Update.Post"]}]}]
class Stash:
    def _graphql(self, q, v): return {"plugins": PLUGINS}
stash = Stash()
value = lambda k: rs.get_setting_value(db, k, rs.DEFAULTS.get(k, ""))  # noqa: E731
rs.init_settings_router(db, renamer_gate=lambda: rc.blocking(stash, value))

def put(key, v):
    try:
        return rs.set_one(key, {"value": v})
    except HTTPException as e:
        return e
r = put("organized_hook", "on")
check("hook 'on' refused while an enabled renamer is not confirmed, with the way out", isinstance(r, HTTPException) and r.status_code == 400 and "I know" in r.detail and "renamerOnUpdate" in r.detail)
r = put("file_handling", "on")
check("file handling 'on' needs the confirmation too (v0.339.1), with the way out", isinstance(r, HTTPException) and r.status_code == 400 and "I know the risk" in r.detail and "renamerOnUpdate" in r.detail)
check("file handling 'off' is always allowed", put("file_handling", "off") == {"ok": True})
put("file_handling", "")  # back to unanswered, the rest of this test is about the hook
check("'preview' and 'off' are always allowed (nothing moves)", put("organized_hook", "preview") == {"ok": True} and put("organized_hook", "off") == {"ok": True})
check("the generic call cannot write the confirmation", isinstance(put("renamer_override", json.dumps({"ids": ["renamerOnUpdate"]})), HTTPException))

class Importer:
    pass
imp = Importer(); imp.stash, imp.db, imp.setting = stash, db, value
mt._importer = lambda: imp
res = mt.renamer_override({"on": True})
check("the route stores the renamers enabled right now", res["override"]["ids"] == ["renamerOnUpdate"] and json.loads(value("renamer_override"))["ids"] == ["renamerOnUpdate"])
check("hook 'on' is allowed once the renamer is confirmed", put("organized_hook", "on") == {"ok": True})
PLUGINS.append({"id": "moverTwo", "name": "Mover Two", "description": "Moves files into folders", "enabled": True, "hooks": [{"name": "m", "description": "move files", "hooks": ["Scene.Update.Post"]}]})
check("a renamer enabled later is not covered: the hook cannot be switched on again", isinstance(put("organized_hook", "on"), HTTPException)
      and [x["id"] for x in rc.blocking(stash, value)] == ["moverTwo"])
res = mt.renamer_override({"on": False})
check("the route revokes it", res["override"] == {} and value("renamer_override") == "")
with db.connect() as conn:
    n = conn.execute("SELECT COUNT(*) AS n FROM history WHERE message LIKE 'Renamer override%'").fetchone()["n"]
check("History has both changes", n == 2)
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
