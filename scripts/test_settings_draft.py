"""The Settings page's unsaved-changes draft (createSettingsDraft in core.js, v0.316.0), run with node."""
import os, re, subprocess, sys, tempfile

root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
src = open(os.path.join(root, "plugin", "stash-release-manager-core.js"), encoding="utf8").read()
m = re.search(r"// draft begin\n(.*?)// draft end", src, re.S)
if not m:
    print("FAIL draft block not found"); sys.exit(1)

test = m.group(1) + r"""
const results = [];
const ok = (name, cond) => { results.push([name, !!cond]); };
function control(v) { return { value: v, live: true }; }
function rig(answers) {
  const calls = [];
  const runOp = async (mode, args) => { calls.push({ mode, args }); return answers ? answers(mode, args) : { results: args.items.map((i) => ({ key: i.key, ok: true })) }; };
  const draft = createSettingsDraft({ runOp });
  const add = (key, v, extra = {}) => {
    const c = control(v);
    const f = draft.field({ key, label: key.toUpperCase(), read: () => c.value, write: (x) => { c.value = x; }, isLive: () => c.live, ...extra });
    return { c, f };
  };
  return { calls, draft, add };
}
(async () => {
  let r = rig();
  const a = r.add('a', '1'); const b = r.add('b', '2'); const c = r.add('c', '3');
  ok('fresh fields are clean', r.draft.count() === 0);
  a.c.value = '10'; a.f.touch();
  ok('a changed field is dirty', r.draft.count() === 1 && r.draft.labels()[0] === 'A');
  a.c.value = '1'; a.f.touch();
  ok('typing the saved value back makes it clean again', r.draft.count() === 0);
  c.c.value = '30'; a.c.value = '11'; a.f.touch(); c.f.touch();
  const res = await r.draft.saveAll();
  ok('one call for all dirty fields, in registration order', r.calls.length === 1 && r.calls[0].mode === 'settings_set_many'
     && JSON.stringify(r.calls[0].args.items) === JSON.stringify([{ key: 'a', value: '11' }, { key: 'c', value: '30' }]));
  ok('saved keys are reported and the draft is clean', res.saved.join() === 'a,c' && res.failed.length === 0 && r.draft.count() === 0);
  ok('nothing dirty: no call', (await r.draft.saveAll()).saved.length === 0 && r.calls.length === 1);

  // reset
  a.c.value = '5'; b.c.value = '6'; a.f.touch();
  r.draft.resetAll();
  ok('reset puts every dirty field back to its saved value', a.c.value === '11' && b.c.value === '2' && r.draft.count() === 0);

  // partial failure
  r = rig((mode, args) => ({ results: args.items.map((i) => (i.key === 'b' ? { key: i.key, error: 'must be a number' } : { key: i.key, ok: true })) }));
  const p = r.add('a', '1'); const q = r.add('b', '2');
  p.c.value = '9'; q.c.value = 'x'; p.f.touch(); q.f.touch();
  const out = await r.draft.saveAll();
  ok('a failing key stays dirty with its error, the other is saved', out.saved.join() === 'a' && out.failed[0].key === 'b' && out.failed[0].error === 'must be a number'
     && r.draft.count() === 1 && r.draft.errorOf('b') === 'must be a number');
  q.c.value = '2'; q.f.touch();
  ok('back to the saved value: clean, error gone', r.draft.count() === 0 && r.draft.errorOf('b') === '');

  // whole call fails
  r = rig(() => ({ error: 'sidecar down' }));
  const z = r.add('z', '1'); z.c.value = '2'; z.f.touch();
  const down = await r.draft.saveAll();
  ok('a failed call marks every field failed and keeps the edit', down.failed.length === 1 && down.failed[0].error === 'sidecar down' && z.c.value === '2' && r.draft.count() === 1);

  // onSaved after all fields were sent; own save(); only
  r = rig();
  const order = [];
  const s1 = r.add('s1', '1', { onSaved: (v) => order.push(`saved:s1=${v}:calls=${r.calls.length}`) });
  const s2 = r.add('s2', '1', { save: async (v) => { order.push(`custom:${v}`); return {}; }, onSaved: () => order.push('saved:s2') });
  s1.c.value = '7'; s2.c.value = '8'; s1.f.touch(); s2.f.touch();
  await r.draft.saveAll();
  ok('a field with its own save() is saved by it, not by the batch', r.calls[0].args.items.length === 1 && r.calls[0].args.items[0].key === 's1' && order[0] === 'custom:8');
  ok('onSaved callbacks run after every field was sent', order.slice(1).join() === 'saved:s1=7:calls=1,saved:s2');
  s1.c.value = '70'; s2.c.value = '80'; s1.f.touch(); s2.f.touch();
  const some = await r.draft.saveKeys(['s1']);
  ok('saveKeys writes only the named keys', some.saved.join() === 's1' && r.draft.count() === 1);

  // a re-drawn control keeps the typed value; the saved value wins over older page data
  r = rig();
  const d1 = r.add('d', '1'); const e1 = r.add('e', '1');
  d1.c.value = 'typed'; d1.f.touch(); e1.c.value = '2'; e1.f.touch();
  await r.draft.saveKeys(['e']);
  d1.c.live = false; e1.c.live = false;
  const d2 = r.add('d', '1'); const e2 = r.add('e', '1');   // built again from the page's old data
  ok('the typed, unsaved value is back in the new control and still dirty', d2.c.value === 'typed' && r.draft.count() === 1 && r.draft.labels()[0] === 'D');
  ok('a value saved meanwhile is what the new control shows, and it is clean', e2.c.value === '2' && !e2.f.isDirty());
  d2.c.value = '1'; d2.f.touch();
  ok('and saving the new control later works', r.draft.count() === 0);

  // a control that is not in the page yet counts as alive
  r = rig();
  const late = r.add('late', '1'); late.c.value = '2'; late.f.touch();
  ok('dirty count includes a field until its control is gone', r.draft.count() === 1);
  late.c.live = false;
  ok('a dropped field no longer counts', r.draft.count() === 0);

  // change listeners
  r = rig(); let n = 0; r.draft.onChange(() => { n += 1; });
  const w = r.add('w', '1'); w.c.value = '2'; w.f.touch(); r.draft.resetAll();
  ok('listeners hear touch and reset', n >= 2);

  const bad = results.filter(([, x]) => !x);
  results.forEach(([name, x]) => console.log((x ? 'ok   ' : 'FAIL ') + name));
  process.exit(bad.length ? 1 : 0);
})();
"""
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
    f.write(test); path = f.name
try:
    r = subprocess.run(["node", path], capture_output=True, text=True, timeout=60)
finally:
    os.unlink(path)
print(r.stdout + r.stderr)
sys.exit(r.returncode)
