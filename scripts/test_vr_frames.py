"""Frames of several files on the VR page (loadFrames in maintenance.js), run with node (v0.331.0)."""
import os, re, subprocess, sys

page = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugin", "stash-release-manager-maintenance.js"), encoding="utf8").read()
block = re.search(r"// vr frames begin\n(.*?)// vr frames end", page, re.S).group(1)
# v0.331.1: the selection bar belongs under the filter bar; the list finds it by itself only when nothing stands between the two
assert "bulkBar: vrBulk.node" in page and "list.appendChild(vrBulk.node)" not in page, "the selection bar is not handed to the list"
js = r"""
const el = () => ({ hidden: true, isConnected: true, textContent: '' });
let now = 0, peak = 0; const asked = [];
const window = { setInterval: () => 1, clearInterval: () => {}, SRW: { setRunning: (n, t) => { n.textContent = t; },
  runOp: async (m, a) => { asked.push(a.finding_id); now += 1; peak = Math.max(peak, now); await new Promise((r) => setTimeout(r, 5)); now -= 1;
    if (a.finding_id === 3) throw new Error('gone'); return { data_url: 'pic' + a.finding_id }; } } };
let findings = [1, 2, 3, 4, 5, 6].map((id) => ({ id, scene_title: 'S' + id }));
let vrBulk = null;
""" + block + r"""
let bad = 0; const ok = (name, good) => { if (!good) bad += 1; console.log(good ? 'ok  ' : 'FAIL', name); };
(async () => {
  await loadFrame(findings[0]);
  const run = loadFrames([1, 2, 3, 4].map((id) => ({ id }))); // the selection holds ids only
  await loadFrames([{ id: 4 }, { id: 5 }, { id: 6 }]); // while it runs: added to it, nothing twice
  findings = findings.filter((f) => f.id !== 6); // decided in the meantime
  await run;
  ok('each file is read once, a loaded one not again, a decided one not at all', asked.join() === '1,2,3,4,5');
  ok('two at once at most', peak === 2);
  ok('the pictures are kept', frames.get(1).url === 'pic1' && frames.get(5).url === 'pic5');
  ok('a failure is named and the rest goes on', /^1 of 5 .*S3: gone$/.test(frameStatus.textContent) && !frameStatus.hidden);
  await loadFrames([{ id: 3 }]); ok('a failed one can be tried again', asked.filter((x) => x === 3).length === 2);
  frameStatus.isConnected = false; findings.push({ id: 7 }, { id: 8 }); await loadFrames([{ id: 7 }, { id: 8 }]);
  ok('nothing is read after the page was left', !asked.includes(7));
  process.exit(bad ? 1 : 0);
})();
"""
sys.exit(subprocess.run(["node", "-e", js]).returncode)
