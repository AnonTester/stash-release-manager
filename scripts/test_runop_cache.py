"""The plugin's short-lived operation cache (makeOpCache in core.js, v0.285.1), run with node."""
import os, re, subprocess, sys, tempfile

root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
src = open(os.path.join(root, "plugin", "stash-release-manager-core.js"), encoding="utf8").read()
m = re.search(r"// opcache begin\n(.*?)// opcache end", src, re.S)
if not m:
    print("FAIL opcache block not found"); sys.exit(1)

test = m.group(1) + r"""
const assert = require('assert');
let t = 0;
const results = [];
const ok = (name, cond) => { results.push([name, !!cond]); };
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
function rig() {
  const calls = []; const batches = [];
  const cache = makeOpCache({ now: () => t, batchMs: 5 });
  const send = (mode, args) => { calls.push(mode); return Promise.resolve({ mode, n: calls.length, list: [3, 1, 2] }); };
  const sendBatch = (ops) => { batches.push(ops.map((o) => o.mode)); return Promise.resolve(ops.map((o) => (o.mode === 'bad_op' ? { error: 'no' } : { mode: o.mode, batched: true }))); };
  return { calls, batches, cache, run: (m, a, o) => cache.run(m, a || {}, o || {}, send, sendBatch), send, sendBatch };
}
(async () => {
  let r = rig();
  const a = await r.run('releases_query', { x: 1 });
  const b = await r.run('releases_query', { x: 1 });
  ok('second identical read comes from memory', r.calls.length === 1 && b.n === 1);
  b.list.sort(); a.list.push(9);
  const c = await r.run('releases_query', { x: 1 });
  ok('answers are independent copies', c.list.length === 3 && c.list[0] === 3);
  await r.run('releases_query', { x: 2 });
  ok('other arguments are another entry', r.calls.length === 2);
  ok('argument key order does not matter', (await r.run('releases_query', { a: 1, b: 2 })) && (await r.run('releases_query', { b: 2, a: 1 })) && r.calls.length === 3);
  t += 21000;
  await r.run('releases_query', { x: 1 });
  ok('expired after the TTL', r.calls.length === 4);
  await r.run('releases_query', { x: 1 }, { fresh: true });
  ok('fresh skips the memory', r.calls.length === 5);

  r = rig();
  await r.run('releases_query', {});
  await r.run('torrents_health', {});
  await r.run('releases_query', {});
  ok('a neutral poll neither clears nor is cached', r.calls.length === 2 && r.calls[1] === 'torrents_health');
  await r.run('torrents_health', {});
  ok('neutral reads are always sent', r.calls.length === 3);
  await r.run('releases_dismiss', { id: 1 });
  await r.run('releases_query', {});
  ok('a write clears the memory', r.calls.length === 5);
  await r.run('some_new_mode', {});
  await r.run('releases_query', {});
  ok('an unknown mode counts as a write', r.calls.length === 7);
  await r.run('stash_sync', {});
  ok('stash_sync without add/overwrite is harmless', (await r.run('releases_query', {})) && r.calls.length === 8);
  await r.run('stash_sync', { add: ['x'] });
  await r.run('releases_query', {});
  ok('stash_sync with add is a write', r.calls.length === 10);

  r = rig();
  let release; const gate = new Promise((res) => { release = res; });
  const slowSend = (mode) => { r.calls.push(mode); return gate.then(() => ({ mode, list: [1] })); };
  const p1 = r.cache.run('releases_query', {}, {}, slowSend, null);
  const p2 = r.cache.run('releases_query', {}, {}, slowSend, null);
  release(); const [x1, x2] = await Promise.all([p1, p2]);
  ok('the same read issued twice at once is one call', r.calls.length === 1 && x1.mode === 'releases_query' && x2 !== x1);

  r = rig();
  let late; const lateGate = new Promise((res) => { late = res; });
  const lateSend = (mode) => { r.calls.push(mode); return lateGate.then(() => ({ mode, old: true })); };
  const pl = r.cache.run('releases_query', {}, {}, lateSend, null);
  await r.run('releases_dismiss', {}); // a write while the read is on its way
  late(); await pl;
  await r.run('releases_query', {});
  ok('a read that was on its way during a write is not kept', r.calls.filter((m) => m === 'releases_query').length === 2);

  r = rig();
  const ps = [r.run('settings_get_all'), r.run('setup_status'), r.run('maintenance_counts'), r.run('releases_query'), r.run('settings_get_all')];
  const out = await Promise.all(ps);
  await wait(30);
  ok('reads at the same moment travel in one batch', r.batches.length === 1 && r.batches[0].join() === 'settings_get_all,setup_status,maintenance_counts,releases_query');
  const heavy = rig(); await Promise.all([heavy.run('upgrades_list'), heavy.run('settings_get_all'), heavy.run('setup_status')]); await wait(30);
  ok('a heavy read goes alone', heavy.calls.join() === 'upgrades_list' && heavy.batches.length === 1);
  ok('batch answers reach the right caller', out[0].mode === 'settings_get_all' && out[1].mode === 'setup_status' && out[4].batched);
  const lone = rig();
  await lone.run('settings_get_all'); await wait(20);
  ok('a lone read goes out plain', lone.calls.length === 1 && lone.batches.length === 0);

  r = rig();
  const e = await r.run('settings_get_all') && await Promise.all([r.run('settings_get_all', { a: 1 }), r.run('setup_status')]);
  const failing = rig();
  const failSend = (mode) => Promise.resolve({ mode, single: true });
  const fb = await Promise.all([
    failing.cache.run('settings_get_all', {}, {}, failSend, () => Promise.reject(new Error('Unknown mode: batch'))),
    failing.cache.run('setup_status', {}, {}, failSend, () => Promise.reject(new Error('Unknown mode: batch'))),
  ]);
  ok('a failing batch falls back to single calls', fb[0].single && fb[1].single);

  r = rig();
  const errSend = (mode) => Promise.resolve({ error: 'boom' });
  await r.cache.run('releases_query', {}, {}, errSend, null);
  await r.cache.run('releases_query', {}, {}, errSend, null);
  let n = 0; const cnt = (m) => { n += 1; return Promise.resolve({ error: 'boom' }); };
  await r.cache.run('setup_status', {}, {}, cnt, null); await r.cache.run('setup_status', {}, {}, cnt, null);
  ok('an error answer is not kept', n === 2);

  let bad = results.filter((x) => !x[1]);
  results.forEach(([n2, v]) => console.log((v ? 'ok   ' : 'FAIL ') + n2));
  process.exit(bad.length ? 1 : 0);
})();
"""
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf8") as f:
    f.write(test)
    name = f.name
try:
    rc = subprocess.run(["node", name]).returncode
finally:
    os.unlink(name)
print("ALL OK" if rc == 0 else "FAILED")
sys.exit(rc)
