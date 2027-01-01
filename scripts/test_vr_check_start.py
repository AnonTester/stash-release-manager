"""Quick / Full check of the VR page reach the sidecar (v0.330.1: the argument "mode" replaced the operation's own name)."""
import importlib.util, os, re, sys

root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugin")
spec = importlib.util.spec_from_file_location("backend", os.path.join(root, "stash_release_manager_backend.py"))
backend = importlib.util.module_from_spec(spec); spec.loader.exec_module(backend)
fails = 0


def check(name, good):
    global fails
    fails += 0 if good else 1
    print("ok  " if good else "FAIL", name)


sent = []
backend._post = lambda url, path, body, **kw: sent.append(path) or {"started": True}
for kind in ("quick", "full"):
    backend.run_mode("vr_check_run", {"mode": "vr_check_run", "check": kind}, "http://x")
check("the kind of check is passed on", sent == ["/maintenance/vr-check/run?mode=quick", "/maintenance/vr-check/run?mode=full"])

src = {f: open(os.path.join(root, f), encoding="utf8").read() for f in os.listdir(root) if f.endswith(".js")}
NAMED_MODE = re.compile(r"runOp\('\w+', \{(?:[^}]*,)?\s*mode\s*[,:}]")
check("the search for such calls finds the old one", NAMED_MODE.search("runOp('vr_check_run', { mode })") and NAMED_MODE.search("runOp('x', { a: 1, mode: 2 })"))
clash = [f for f, s in src.items() if NAMED_MODE.search(s)]
check(f"no call passes an argument named mode {clash}", not clash)
core = src["stash-release-manager-core.js"]
body = core[core.index("async function rawRunOp"):]
check("the operation's name is set after the arguments", body.index("...args,") < body.index("mode, // last"))
sys.exit(1 if fails else 0)
