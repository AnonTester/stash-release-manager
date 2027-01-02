"""Tests (v0.338.0): the Safety check panel (Settings > Import & Naming, and compact on Import folder / Organize library): the other-renamer tick box is permanent
(stored on the server, asked with the op `renamer_override`), shows its saved state, says what it does, and "Check again" says what it found.
buildSafetyPanel() is taken out of core.js and run in node on a tiny fake DOM.
Run: venv/bin/python scripts/test_safety_panel.py"""
import json, os, re, shutil, subprocess, sys, tempfile
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
src = open(os.path.join(ROOT, "plugin", "stash-release-manager-core.js"), encoding="utf-8").read()
start = src.index("  function buildSafetyPanel(")
end = src.index("  function buildSearchActions(")
fn = src[start:end]
helpers = ""
JS = r"""
global.window = { addEventListener() {}, dispatchEvent() {} };
global.CustomEvent = function CustomEvent(name) { this.name = name; };
function el(tag, props = {}, children = []) {
  const n = { tag, props, children: [], textContent: props.textContent || '', listeners: {}, checked: false, disabled: false,
    addEventListener(e, f) { this.listeners[e] = f; }, appendChild(c) { this.children.push(c); }, replaceChildren(...c) { this.children = c; } };
  if (props.onClick) n.listeners.click = props.onClick;
  (Array.isArray(children) ? children : [children]).forEach((c) => { if (typeof c === 'string') n.children.push({ textContent: c, children: [] }); else if (c) n.children.push(c); });
  return n;
}
const texts = (n) => [n.textContent, ...(n.children || []).flatMap(texts)].filter(Boolean);
const find = (n, f) => (f(n) ? [n] : (n.children || []).flatMap((c) => find(c, f)));
let calls = [];
let reply;
let notified = [];
const runOp = async (mode, args) => { calls.push([mode, args]); return mode === 'renamer_override' ? { ok: true } : reply; };
const setBusy = () => {};
const notify = (...a) => notified.push(a);
__HELPERS__
__FN__
const tick = () => new Promise((r) => setTimeout(r, 0));
const RENAMER = [{ id: 'renamerOnUpdate', name: 'renamerOnUpdate', enabled: true }];
const WARN = { level: 'warning', text: 'Another plugin ...' };
const out = {};
(async () => {
  // 1. an enabled renamer, not confirmed: the warning, the box unticked, the explanation
  reply = { hook: 'off', renamers: RENAMER, override: { covers: false }, issues: [WARN] };
  let box = buildSafetyPanel(); await tick();
  out.open = { text: texts(box).join(' | '), calls: calls.slice(), ticked: find(box, (n) => n.tag === 'input')[0].checked };
  // ticking it asks the server (permanently), then checks again
  calls = []; reply = { hook: 'off', renamers: RENAMER, override: { covers: true, ids: ['renamerOnUpdate'] }, issues: [{ level: 'info', text: 'you confirmed' }] };
  const cb = find(box, (n) => n.tag === 'input')[0]; cb.checked = true; await cb.listeners.change(); await tick();
  out.ticked = { calls: calls.map((c) => c[0] + ':' + JSON.stringify(c[1] || {})), ticked: find(box, (n) => n.tag === 'input')[0].checked, text: texts(box).join(' | ') };
  // unticking revokes
  calls = []; reply = { hook: 'off', renamers: RENAMER, override: { covers: false }, issues: [WARN] };
  const cb2 = find(box, (n) => n.tag === 'input')[0]; cb2.checked = false; await cb2.listeners.change(); await tick();
  out.revoked = { calls: calls.map((c) => c[0] + ':' + JSON.stringify(c[1] || {})) };
  // 2. no other renamer: no box, Check again says so
  reply = { hook: 'off', renamers: [], override: { covers: false }, issues: [{ level: 'ok', text: 'folder fine' }] };
  box = buildSafetyPanel(); await tick();
  out.none = { text: texts(box).join(' | '), boxes: find(box, (n) => n.tag === 'input').length };
  // 3. compact, not confirmed (Import folder / Organize library): the warning and the box, no long explanation
  reply = { hook: 'off', renamers: RENAMER, override: { covers: false }, issues: [WARN, { level: 'ok', text: 'fine' }] };
  box = buildSafetyPanel({ compact: true }); await tick();
  out.compact = { text: texts(box).join(' | '), boxes: find(box, (n) => n.tag === 'input').length };
  // 4. compact, confirmed: only the (ticked) box, so it can be revoked
  reply = { hook: 'off', renamers: RENAMER, override: { covers: true }, issues: [{ level: 'info', text: 'you confirmed' }] };
  box = buildSafetyPanel({ compact: true }); await tick();
  out.compactOk = { text: texts(box).join(' | '), ticked: find(box, (n) => n.tag === 'input')[0].checked };
  // 5. compact, nothing to say at all: empty
  reply = { hook: 'off', renamers: [], override: { covers: false }, issues: [{ level: 'ok', text: 'fine' }] };
  box = buildSafetyPanel({ compact: true }); await tick();
  out.compactNone = { n: texts(box).length };
  console.log(JSON.stringify(out));
})();
""".replace("__HELPERS__", helpers).replace("__FN__", fn)

fails = []
def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)

d = tempfile.mkdtemp()
try:
    path = os.path.join(d, "t.js")
    open(path, "w", encoding="utf-8").write(JS)
    r = subprocess.run(["node", path], capture_output=True, text=True, timeout=60)
finally:
    shutil.rmtree(d, True)
if r.returncode != 0:
    print(r.stderr[-1500:]); sys.exit(1)
o = json.loads(r.stdout.strip().splitlines()[-1])
check("not confirmed: the warning, an unticked box that names the plugin, and what the tick does", "Another plugin" in o["open"]["text"] and o["open"]["ticked"] is False
      and "renamerOnUpdate is enabled in Stash" in o["open"]["text"] and "Until this is ticked" in o["open"]["text"] and "asks again" in o["open"]["text"])
check("the check no longer depends on a browser session flag", [c[0] for c in o["open"]["calls"]] == ["sanity_check"] and not (o["open"]["calls"][0][1] or {}))
check("ticking the box asks the server to keep it, then checks again and shows the saved state", o["ticked"]["calls"][0] == 'renamer_override:{"on":true}' and o["ticked"]["calls"][1].startswith("sanity_check")
      and o["ticked"]["ticked"] is True and "you confirmed" in o["ticked"]["text"])
check("unticking revokes it on the server", o["revoked"]["calls"][0] == 'renamer_override:{"on":false}')
check("no other renamer: no box, Check again says so", o["none"]["boxes"] == 0 and "no other renamer is enabled in Stash" in o["none"]["text"])
check("compact, not confirmed: the warning and the box, no long explanation", "Another plugin" in o["compact"]["text"] and o["compact"]["boxes"] == 1 and "Until this is ticked" not in o["compact"]["text"])
check("compact, confirmed: the ticked box stays so it can be revoked", o["compactOk"]["ticked"] is True and "you confirmed" not in o["compactOk"]["text"])
check("compact with nothing to say: empty", o["compactNone"]["n"] == 0)
print("FAILED: " + ", ".join(fails) if fails else "ALL OK")
sys.exit(1 if fails else 0)
