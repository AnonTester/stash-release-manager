"""The plugin backend's settings_set_many (v0.316.0): the Settings page's single Save sends every changed option in one call."""
import importlib.util, os, sys

path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugin", "stash_release_manager_backend.py")
spec = importlib.util.spec_from_file_location("backend", path)
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

puts = []
def fake_put(url, p, data, timeout=30):
    puts.append((p, data))
    if p.endswith("/scan_interval_hours"):
        return {"error": "scan_interval_hours must be a number"}
    return {"key": p.rsplit("/", 1)[1], "value": data["value"]}
b._put = fake_put
b._sync_from_stash = lambda url, inp, args: {}

out = b.run_mode("settings_set_many", {"items": [
    {"key": "max_grabs_per_day", "value": "40"},
    {"key": "scan_interval_hours", "value": "abc"},
    {"key": "content_scope", "value": "both"},
]}, "http://x")
res = out["results"]
check("one answer per item, in order", [r["key"] for r in res] == ["max_grabs_per_day", "scan_interval_hours", "content_scope"])
check("an accepted key is ok", res[0] == {"key": "max_grabs_per_day", "ok": True} and res[2] == {"key": "content_scope", "ok": True})
check("a refused key carries its own error and the others still go through", res[1].get("error") == "scan_interval_hours must be a number" and len(puts) == 3)
check("each key goes to its own sidecar address with its value", puts[0] == ("/settings/max_grabs_per_day", {"value": "40"}))
check("no items: an empty result list", b.run_mode("settings_set_many", {"items": []}, "http://x") == {"results": []})
check("the old single op still works", b.run_mode("settings_set", {"key": "a", "value": "1"}, "http://x") == {"key": "a", "value": "1"})
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
