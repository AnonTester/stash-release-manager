"""The plugin backend's batch mode: several reads in one process (v0.285.1)."""
import importlib.util, os, sys, threading

path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugin", "stash_release_manager_backend.py")
spec = importlib.util.spec_from_file_location("backend", path)
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

calls, syncs, threads = [], [], set()
def fake_get(url, p, timeout=30):
    calls.append(p); threads.add(threading.get_ident())
    if p == "/boom":
        raise RuntimeError("kaput")
    return {"path": p}
b._get = fake_get
b._sync_from_stash = lambda url, inp, args: (syncs.append(args.get("mode")), {"synced": True})[1]

out = b.run_batch({}, {"mode": "batch", "sidecar_url": "http://x", "ops": [
    {"mode": "health", "args": {}},
    {"mode": "watchlist_pending_decisions", "args": {}},
    {"mode": "setup_status", "args": {}},
    {"mode": "connections_check", "args": {"only": "stash"}},
    {"mode": "no_such_mode", "args": {}},
]}, "http://x")["results"]
check("one result per operation, in order", len(out) == 5 and out[0] == {"path": "/health"})
check("an unknown mode answers its own error", out[4] == {"error": "Unknown mode: no_such_mode"})
check("the sync with Stash ran once for the whole batch", len(syncs) == 1)

b.run_mode_orig = b.run_mode
def boom(mode, args, url, sync=None):
    if mode == "x":
        raise ValueError("bad")
    return b.run_mode_orig(mode, args, url, sync)
b.run_mode = boom
out = b.run_batch({}, {"ops": [{"mode": "x", "args": {}}, {"mode": "health", "args": {}}]}, "http://x")["results"]
check("one failing operation does not take the others down", out[0]["error"].startswith("ValueError") and out[1] == {"path": "/health"})
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
