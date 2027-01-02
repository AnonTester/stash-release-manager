"""Import folder: what happens after a Group was linked to its movie, run with node (v0.336.2)."""
import os, re, subprocess, sys

page = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugin", "stash-release-manager-maintenance.js"), encoding="utf8").read()
code = "".join(re.search(r"    async function %s\(.*?\n    \}\n" % name, page, re.S).group(0) for name in ("reanalyseRow", "afterGroupLink"))
js = r"""
let bad = 0, calls = [], notes = [], drawn = 0, answer, shown;
const ok = (name, good) => { if (!good) bad += 1; console.log(good ? 'ok  ' : 'FAIL', name); };
const redraw = () => { drawn += 1; };
const window = { SRW: { setBusy: (n, t) => { n.textContent = t; n.busy = true; }, notify: (...a) => notes.push(a),
  runOp: async (op, a) => { calls.push([op, a]); if (answer instanceof Error) throw answer; return answer; } } };
const fresh = () => { calls = []; notes = []; drawn = 0; shown = { root: '/r', r: { items: [{ scene_id: '1', group_id: '7' }, { scene_id: '2', group_id: 7 }, { scene_id: '3', group_id: '8' }] } }; };
const row = () => ({ own: '', busy: false, get textContent() { return this.own; }, set textContent(v) { this.own = v; this.busy = false; } });
const x = { scene_id: '1', group_id: '7', title: 'T' };
""" + code + r"""
(async () => {
  fresh(); answer = { scene_ids: ['1', '2'], items: [{ scene_id: '1', group_id: '7', kind: 'ready' }, { scene_id: '2', group_id: '7', kind: 'ready' }] };
  await afterGroupLink('/r', x, row(), 'linked');
  ok('only the files of the Group are asked for, not the source', calls.length === 1 && calls[0][0] === 'import_reanalyse' && calls[0][1].scene_ids.join() === '1,2');
  ok('their rows are replaced, the other stays', shown.r.items.map((i) => i.scene_id + (i.kind || '')).sort().join() === '1ready,2ready,3' && drawn === 1);
  ok('the user is told', notes.length === 1 && notes[0][2] === 'success');
  let s = row(); fresh(); answer = { error: 'boom' }; await afterGroupLink('/r', x, s, 'linked');
  ok('an error is shown and the spinner ends', /boom/.test(s.textContent) && !s.busy && !notes.length);
  s = row(); fresh(); answer = new Error('gone'); await afterGroupLink('/r', x, s, 'linked');
  ok('so is a lost connection', /gone/.test(s.textContent) && !s.busy && !notes.length);
  process.exit(bad ? 1 : 0);
})();
"""
sys.exit(subprocess.run(["node", "-e", js]).returncode)
