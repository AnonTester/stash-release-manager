"""Last search: a failed search request is one short phrase (v0.315.6), in the sidecar's log and in the plugin's display of older logs.
Run:  venv/bin/python scripts/test_short_search_error.py"""
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "api"))
os.environ["DATA_DIR"] = tempfile.mkdtemp()

import requests  # noqa: E402

import indexer_search as ix  # noqa: E402

FAILS = []
def check(name, cond):  # noqa: E302
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: FAILS.append(name)

RAW = "HTTPConnectionPool(host='indexer.example', port=9696): Read timed out. (read timeout=30)"
REFUSED = "HTTPConnectionPool(host='h', port=9696): Max retries exceeded with url: /api/v1/search (Caused by NewConnectionError('Connection refused'))"
CASES = [(RAW, "timed out after 30 s"), (REFUSED, "could not connect to the search backend"), ("Read timed out. (read timeout=7.5)", "timed out after 7.5 s"),
         ("timed out", "timed out"), ("HTTP 500 from the backend:\n  boom", "HTTP 500 from the backend: boom"), ("", "")]
for raw, want in CASES:
    check(f"sidecar: {raw[:40]!r} -> {want!r}", ix.short_search_error(raw) == want)
check("sidecar: takes an exception too", ix.short_search_error(requests.exceptions.ReadTimeout(RAW)) == "timed out after 30 s")
check("sidecar: no host or port in a timeout", "9696" not in ix.short_search_error(RAW) and "indexer.example" not in ix.short_search_error(RAW))
check("sidecar: a long unknown text is cut", len(ix.short_search_error("x" * 500)) == 160)

# the plugin's own copy (it also shortens logs written before this version): cut the function out of core.js and run it with node
src = open(os.path.join(os.path.dirname(__file__), "..", "plugin", "stash-release-manager-core.js")).read()
m = re.search(r"  function shortSearchError\(text\) \{.*?\n  \}\n", src, re.S)
check("plugin: shortSearchError exists", bool(m))
if m:
    js = m.group(0) + "\nconsole.log(JSON.stringify(%s.map(shortSearchError)));" % json.dumps([c[0] for c in CASES])
    try:
        out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
        got = json.loads(out.stdout) if out.returncode == 0 else None
    except FileNotFoundError:
        got = None
        print("skip plugin run: node is not installed")
    if got is not None:
        for (raw, want), g in zip(CASES, got):
            check(f"plugin: {raw[:40]!r} -> {want!r}", g == want)

print("\nALL OK" if not FAILS else "\nFAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
