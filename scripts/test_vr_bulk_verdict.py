"""2D / VR mono / 3D for the selection of the VR page (v0.332.0): backend operation and setVerdicts (node)."""
import importlib.util, os, re, subprocess, sys

here = os.path.dirname(os.path.abspath(__file__))
plugin = os.path.join(here, "..", "plugin")
spec = importlib.util.spec_from_file_location("backend", os.path.join(plugin, "stash_release_manager_backend.py"))
backend = importlib.util.module_from_spec(spec); spec.loader.exec_module(backend)
fails = 0


def check(name, good):
    global fails
    fails += 0 if good else 1
    print("ok  " if good else "FAIL", name)


rows = {1: ("mono", 0, "pending"), 2: ("unclear", 0, "pending"), 3: ("mono", 0, "pending")}
start = dict(rows)
calls = []


def post(url, path, body, **kw):
    """The two routes of api/routers/maintenance.py (same answers)."""
    calls.append(path)
    m = re.fullmatch(r"/maintenance/vr-check/findings/(\d+)/(verdict|verdict-restore)", path)
    fid = int(m.group(1))
    if fid not in rows:
        return {"error": "finding not found"}
    v, man, st = rows[fid]
    if m.group(2) == "verdict":
        rows[fid] = (body["verdict"], 1, "pending")
        return {"ok": True, "previous": {"verdict": v, "verdict_manual": man, "finding_status": st}}
    rows[fid] = (body["verdict"], int(body["manual"]), body["finding_status"])
    return {"ok": True}


backend._post = post
res = backend.run_mode("vr_check_bulk_verdict", {"ids": [1, 2, 9, 3], "verdict": "stereo"}, "http://x")
check("every file gets the verdict, a missing one is named", all(r == ("stereo", 1, "pending") for r in rows.values())
      and [f["id"] for f in res["failed"]] == [9] and [p["id"] for p in res["previous"]] == [1, 2, 3])
back = backend.run_mode("vr_check_bulk_verdict_restore", {"rows": res["previous"]}, "http://x")
check("the undo puts every file back as it was", rows == start and back.get("restored") == 3)
check("an undo that did not reach a file says so", "error" in backend.run_mode("vr_check_bulk_verdict_restore", {"rows": [res["previous"][0], {"id": 9}]}, "http://x"))
calls.clear()
backend._post = lambda url, path, body, **kw: calls.append(path) or {"error": "Connection failed"}
res = backend.run_mode("vr_check_bulk_verdict", {"ids": list(range(50)), "verdict": "mono"}, "http://x")
check("a silent sidecar: an error, and not asked fifty times", res.get("error") == "Connection failed" and len(calls) == 5)
routes = open(os.path.join(here, "..", "api", "routers", "maintenance.py"), encoding="utf8").read()
check("the sidecar has both routes", all(f'"/vr-check/findings/{{finding_id}}/{r}"' in routes for r in ("verdict", "verdict-restore")))

page = open(os.path.join(plugin, "stash-release-manager-maintenance.js"), encoding="utf8").read()
block = re.search(r"// vr verdicts begin\n(.*?)// vr verdicts end", page, re.S).group(1)
js = r"""
const asked = [], notes = [], steps = []; let mode = 'ok', reads = 0;
const window = { SRW: { notify: (t, m) => notes.push(m), dismissedNotice: (title, m, undo, after, where) => steps.push({ title, undo, where }),
  runOp: async (op, a) => { asked.push([op, a]); if (mode === 'dead') return { error: 'down' };
    const bad = mode === 'part' ? [a.ids[0]] : []; return { previous: (a.ids || []).filter((i) => !bad.includes(i)).map((id) => ({ id, verdict: 'mono', manual: false })), failed: bad.map((id) => ({ id, error: 'gone' })) }; } } };
let findings = Array.from({ length: 150 }, (_, i) => ({ id: i + 1, scene_title: 'S' + (i + 1) }));
const vrBulk = { update() {} }; const loadFindings = async () => { reads += 1; };
""" + block + r"""
let bad = 0; const ok = (name, good) => { if (!good) bad += 1; console.log(good ? 'ok  ' : 'FAIL', name); };
(async () => {
  await setVerdicts(findings.map((f) => ({ id: f.id })), 'mono', '2D');
  ok('150 files in two calls, one undo step with all titles', asked.length === 2 && steps.length === 1 && steps[0].title === 'Marked as 2D: 150 files' && steps[0].where.items[149].scene_title === 'S150' && reads === 1);
  await steps[0].undo(); ok('the undo sends all rows', asked[2][0] === 'vr_check_bulk_verdict_restore' && asked[2][1].rows.length === 150);
  mode = 'part'; await setVerdicts([{ id: 4 }, { id: 5 }], 'stereo', 'Stereo (3D)');
  ok('a failed file is named, the other one is marked', /^1 of 2 .*S4: gone$/.test(notes[0]) && steps[1].where.items.length === 1);
  mode = 'dead'; await setVerdicts([{ id: 4 }], 'mono', '2D'); ok('nothing marked: an error and no undo step', /down$/.test(notes[1]) && steps.length === 2);
  process.exit(bad ? 1 : 0);
})();
"""
fails += subprocess.run(["node", "-e", js]).returncode
sys.exit(1 if fails else 0)
