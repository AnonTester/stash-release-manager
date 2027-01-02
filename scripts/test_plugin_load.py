"""Test (v0.339.0): every plugin script LOADS -- runs in node against permissive browser stubs, so a name that is used but no longer defined (a reference left in the
SRW export list after its function was removed broke the whole plugin in 0.338.0; `node --check` does not see that) fails here. The scripts are loaded in the order of
plugin/stash-release-manager.yml, as the browser does. Run: venv/bin/python scripts/test_plugin_load.py"""
import json, os, re, subprocess, sys, tempfile
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
yml = open(os.path.join(ROOT, "plugin", "stash-release-manager.yml"), encoding="utf-8").read()
files = [f for f in re.findall(r"^\s*-\s*(stash-release-manager[\w.-]*\.js)\s*$", yml, re.M)]
if not files:
    files = sorted(f for f in os.listdir(os.path.join(ROOT, "plugin")) if f.endswith(".js"))
JS = r"""
const fs = require('fs'), vm = require('vm');
const files = JSON.parse(process.argv[2]), dir = process.argv[3];
const absorb = (name) => new Proxy(function () {}, {
  get: (t, k) => (k === Symbol.toPrimitive ? () => '' : k === 'then' ? undefined : k === 'length' ? 0 : k === Symbol.iterator ? function* () {} : absorb(name + '.' + String(k))),
  apply: () => absorb(name + '()'), construct: () => absorb('new ' + name), set: () => true, has: () => true,
});
const store = {};
const win = ({ addEventListener() {}, removeEventListener() {}, dispatchEvent() {}, location: { pathname: '/', search: '', origin: 'http://x', href: 'http://x/', hash: '' },
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  setTimeout: () => 0, setInterval: () => 0, clearTimeout() {}, clearInterval() {}, requestAnimationFrame: () => 0, matchMedia: () => ({ matches: false, addEventListener() {} }),
  getComputedStyle: () => ({ getPropertyValue: () => '' }), navigator: { userAgent: '' }, fetch: () => new Promise(() => {}), console, history: absorb('history'),
  MutationObserver: function () { return { observe() {}, disconnect() {} }; }, ResizeObserver: function () { return { observe() {}, disconnect() {} }; }, IntersectionObserver: function () { return { observe() {}, disconnect() {} }; },
  PluginApi: absorb('PluginApi'), CustomEvent: function (n) { this.name = n; }, URL, URLSearchParams, EventSource: function () { return { close() {}, addEventListener() {} }; }, WebSocket: function () { return { close() {}, addEventListener() {} }; },
});
for (const n of ['Node', 'Element', 'HTMLElement', 'HTMLInputElement', 'Event', 'KeyboardEvent', 'MouseEvent', 'Image', 'Audio', 'FormData', 'Blob', 'File', 'FileReader', 'DOMParser', 'XMLHttpRequest',
                 'AbortController', 'Headers', 'Request', 'Response', 'Notification', 'getSelection', 'alert', 'confirm', 'prompt', 'open', 'scrollTo', 'performance', 'screen']) win[n] = win[n] || absorb(n);
win.window = win; win.self = win; win.globalThis = win; win.parent = win; win.top = win;
const doc = absorb('document'); win.document = doc;
const ctx = vm.createContext(win);
const bad = [];
for (const f of files) {
  try { vm.runInContext(fs.readFileSync(dir + '/' + f, 'utf8'), ctx, { filename: f }); }
  catch (e) { bad.push(`${f}: ${e && e.message}${e && e.stack ? ' @ ' + String(e.stack).split('\n').find((l) => l.includes(f)) : ''}`); }
}
console.log(JSON.stringify({ bad, srw: typeof win.SRW }));
"""
d = tempfile.mkdtemp()
path = os.path.join(d, "load.js")
open(path, "w").write(JS)
r = subprocess.run(["node", path, json.dumps(files), os.path.join(ROOT, "plugin")], capture_output=True, text=True, timeout=120)
if r.returncode != 0:
    print(r.stderr[-1500:]); sys.exit(1)
out = json.loads(r.stdout.strip().splitlines()[-1])
for b in out["bad"]:
    print("FAIL " + b)
print("ok   SRW is defined after the scripts loaded" if out["srw"] == "object" else "FAIL SRW is not defined after the scripts loaded (%s)" % out["srw"])
ok = not out["bad"] and out["srw"] == "object"
print("ALL OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
