"""The line of a running job (setBusy / setRunning in core.js) and the VR page that uses it, run with node (v0.330.2)."""
import os, re, subprocess, sys

root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugin")
core = open(os.path.join(root, "stash-release-manager-core.js"), encoding="utf8").read()
page = open(os.path.join(root, "stash-release-manager-maintenance.js"), encoding="utf8").read()
busy = re.search(r"// busy begin\n(.*?)// busy end", core, re.S).group(1)
vr = page[page.index("function buildVrCheckSection"):]
poll = re.search(r"    async function poll\(\) \{\n.*?\n    \}\n", vr, re.S).group(0)

js = r"""
const node = (o = {}) => ({ childNodes: [], own: '', ...o, setAttribute() {}, append(...n) { this.childNodes.push(...n); },
  get firstChild() { return this.childNodes[0]; }, get lastChild() { return this.childNodes[this.childNodes.length - 1]; },
  get textContent() { return this.own + this.childNodes.map((c) => c.textContent).join(''); }, set textContent(v) { this.childNodes = []; this.own = v; } });
const el = (tag, o) => node(o);
const document = { createTextNode: (t) => { const n = node(); n.textContent = t; return n; } };
""" + busy + r"""
let bad = 0;
const ok = (name, good) => { if (!good) bad += 1; console.log(good ? 'ok  ' : 'FAIL', name); };
const spins = (n) => !!n.firstChild && n.firstChild.className === 'srw-spinner';
const n = node();
setRunning(n, 'a 1 / 9', 1, 0);
const first = n.firstChild;
ok('spinner and text', spins(n) && n.textContent === ' a 1 / 9');
setRunning(n, 'a 1 / 9', 1, 14000); ok('quiet for a short time says nothing', n.textContent === ' a 1 / 9');
setRunning(n, 'a 1 / 9', 1, 75000); ok('a long pause is named', n.textContent === ' a 1 / 9 (no progress for 1:15)');
setRunning(n, 'a 2 / 9', 2, 76000); ok('the next step clears it', n.textContent === ' a 2 / 9');
ok('the spinner is not rebuilt', n.firstChild === first);
n.textContent = 'done'; ok('a plain text takes the spinner away', !spins(n));
setBusy(n, 'x'); ok('and it comes back', spins(n) && n.textContent === ' x');

const window = { SRW: { setBusy, setRunning, runOp: async () => { if (answer instanceof Error) throw answer; return answer; } } };
const status = node(), quickBtn = {}, fullBtn = {};
let vrPollTimer = 0, asked = 0, answer;
const setTimeout = () => { asked += 1; return 1; }, clearTimeout = () => {}, loadFindings = async () => {};
""" + poll + r"""
(async () => {
  answer = { job: { running: true, mode: 'full', phase: 'checking', current: 3, total: 9, title: 'T' } }; await poll();
  ok('VR page: running job with spinner', spins(status) && status.textContent === ' full check: 3 / 9 \u2014 T' && fullBtn.disabled && asked === 1);
  answer = new Error('gone'); await poll();
  ok('VR page: no answer = no spinner, asked again', !spins(status) && /no answer \(gone\)/.test(status.textContent) && asked === 2);
  answer = { job: { running: false }, last_run: null }; await poll();
  ok('VR page: finished', !spins(status) && /not run yet/.test(status.textContent) && !fullBtn.disabled && asked === 2);
  process.exit(bad ? 1 : 0);
})();
"""
sys.exit(subprocess.run(["node", "-e", js]).returncode)
