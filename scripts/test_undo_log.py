"""The undo of a list (core.js, v0.330.0): several steps, each taken back on its own. Run with node."""
import os, re, subprocess, sys, tempfile

root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
src = open(os.path.join(root, "plugin", "stash-release-manager-core.js"), encoding="utf8").read()
m = re.search(r"// undo log begin\n(.*?)// undo log end", src, re.S)
if not m:
    print("FAIL undo log block not found"); sys.exit(1)
test = m.group(1) + r"""
(async () => {
const results = [];
const ok = (n, c) => results.push([n, !!c]);
const step = (text, keys, undo) => ({ text, keys, undo });
let steps = [];
const a = addUndoStep(steps, step('a', ['1', '2'], async () => ({ restored: 2 })));
const b = addUndoStep(steps, step('b', ['3'], async () => ({ restored: 1 })));
const c = addUndoStep(steps, step('c', ['2'], async () => ({ restored: 1 })));
ok('newest first', steps.map((s) => s.text).join() === 'c,b,a');
ok('an older step on the same row waits for the newer one', newerStepOnSameRows(steps, a) === c);
ok('steps on other rows are free', newerStepOnSameRows(steps, b) === null && newerStepOnSameRows(steps, c) === null);
ok('a middle step goes alone', (await runUndoStep(steps, b)).ok && steps.map((s) => s.text).join() === 'c,a');
ok('twice: already gone, not run again', (await runUndoStep(steps, b)).gone);
ok('the newer one gone: the older one is free', (await runUndoStep(steps, c)).ok && newerStepOnSameRows(steps, a) === null);
steps = [];
const bad = addUndoStep(steps, step('bad', ['1'], async () => ({ error: 'no' })));
ok('a failed undo stays in the list', (await runUndoStep(steps, bad)).error === 'no' && steps.length === 1);
const thrown = addUndoStep(steps, step('t', ['9'], async () => { throw new Error('net'); }));
ok('a thrown error is an error, the step stays', (await runUndoStep(steps, thrown)).error === 'net' && steps.length === 2 && !thrown.busy);
const none = addUndoStep(steps, step('none', ['8'], async () => ({ restored: 0 })));
ok('changed since: nothing was touched, the step goes', (await runUndoStep(steps, none)).nothing && !steps.includes(none));
const film = addUndoStep(steps, step('film', ['7'], async () => ({ changed: 0 })));
ok('"changed: 0" means the same', (await runUndoStep(steps, film)).nothing);
let calls = 0;
const slow = addUndoStep(steps, step('slow', ['5'], async () => { calls += 1; await new Promise((r) => setTimeout(r, 20)); return { restored: 1 }; }));
const both = await Promise.all([runUndoStep(steps, slow), runUndoStep(steps, slow)]);
ok('card and dialog clicked at once: run only once', calls === 1 && both[0].ok && both[1].gone);
steps = [];
for (let i = 0; i < 25; i += 1) addUndoStep(steps, step(String(i), [String(i)], async () => ({})));
ok('at most 20 steps, the oldest go', steps.length === 20 && steps[0].text === '24' && steps[19].text === '5');
results.forEach(([n, v]) => console.log((v ? 'ok   ' : 'FAIL ') + n));
process.exit(results.some((r) => !r[1]) ? 1 : 0);
})();
"""
with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf8") as f:
    f.write(test); name = f.name
try:
    rc = subprocess.run(["node", name]).returncode
finally:
    os.unlink(name)
sys.exit(rc)
